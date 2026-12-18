"""Transport rules for the local Glean MCP client: stdio framing, token lookup, and HTTP errors.

The stdio test starts a small fake MCP server as a real subprocess. No Glean host is contacted.
"""

import asyncio
import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace

import httpx
import pytest

import glean_mcp_client
from glean_mcp_client import (
    GleanConfigError,
    GleanMcpClient,
    GleanMcpError,
    StdioGleanMcpClient,
    lookup_token,
    stdio_invocation_from_env,
    validate_mcp_endpoint,
)

TOKEN = "unit-test-mcp-token"
LOOPBACK = "http://127.0.0.1:9/mcp/x"

FAKE_STDIO_SERVER = r'''
import json
import sys

for line in sys.stdin:
    message = json.loads(line)
    if "id" not in message:
        continue
    method = message.get("method")
    if method == "initialize":
        result = {"protocolVersion": "2025-06-18", "capabilities": {}}
    elif method == "tools/list":
        result = {"tools": [
            {"name": "search", "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}}},
            {"name": "read_document", "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}}},
        ]}
    elif method == "tools/call":
        # A server notification arrives before the response and must be skipped.
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/message", "params": {}}) + "\n")
        result = {"content": [{"type": "text", "text": "opaque glean text"}]}
    else:
        result = {}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}) + "\n")
    sys.stdout.flush()
'''


def _tools_handler(counter: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if counter is not None:
            counter.setdefault("auth", []).append(request.headers.get("authorization"))
        method = body.get("method")
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"capabilities": {}}})
        if method == "tools/list":
            tools = [{"name": "search", "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}}}]
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"tools": tools}})
        content = [{"type": "text", "text": "ok"}]
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"content": content}})

    return handler


def test_stdio_uses_newline_delimited_json_and_skips_notifications(tmp_path):
    script = tmp_path / "fake_mcp.py"
    script.write_text(FAKE_STDIO_SERVER, encoding="utf-8")

    async def run():
        async with StdioGleanMcpClient(sys.executable, [str(script)]) as client:
            tools = await client.list_tools()
            names = [tool["name"] for tool in tools]
            assert names == ["search", "read_document"]
            return await client.call_search({"query": "8.9.1"})

    result = asyncio.run(run())
    assert result["content"][0]["text"] == "opaque glean text"


def test_stdio_only_calls_search_even_when_server_offers_more(tmp_path, monkeypatch):
    script = tmp_path / "fake_mcp.py"
    script.write_text(FAKE_STDIO_SERVER, encoding="utf-8")
    called: list[str] = []
    original = StdioGleanMcpClient._post

    async def spy(self, message):
        if message.get("method") == "tools/call":
            called.append(message["params"]["name"])
        return await original(self, message)

    monkeypatch.setattr(StdioGleanMcpClient, "_post", spy)

    async def run():
        async with StdioGleanMcpClient(sys.executable, [str(script)]) as client:
            await client.call_search({"query": "8.9.1"})

    asyncio.run(run())
    assert called == ["search"]


def test_stdio_env_requires_absolute_executable(monkeypatch):
    monkeypatch.setenv("S2RS_GLEAN_MCP_COMMAND", "python3")
    assert stdio_invocation_from_env() is None
    monkeypatch.setenv("S2RS_GLEAN_MCP_COMMAND", "/nonexistent/glean-bridge")
    assert stdio_invocation_from_env() is None
    monkeypatch.setenv("S2RS_GLEAN_MCP_COMMAND", sys.executable)
    monkeypatch.setenv("S2RS_GLEAN_MCP_ARGS", '["bridge.py", "--flag"]')
    assert stdio_invocation_from_env() == (sys.executable, ["bridge.py", "--flag"])
    monkeypatch.setenv("S2RS_GLEAN_MCP_ARGS", '{"not": "a list"}')
    assert stdio_invocation_from_env() is None


