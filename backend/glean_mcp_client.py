"""Local Glean MCP client.

Streamable HTTP only. Loopback, or one https subdomain of glean.com under
``/mcp``. POST replies may be JSON or text/event-stream; standalone GET /sse
is never opened. The bearer token is read from the environment or the macOS
Keychain and is never written to settings, logs, or error text.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

KEYCHAIN_SERVICE = "s2-report-sniffer.glean-mcp"
KEYCHAIN_ACCOUNT = "s2-report-sniffer"
_MCP_PROTOCOL = "2025-06-18"
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_EXACT_TOOL = "search"
_MAX_STDIO_BYTES = 1024 * 1024
_MAX_STDIO_SKIPPED_MESSAGES = 256
_STDIO_SHUTDOWN_TIMEOUT = 2.0
_MAX_HTTP_BYTES = 1024 * 1024
_MAX_SSE_EVENTS = 256
_TOKEN_RE = re.compile(r"Bearer\s+\S+", re.IGNORECASE)


class _SecretLogFilter(logging.Filter):
    """Drop bearer tokens and the env token if a log line ever includes them."""

    def filter(self, record: logging.LogRecord) -> bool:
        token = os.environ.get("S2RS_GLEAN_MCP_TOKEN", "").strip()
        message = record.getMessage()
        redacted = _TOKEN_RE.sub("Bearer [redacted]", message)
        if token and token in redacted:
            redacted = redacted.replace(token, "[redacted]")
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


logger.addFilter(_SecretLogFilter())


class GleanConfigError(ValueError):
    """The caller asked for an endpoint or transport this app will not use."""


class GleanMcpError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class GleanMcpAuthError(GleanMcpError):
    def __init__(self) -> None:
        super().__init__("auth_required", "Glean sign-in is required")


def _is_glean_mcp_host(host: str) -> bool:
    suffix = ".glean.com"
    if not host.endswith(suffix):
        return False
    label = host[: -len(suffix)]
    if not label or "." in label or label == "developers":
        return False
    return _LABEL_RE.fullmatch(label) is not None


def validate_mcp_endpoint(url: str) -> str:
    """Accept loopback http(s) or ``https://<label>.glean.com/mcp/...`` only."""
    if not isinstance(url, str):
        raise GleanConfigError("URL must be a string")
    candidate = url.strip()
    if not candidate or len(candidate) > 2048 or any(char in candidate for char in ("\n", "\r", "\x00", "\\")):
        raise GleanConfigError("URL is not allowed")
    parsed = urlsplit(candidate)
    if parsed.query or parsed.fragment:
        raise GleanConfigError("URL query strings and fragments are not allowed")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise GleanConfigError("URL userinfo is not allowed")
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower().rstrip(".")
    path = parsed.path or ""
    if path != "/mcp" and not path.startswith("/mcp/"):
        raise GleanConfigError("URL path must stay under /mcp")
    if ".." in path.split("/"):
        raise GleanConfigError("URL path is not allowed")
    loopback = host in _LOOPBACK_HOSTS
    if loopback:
        if scheme not in {"http", "https"}:
            raise GleanConfigError("Loopback MCP URLs must be http or https")
    elif not _is_glean_mcp_host(host) or scheme != "https":
        raise GleanConfigError("Only a loopback MCP URL or one https glean.com subdomain is allowed")
    elif parsed.port not in (None, 443):
        raise GleanConfigError("Remote MCP URLs must use port 443")
    host_fmt = f"[{host}]" if ":" in host else host
    port = f":{parsed.port}" if parsed.port else ""
    return f"{scheme}://{host_fmt}{port}{path}"


