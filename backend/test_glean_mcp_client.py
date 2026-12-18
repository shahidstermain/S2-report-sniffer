"""Loopback and hosted MCP endpoint rules. No live Glean server is contacted."""

import asyncio
import json
import logging
from types import SimpleNamespace

import httpx
import pytest

import glean_mcp_client
from glean_mcp_client import (
    GleanConfigError,
    GleanMcpAuthError,
    GleanMcpClient,
    GleanMcpError,
    _MCP_REMOTE_PACKAGE,
    callable_tool_names,
    delete_keychain_token,
    oauth_stdio_invocation,
    resolve_npx_executable,
    save_keychain_token,
    stdio_child_env,
    validate_mcp_endpoint,
)

TOKEN = "unit-test-mcp-token"
LOOPBACK = "http://127.0.0.1:9/mcp/x"
HOSTED = "https://acme.glean.com/mcp/engineering"


def test_rejects_disallowed_endpoints():
    rejected = [
        "https://developers.glean.com/mcp/x",
        "http://acme.glean.com/mcp/x",
        "https://user:pass@acme.glean.com/mcp/engineering",
        "https://acme.glean.com/mcp/engineering?q=1",
        "https://acme.glean.com/mcp/engineering#section",
        "https://evil.com/mcp/x",
        "http://8.8.8.8/mcp/x",
        "https://foo.bar.glean.com/mcp/x",
        "file:///tmp/mcp",
    ]
    for url in rejected:
        with pytest.raises(GleanConfigError):
            validate_mcp_endpoint(url)


def test_accepts_loopback_and_single_label_host():
    assert validate_mcp_endpoint(LOOPBACK) == LOOPBACK
    assert validate_mcp_endpoint(HOSTED) == HOSTED
    assert validate_mcp_endpoint("https://localhost:8443/mcp/x") == "https://localhost:8443/mcp/x"


def test_allowlist_is_exact_search_name():
    tools = [
        {"name": "search"},
        {"name": "read_document"},
        {"name": "chat"},
        {"name": "memory"},
        {"name": "run_tool"},
        {"name": "docs_search"},
        {"name": "docs_fetch"},
        {"name": "company_search"},
        {"name": "glean_search"},
        {"name": "create_ticket"},
    ]
    assert callable_tool_names(tools) == ["search"]


def _tools():
    return [
        {
            "name": "search",
            "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        },
        {"name": "read_document", "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}}},
        {"name": "chat", "inputSchema": {"type": "object", "properties": {"message": {"type": "string"}}}},
        {"name": "company_search", "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}}},
        {"name": "create_ticket", "inputSchema": {"type": "object", "properties": {"title": {"type": "string"}}}},
    ]


def test_tools_list_calls_only_search():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body)
        method = body.get("method")
        if method == "initialize":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {"protocolVersion": "2025-06-18", "capabilities": {}},
                },
            )
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/list":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"tools": _tools()}})
        if method == "tools/call":
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "id": body["id"], "result": {"content": [{"type": "text", "text": "ok"}]}},
            )
        return httpx.Response(500)

    async def run():
        transport = httpx.MockTransport(handler)
        async with GleanMcpClient(LOOPBACK, token=TOKEN, transport=transport) as client:
            assert client._http is not None
            assert client._http.follow_redirects is False
            assert client._http._trust_env is False
            await client.call_search({"query": "8.9.1"})

    asyncio.run(run())
    invoked = [call["params"]["name"] for call in calls if call.get("method") == "tools/call"]
    assert invoked == ["search"]
    assert all(call.get("params", {}).get("name") != "read_document" for call in calls)
    assert all(call.get("params", {}).get("name") != "chat" for call in calls)


def test_401_is_not_retried():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(401)

    async def run():
        transport = httpx.MockTransport(handler)
        async with GleanMcpClient(LOOPBACK, token=TOKEN, transport=transport) as client:
            with pytest.raises(GleanMcpAuthError):
                await client.call_search({"query": "8.9.1"})

    asyncio.run(run())
    assert calls["n"] == 1


def test_redirect_is_not_followed():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "evil.com":
            return httpx.Response(200, json={"hijacked": True})
        return httpx.Response(302, headers={"Location": "https://evil.com/mcp/x"})

    async def run():
        transport = httpx.MockTransport(handler)
        async with GleanMcpClient(LOOPBACK, token=TOKEN, transport=transport) as client:
            with pytest.raises(GleanMcpError) as caught:
                await client.call_search({"query": "8.9.1"})
        assert caught.value.code == "redirect_rejected"

    asyncio.run(run())
    assert seen == [LOOPBACK]
    assert all("evil.com" not in url for url in seen)