def test_lookup_token_prefers_env_and_keeps_token_out_of_argv(monkeypatch):
    monkeypatch.setenv("S2RS_GLEAN_MCP_TOKEN", TOKEN)
    assert lookup_token() == TOKEN

    monkeypatch.delenv("S2RS_GLEAN_MCP_TOKEN", raising=False)
    seen: dict[str, list[str]] = {}

    def fake_run(argv, **kwargs):
        seen["argv"] = list(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=TOKEN + "\n", stderr="")

    monkeypatch.setattr(glean_mcp_client, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(glean_mcp_client.subprocess, "run", fake_run)
    assert lookup_token() == TOKEN
    assert seen["argv"][0] == "/usr/bin/security"
    assert TOKEN not in " ".join(seen["argv"])


def test_lookup_token_is_none_off_macos_and_when_keychain_is_empty(monkeypatch):
    monkeypatch.delenv("S2RS_GLEAN_MCP_TOKEN", raising=False)
    monkeypatch.setattr(glean_mcp_client, "sys", SimpleNamespace(platform="linux"))

    def must_not_run(*args, **kwargs):
        raise AssertionError("keychain must not be queried off macOS")

    monkeypatch.setattr(glean_mcp_client.subprocess, "run", must_not_run)
    assert lookup_token() is None

    monkeypatch.setattr(glean_mcp_client, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(
        glean_mcp_client.subprocess,
        "run",
        lambda argv, **kwargs: subprocess.CompletedProcess(argv, 44, stdout="", stderr=""),
    )
    assert lookup_token() is None


def test_token_is_resolved_once_per_session(monkeypatch):
    monkeypatch.delenv("S2RS_GLEAN_MCP_TOKEN", raising=False)
    lookups = {"n": 0}

    def fake_lookup():
        lookups["n"] += 1
        return TOKEN

    monkeypatch.setattr(glean_mcp_client, "lookup_token", fake_lookup)
    counter: dict = {}

    async def run():
        transport = httpx.MockTransport(_tools_handler(counter))
        async with GleanMcpClient(LOOPBACK, transport=transport) as client:
            await client.call_search({"query": "8.9.1"})
            await client.call_search({"query": "8.9.2"})

    asyncio.run(run())
    assert lookups["n"] == 1
    assert counter["auth"] and all(value == f"Bearer {TOKEN}" for value in counter["auth"])


def test_no_token_sends_no_authorization_header(monkeypatch):
    monkeypatch.delenv("S2RS_GLEAN_MCP_TOKEN", raising=False)
    monkeypatch.setattr(glean_mcp_client, "lookup_token", lambda: None)
    counter: dict = {}

    async def run():
        transport = httpx.MockTransport(_tools_handler(counter))
        async with GleanMcpClient(LOOPBACK, transport=transport) as client:
            await client.call_search({"query": "8.9.1"})

    asyncio.run(run())
    assert counter["auth"] and all(value is None for value in counter["auth"])


def test_server_error_does_not_echo_the_body():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text=f"internal detail {TOKEN}")

    async def run():
        transport = httpx.MockTransport(handler)
        async with GleanMcpClient(LOOPBACK, token=TOKEN, transport=transport) as client:
            with pytest.raises(GleanMcpError) as caught:
                await client.call_search({"query": "8.9.1"})
        assert caught.value.code == "http_error"
        assert TOKEN not in caught.value.message
        assert "internal detail" not in caught.value.message

    asyncio.run(run())


def test_host_rules_accept_instance_be_host_and_ipv6_loopback():
    hosted = "https://acme-be.glean.com/mcp/engineering"
    assert validate_mcp_endpoint(hosted) == hosted
    assert validate_mcp_endpoint("http://[::1]:9/mcp/x") == "http://[::1]:9/mcp/x"
    for url in ("https://glean.com/mcp/x", "https://developers.glean.com/mcp", "https://a.glean.com.evil.net/mcp/x"):
        with pytest.raises(GleanConfigError):
            validate_mcp_endpoint(url)


def test_stdio_shutdown_kills_grandchild_holding_stdout_open(tmp_path):
    """Simulates npx -> child holding stdout open and ignoring SIGTERM."""
    if os.name != "posix":
        pytest.skip("POSIX process group test")
    pid_file = tmp_path / "grandchild.pid"
    wrapper = tmp_path / "parent_with_grandchild.py"
    wrapper.write_text(
        "import json, os, signal, subprocess, sys\n"
        f"pid_file = {str(pid_file)!r}\n"
        "child = subprocess.Popen(\n"
        "    [sys.executable, '-c',\n"
        "     'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)'],\n"
        "    stdout=sys.stdout,\n"
        "    stderr=subprocess.DEVNULL,\n"
        ")\n"
        "open(pid_file, 'w', encoding='utf-8').write(str(child.pid))\n"
        "for line in sys.stdin:\n"
        "    msg = json.loads(line)\n"
        "    if 'id' not in msg:\n"
        "        continue\n"
        "    method = msg.get('method')\n"
        "    if method == 'initialize':\n"
        "        res = {'protocolVersion': '2025-06-18', 'capabilities': {}}\n"
        "    elif method == 'tools/list':\n"
        "        res = {'tools': [{'name': 'search', 'inputSchema': {'type': 'object', 'properties': {}}}]}\n"
        "    else:\n"
        "        res = {'content': []}\n"
        "    sys.stdout.write(json.dumps({'jsonrpc': '2.0', 'id': msg['id'], 'result': res}) + '\\n')\n"
        "    sys.stdout.flush()\n",
        encoding="utf-8",
    )

    async def run():
        client = StdioGleanMcpClient(sys.executable, [str(wrapper)])
        await client.__aenter__()
        tools = await client.list_tools()
        assert [tool["name"] for tool in tools] == ["search"]
        started = time.monotonic()
        await client.__aexit__(None, None, None)
        return time.monotonic() - started

    elapsed = asyncio.run(run())
    assert elapsed < 3.0
    grandchild_pid = int(pid_file.read_text(encoding="utf-8").strip())
    with pytest.raises(ProcessLookupError):
        os.kill(grandchild_pid, 0)