def lookup_token() -> str | None:
    """Env token, otherwise the macOS Keychain item. Never log the value."""
    env_token = os.environ.get("S2RS_GLEAN_MCP_TOKEN", "").strip()
    if env_token:
        return env_token
    if sys.platform != "darwin":
        return None
    try:
        completed = subprocess.run(
            [
                "/usr/bin/security",
                "find-generic-password",
                "-s",
                KEYCHAIN_SERVICE,
                "-a",
                KEYCHAIN_ACCOUNT,
                "-w",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    token = completed.stdout.strip()
    return token or None


def stdio_invocation_from_env() -> tuple[str, list[str]] | None:
    """Absolute command plus JSON args from the environment. Does not spawn."""
    command = os.environ.get("S2RS_GLEAN_MCP_COMMAND", "").strip()
    if not command or not os.path.isabs(command):
        return None
    if any(char in command for char in ("\n", "\r", "\x00")):
        return None
    if not os.path.isfile(command) or not os.access(command, os.X_OK):
        return None
    raw_args = os.environ.get("S2RS_GLEAN_MCP_ARGS", "").strip()
    args: list[str] = []
    if raw_args:
        try:
            parsed = json.loads(raw_args)
        except json.JSONDecodeError:
            return None
        if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
            return None
        args = parsed
    return command, args


def parse_config_update(body: dict[str, Any]) -> dict[str, Any]:
    """Validate a PUT body. stdio, commands, and tokens are rejected."""
    if not isinstance(body, dict):
        raise GleanConfigError("Configuration must be a JSON object")
    if any(key in body for key in ("command", "args", "token", "authorization")):
        raise GleanConfigError("Commands and tokens are not accepted from the API")
    transport = body.get("transport", "http")
    if transport != "http":
        raise GleanConfigError("Only HTTP transport is accepted from the API")
    if not isinstance(body.get("enabled"), bool):
        raise GleanConfigError("enabled must be a boolean")
    raw_url = body.get("url", "")
    if not isinstance(raw_url, str):
        raise GleanConfigError("url must be a string")
    url = validate_mcp_endpoint(raw_url) if raw_url.strip() else ""
    return {"enabled": body["enabled"], "transport": "http", "url": url}


def merge_config(current: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    """Apply a PUT. An empty URL keeps the stored URL instead of clearing it."""
    parsed = parse_config_update(body)
    url = parsed["url"] or str(current.get("url") or "")
    if url:
        url = validate_mcp_endpoint(url)
    return {"enabled": parsed["enabled"], "transport": "http", "url": url}


def public_status(
    settings: dict[str, Any],
    *,
    reachable: bool = False,
    tools: list[str] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    """Status payload. Never includes the URL, command, args, or token."""
    stdio = stdio_invocation_from_env() is not None
    http_url = bool(settings.get("url"))
    if settings.get("enabled") and http_url:
        transport: str | None = "http"
        configured = True
        enabled = True
    elif stdio:
        transport = "stdio"
        configured = True
        enabled = True
    else:
        transport = "http" if http_url else None
        configured = http_url
        enabled = False
    allowed = [name for name in (tools or []) if name == _EXACT_TOOL]
    return {
        "configured": configured,
        "enabled": enabled,
        "transport": transport,
        "reachable": bool(reachable) if enabled else False,
        "tools": allowed if enabled else [],
        "error": error,
    }


def _write_private_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stored = {"enabled": bool(payload.get("enabled")), "transport": "http", "url": payload.get("url") or ""}
    data = (json.dumps(stored, indent=2) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    os.chmod(path, 0o600)


class GleanSettingsStore:
    def __init__(self, base_dir: str | Path) -> None:
        self.path = Path(base_dir) / "glean-mcp-settings.json"

    def load(self) -> dict[str, Any]:
        current = {"enabled": False, "transport": "http", "url": ""}
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return current
        if not isinstance(loaded, dict):
            return current
        current["enabled"] = bool(loaded.get("enabled", False))
        url = loaded.get("url") if isinstance(loaded.get("url"), str) else ""
        if url:
            try:
                current["url"] = validate_mcp_endpoint(url)
            except GleanConfigError:
                current["url"] = ""
                current["enabled"] = False
        return current

    def save(self, settings: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "enabled": bool(settings.get("enabled")),
            "transport": "http",
            "url": settings.get("url") or "",
        }
        _write_private_json(self.path, payload)
        return payload


def callable_tool_names(tools: list[dict[str, Any]]) -> list[str]:
    """The only callable tool is one whose name is exactly ``search``."""
    names: list[str] = []
    for tool in tools:
        if isinstance(tool, dict) and tool.get("name") == _EXACT_TOOL:
            names.append(_EXACT_TOOL)
    return names


class _McpSession:
    """JSON-RPC session that calls the tool named search and no other tool."""

    def __init__(self) -> None:
        self._ready = False
        self._next_id = 1
        self._session_id: str | None = None
        self._search_schema: dict[str, Any] = {}
        self._tools_cache: list[dict[str, Any]] | None = None

    @property
    def search_schema(self) -> dict[str, Any]:
        return dict(self._search_schema)

    async def _post(self, message: dict[str, Any]) -> dict[str, Any] | None:
        raise NotImplementedError

    async def _rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": self._next_id, "method": method}
        self._next_id += 1
        if params is not None:
            message["params"] = params
        return await self._post(message)

    async def _ensure(self) -> None:
        if self._ready:
            return
        await self._rpc(
            "initialize",
            {
                "protocolVersion": _MCP_PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "s2-report-sniffer", "version": "1"},
            },
        )
        await self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self._ready = True

    async def list_tools(self) -> list[dict[str, Any]]:
        await self._ensure()
        listed = await self._rpc("tools/list")
        result = (listed or {}).get("result") if isinstance(listed, dict) else None
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            return []
        found = [tool for tool in tools if isinstance(tool, dict)]
        search = next((tool for tool in found if tool.get("name") == _EXACT_TOOL), None)
        schema = search.get("inputSchema") if isinstance(search, dict) else None
        self._search_schema = schema if isinstance(schema, dict) else {}
        self._tools_cache = found
        return found

    async def call_search(
        self,
        arguments_or_builder: dict[str, Any] | Callable[[dict[str, Any]], dict[str, Any]],
    ) -> dict[str, Any]:
        tools = self._tools_cache if self._tools_cache is not None else await self.list_tools()
        if _EXACT_TOOL not in callable_tool_names(tools):
            raise GleanMcpError("tool_unavailable", "The search tool is not available")
        if callable(arguments_or_builder):
            arguments = arguments_or_builder(self._search_schema)
        else:
            arguments = arguments_or_builder
        if not isinstance(arguments, dict):
            arguments = {}
        declared = self._search_schema.get("properties")
        properties = declared if isinstance(declared, dict) else None
        if properties is not None:
            arguments = {key: value for key, value in arguments.items() if key in properties}
        payload = await self._rpc("tools/call", {"name": _EXACT_TOOL, "arguments": arguments})
        result = (payload or {}).get("result") if isinstance(payload, dict) else None
        return result if isinstance(result, dict) else {}


async def _read_capped(response: httpx.Response) -> bytes:
    """Read a reply body, failing once it exceeds the byte cap."""
    chunks: list[bytes] = []
    total = 0
    async for chunk in response.aiter_bytes():
        total += len(chunk)
        if total > _MAX_HTTP_BYTES:
            logger.warning("MCP response exceeded the size limit")
            raise GleanMcpError("response_too_large", "Glean MCP response is too large")
        chunks.append(chunk)
    return b"".join(chunks)


def _matching_reply(data: str, request_id: object) -> dict[str, Any] | None:
    """Parse one event payload. Only the reply to ``request_id`` is returned."""
    try:
        body = json.loads(data)
    except json.JSONDecodeError:
        raise GleanMcpError("invalid_response", "Glean MCP stream had a malformed event") from None
    if not isinstance(body, dict):
        raise GleanMcpError("invalid_response", "Glean MCP stream had a malformed event")
    if body.get("id") != request_id:
        return None
    if body.get("error"):
        logger.warning("MCP stream returned an RPC error")
        raise GleanMcpError("rpc_error", "Glean MCP returned an error")
    return body


class _EventStreamReader:
    """Server-sent events per the SSE format. Only ``data`` fields are used."""

    def __init__(self, request_id: object) -> None:
        self._request_id = request_id
        self._data: list[str] = []
        self._events = 0

    def feed_line(self, line: str) -> dict[str, Any] | None:
        if line == "":
            return self._dispatch()
        if line.startswith(":"):
            return None
        field, _, value = line.partition(":")
        if field == "data":
            self._data.append(value[1:] if value.startswith(" ") else value)
        return None

    def finish(self) -> dict[str, Any] | None:
        return self._dispatch()

    def _dispatch(self) -> dict[str, Any] | None:
        if not self._data:
            return None
        self._events += 1
        if self._events > _MAX_SSE_EVENTS:
            raise GleanMcpError("stream_limit", "Glean MCP stream sent too many events")
        data = "\n".join(self._data)
        self._data = []
        return _matching_reply(data, self._request_id)


async def _read_event_stream_reply(response: httpx.Response, request_id: object) -> dict[str, Any]:
    """Return the JSON-RPC reply with ``request_id`` from a POST event stream."""
    reader = _EventStreamReader(request_id)
    buffer = bytearray()
    total = 0
    async for chunk in response.aiter_bytes():
        total += len(chunk)
        if total > _MAX_HTTP_BYTES:
            logger.warning("MCP event stream exceeded the size limit")
            raise GleanMcpError("response_too_large", "Glean MCP response is too large")
        buffer += chunk
        while True:
            newline = buffer.find(b"\n")
            if newline < 0:
                break
            line = bytes(buffer[:newline]).rstrip(b"\r")
            del buffer[: newline + 1]
            reply = _feed(reader, line)
            if reply is not None:
                return reply
    if buffer:
        reply = _feed(reader, bytes(buffer).rstrip(b"\r"))
        if reply is not None:
            return reply
    reply = reader.finish()
    if reply is not None:
        return reply
    raise GleanMcpError("invalid_response", "Glean MCP stream ended without a matching reply")


def _feed(reader: _EventStreamReader, raw_line: bytes) -> dict[str, Any] | None:
    try:
        text = raw_line.decode("utf-8")
    except UnicodeDecodeError:
        raise GleanMcpError("invalid_response", "Glean MCP stream had a malformed event") from None
    return reader.feed_line(text)


class GleanMcpClient(_McpSession):
    """Streamable HTTP MCP client. Redirects are not followed."""

    def __init__(
        self,
        url: str,
        *,
        token: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__()
        self.url = validate_mcp_endpoint(url)
        self._token = token
        self._transport = transport
        self._http: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "GleanMcpClient":
        kwargs: dict[str, Any] = {
            "timeout": httpx.Timeout(20.0, connect=5.0),
            "follow_redirects": False,
            "trust_env": False,
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        if self._token is None:
            # Resolved once per session. An empty string means no token was found.
            self._token = lookup_token() or ""
        self._http = httpx.AsyncClient(**kwargs)
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        if self._http is not None:
            await self._http.aclose()
        self._http = None
        self._token = None
        return False

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": _MCP_PROTOCOL,
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    async def _post(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """POST one JSON-RPC message. Replies may be JSON or a Streamable HTTP event stream.

        Only POST is used. The legacy standalone GET /sse transport is never opened.
        """
        if self._http is None:
            raise GleanMcpError("not_open", "Glean MCP client is not open")
        request_id = message.get("id")
        try:
            async with self._http.stream("POST", self.url, json=message, headers=self._headers()) as response:
                return await self._read_post_response(response, request_id)
        except httpx.HTTPError:
            logger.warning("MCP request failed before a response")
            raise GleanMcpError("unreachable", "Glean MCP is unreachable") from None

    async def _read_post_response(self, response: httpx.Response, request_id: object) -> dict[str, Any] | None:
        if response.status_code == 401:
            logger.warning("MCP request was not authorized")
            raise GleanMcpAuthError()
        if 300 <= response.status_code < 400:
            logger.warning("MCP redirect was rejected")
            raise GleanMcpError("redirect_rejected", "Glean MCP redirects are not followed")
        if response.status_code >= 400:
            logger.warning("MCP request failed with status %s", response.status_code)
            raise GleanMcpError("http_error", "Glean MCP request failed")
        session = response.headers.get("mcp-session-id")
        if session:
            self._session_id = session
        if response.status_code == 202 or request_id is None:
            # Notifications are acknowledged with 202 and carry no reply body.
            return None
        content_type = (response.headers.get("content-type") or "").lower()
        if content_type.startswith("text/event-stream"):
            return await _read_event_stream_reply(response, request_id)
        raw = await _read_capped(response)
        if not raw:
            return None
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            raise GleanMcpError("invalid_response", "Glean MCP returned a non-JSON body") from None
        if isinstance(body, dict) and body.get("error"):
            logger.warning("MCP request returned an RPC error")
            raise GleanMcpError("rpc_error", "Glean MCP returned an error")
        return body if isinstance(body, dict) else None


def _signal_process_group(proc: asyncio.subprocess.Process, pgid: int | None, sig: int) -> None:
    if pgid is not None:
        try:
            os.killpg(pgid, sig)
            return
        except (ProcessLookupError, PermissionError, OSError):
            pass
    try:
        if sig == signal.SIGKILL:
            proc.kill()
        else:
            proc.terminate()
    except (ProcessLookupError, PermissionError, OSError):
        pass


class StdioGleanMcpClient(_McpSession):
    """stdio MCP session. Constructed only from the environment, never from PUT."""

    def __init__(self, command: str, args: list[str]) -> None:
        super().__init__()
        if not os.path.isabs(command):
            raise GleanConfigError("stdio command must be an absolute path")
        self._argv = [command, *args]
        self._proc: asyncio.subprocess.Process | None = None

    async def __aenter__(self) -> "StdioGleanMcpClient":
        self._proc = await asyncio.create_subprocess_exec(
            *self._argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=_MAX_STDIO_BYTES + 1,
            start_new_session=(os.name == "posix"),
        )
        return self

    async def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass
        pgid = proc.pid if os.name == "posix" else None
        if proc.returncode is None:
            _signal_process_group(proc, pgid, signal.SIGTERM)
            try:
                await asyncio.wait_for(proc.wait(), timeout=_STDIO_SHUTDOWN_TIMEOUT)
            except asyncio.TimeoutError:
                _signal_process_group(proc, pgid, signal.SIGKILL)
                try:
                    await asyncio.wait_for(proc.wait(), timeout=1.0)
                except asyncio.TimeoutError:
                    pass
        if pgid is not None:
            try:
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
        transport = getattr(proc, "_transport", None)
        if transport is not None:
            try:
                transport.close()
            except OSError:
                pass

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        await self.close()
        return False

    async def _post(self, message: dict[str, Any]) -> dict[str, Any] | None:
        # MCP stdio is newline-delimited JSON: one message per line, no embedded newlines.
        proc = self._proc
        if proc is None or proc.stdin is None or proc.stdout is None:
            raise GleanMcpError("stdio_unavailable", "Glean MCP process is not running")
        body = json.dumps(message, separators=(",", ":")).encode("utf-8")
        if len(body) > _MAX_STDIO_BYTES:
            raise GleanMcpError("stdio_limit", "Glean MCP message is too large")
        proc.stdin.write(body + b"\n")
        await proc.stdin.drain()
        if message.get("id") is None:
            return None
        return await self._read_response(proc.stdout, message["id"])

    async def _read_response(self, stdout: asyncio.StreamReader, request_id: object) -> dict[str, Any]:
        """Return the response for ``request_id``. Notifications from the server are skipped."""
        for _ in range(_MAX_STDIO_SKIPPED_MESSAGES):
            try:
                line = await stdout.readline()
            except ValueError:
                raise GleanMcpError("stdio_limit", "Glean MCP message is too large") from None
            if not line:
                raise GleanMcpError("stdio_closed", "Glean MCP process closed the pipe")
            try:
                body = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise GleanMcpError("invalid_response", "Glean MCP returned a non-JSON body") from None
            if not isinstance(body, dict) or body.get("id") != request_id:
                continue
            if body.get("error"):
                logger.warning("MCP stdio request returned an RPC error")
                raise GleanMcpError("rpc_error", "Glean MCP returned an error")
            return body
        raise GleanMcpError("stdio_limit", "Glean MCP sent too many unrelated messages")