def test_token_never_appears_in_captured_logs(caplog, monkeypatch):
    monkeypatch.setenv("S2RS_GLEAN_MCP_TOKEN", TOKEN)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == f"Bearer {TOKEN}"
        body = json.loads(request.content.decode("utf-8"))
        if body.get("method") == "notifications/initialized":
            return httpx.Response(202)
        if body.get("method") == "tools/list":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"tools": _tools()}})
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body.get("id", 1),
                "result": {"protocolVersion": "2025-06-18", "capabilities": {}}
                if body.get("method") == "initialize"
                else {"content": [{"type": "text", "text": "ok"}]},
            },
        )

    async def run():
        transport = httpx.MockTransport(handler)
        async with GleanMcpClient(LOOPBACK, token=TOKEN, transport=transport) as client:
            await client.call_search(lambda schema: {"query": "8.9.1"})

    caplog.set_level(logging.DEBUG)
    asyncio.run(run())
    rendered = "\n".join(record.getMessage() for record in caplog.records)
    assert TOKEN not in rendered
    assert TOKEN not in caplog.text


def test_save_keychain_token_uses_stdin_hex_not_argv(monkeypatch):
    seen: dict[str, object] = {}

    def fake_run(argv, **kwargs):
        seen["argv"] = argv
        seen["input"] = kwargs.get("input", "")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(glean_mcp_client, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(glean_mcp_client.subprocess, "run", fake_run)
    save_keychain_token(TOKEN)
    assert seen["argv"] == ["/usr/bin/security", "-i"]
    assert TOKEN not in str(seen["argv"])
    assert TOKEN.encode("utf-8").hex() in str(seen["input"])
    assert TOKEN not in str(seen["input"])


def test_delete_keychain_token_accepts_missing_item(monkeypatch):
    def fake_run(argv, **kwargs):
        del kwargs
        assert argv[:2] == ["/usr/bin/security", "delete-generic-password"]
        return SimpleNamespace(returncode=44, stdout="", stderr="")

    monkeypatch.setattr(glean_mcp_client, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(glean_mcp_client.subprocess, "run", fake_run)
    assert delete_keychain_token() is True


def test_oauth_stdio_invocation_is_fixed_and_strict(monkeypatch):
    monkeypatch.setattr(glean_mcp_client, "resolve_npx_executable", lambda: "/opt/homebrew/bin/npx")
    cmd, args = oauth_stdio_invocation("https://acme.glean.com/mcp/engineering")
    assert cmd == "/opt/homebrew/bin/npx"
    assert args == ["-y", _MCP_REMOTE_PACKAGE, "https://acme.glean.com/mcp/engineering"]
    assert args[1].startswith("mcp-remote@")

    with pytest.raises(GleanConfigError):
        oauth_stdio_invocation(LOOPBACK)

    with pytest.raises(GleanConfigError):
        oauth_stdio_invocation("https://evil.com/mcp/x")


def test_resolve_npx_under_finder_minimal_path(tmp_path, monkeypatch):
    """Finder launches use PATH=/usr/bin:/bin:/usr/sbin:/sbin — Homebrew must still resolve."""
    brew_bin = tmp_path / "opt" / "homebrew" / "bin"
    brew_bin.mkdir(parents=True)
    npx = brew_bin / "npx"
    npx.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    npx.chmod(0o755)
    node = brew_bin / "node"
    node.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    node.chmod(0o755)

    monkeypatch.setattr(
        glean_mcp_client,
        "_NPX_CANDIDATES",
        (str(npx), "/usr/local/bin/npx", "/usr/bin/npx"),
    )
    monkeypatch.setattr(glean_mcp_client, "_user_manager_npx_candidates", lambda: [])
    monkeypatch.setenv("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
    monkeypatch.setattr(glean_mcp_client.shutil, "which", lambda _name: None)

    resolved = resolve_npx_executable()
    assert resolved == str(npx)

    env = stdio_child_env(resolved, base={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"})
    assert env["PATH"].startswith(f"{brew_bin}:")
    assert "/usr/bin" in env["PATH"]


def test_resolve_npx_finds_nvm_style_install(tmp_path, monkeypatch):
    nvm_root = tmp_path / ".nvm" / "versions" / "node"
    older = nvm_root / "v18.0.0" / "bin"
    newer = nvm_root / "v22.11.0" / "bin"
    older.mkdir(parents=True)
    newer.mkdir(parents=True)
    (older / "npx").write_text("#!/bin/sh\n", encoding="utf-8")
    (older / "npx").chmod(0o755)
    (newer / "npx").write_text("#!/bin/sh\n", encoding="utf-8")
    (newer / "npx").chmod(0o755)

    monkeypatch.setattr(glean_mcp_client, "_NPX_CANDIDATES", ("/missing/npx",))
    monkeypatch.setattr(glean_mcp_client.shutil, "which", lambda _name: None)
    monkeypatch.setenv("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
    monkeypatch.setattr(
        glean_mcp_client,
        "_user_manager_npx_candidates",
        lambda: [
            str(newer / "npx"),
            str(older / "npx"),
        ],
    )
    assert resolve_npx_executable() == str(newer / "npx")
