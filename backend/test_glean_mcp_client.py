"""Loopback and hosted MCP endpoint rules. No live Glean server is contacted."""

import asyncio
import json
import logging

import httpx
import pytest

from glean_mcp_client import (
    GleanConfigError,
    GleanMcpAuthError,
    GleanMcpClient,
    GleanMcpError,
    callable_tool_names,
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
