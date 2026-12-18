"""Streamable HTTP replies delivered as text/event-stream on POST. No live server is contacted.

The legacy standalone GET /sse transport is never opened by the client; the tests assert that.
"""

import asyncio
import json

import httpx
import pytest

import glean_mcp_client
from glean_mcp_client import GleanMcpClient, GleanMcpError

TOKEN = "unit-test-mcp-token"
LOOPBACK = "http://127.0.0.1:9/mcp/x"
SEARCH_TOOL = {"name": "search", "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}}}
EVENT_STREAM = {"content-type": "text/event-stream"}
REQUEST_ID = 7


def _frame(payload: object) -> str:
    return f"data: {json.dumps(payload)}\n\n"


def _reply(request_id: object, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _default_result(method: str) -> dict:
    if method == "initialize":
        return {"protocolVersion": "2025-06-18", "capabilities": {}}
    if method == "tools/list":
        return {"tools": [SEARCH_TOOL]}
    return {"content": [{"type": "text", "text": "ok"}]}


def _server(seen: list, overrides: dict | None = None):
    """Answer every POST as an event stream. ``overrides`` maps a method to raw body bytes."""
    overrides = overrides or {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.headers.get("accept")))
        if request.method != "POST":
            return httpx.Response(405)
        body = json.loads(request.content.decode("utf-8"))
        method = body.get("method")
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method in overrides:
            return httpx.Response(200, headers=EVENT_STREAM, content=overrides[method](body["id"]))
        content = _frame(_reply(body["id"], _default_result(method))).encode("utf-8")
        return httpx.Response(200, headers=EVENT_STREAM, content=content)

    return handler


def _post(handler, message=None):
    async def run():
        transport = httpx.MockTransport(handler)
        async with GleanMcpClient(LOOPBACK, token=TOKEN, transport=transport) as client:
            return await client._post(
                message or {"jsonrpc": "2.0", "id": REQUEST_ID, "method": "tools/call", "params": {}}
            )

    return asyncio.run(run())


def test_event_stream_reply_is_parsed_and_only_post_is_used():
    seen: list = []
    reply = _post(_server(seen))
    assert reply["result"]["content"][0]["text"] == "ok"
    assert all(method == "POST" for method, _, _ in seen)
    assert all(path == "/mcp/x" for _, path, _ in seen)
    assert all("text/event-stream" in (accept or "") for _, _, accept in seen)


def test_full_search_flow_over_event_stream_only_calls_search(monkeypatch):
    monkeypatch.setattr(glean_mcp_client, "lookup_token", lambda: None)
    seen: list = []
    calls: list[str] = []

    async def run():
        transport = httpx.MockTransport(_server(seen))
        async with GleanMcpClient(LOOPBACK, token=TOKEN, transport=transport) as client:
            original = client._post

            async def spy(message):
                if message.get("method") == "tools/call":
                    calls.append(message["params"]["name"])
                return await original(message)

            client._post = spy
            return await client.call_search({"query": "8.9.1"})

    result = asyncio.run(run())
    assert result["content"][0]["text"] == "ok"
    assert calls == ["search"]
    assert not any(method == "GET" for method, _, _ in seen)


def test_multi_event_reply_skips_notifications_and_other_ids():
    def frames(request_id: object) -> bytes:
        text = (
            _frame({"jsonrpc": "2.0", "method": "notifications/message", "params": {"level": "info"}})
            + _frame(_reply(request_id + 100, {"content": [{"type": "text", "text": "other"}]}))
            + _frame(_reply(request_id, {"content": [{"type": "text", "text": "matched"}]}))
        )
        return text.encode("utf-8")

    reply = _post(_server([], {"tools/call": frames}))
    assert reply["result"]["content"][0]["text"] == "matched"


def test_multi_line_data_fields_are_joined_with_newlines():
    def frames(request_id: object) -> bytes:
        payload = json.dumps(_reply(request_id, {"content": [{"type": "text", "text": "split"}]}))
        # Split at a token boundary: newline is valid JSON whitespace, but not inside a string.
        head, tail = payload.split(", ", 1)
        text = f"data: {head},\ndata: {tail}\n\n"
        return text.encode("utf-8")

    reply = _post(_server([], {"tools/call": frames}))
    assert reply["result"]["content"][0]["text"] == "split"


def test_crlf_line_endings_and_missing_final_blank_line_are_accepted():
    def frames(request_id: object) -> bytes:
        return f"data: {json.dumps(_reply(request_id, {'content': []}))}".encode("utf-8")

    reply = _post(_server([], {"tools/call": frames}))
    assert reply["result"] == {"content": []}

    def crlf(request_id: object) -> bytes:
        return f"data: {json.dumps(_reply(request_id, {'content': []}))}\r\n\r\n".encode("utf-8")

    reply = _post(_server([], {"tools/call": crlf}))
    assert reply["result"] == {"content": []}


def test_oversized_stream_is_rejected_by_byte_cap():
    def frames(request_id: object) -> bytes:
        del request_id
        return b": " + b"a" * (glean_mcp_client._MAX_HTTP_BYTES + 16) + b"\n\n"

    with pytest.raises(GleanMcpError) as caught:
        _post(_server([], {"tools/call": frames}))
    assert caught.value.code == "response_too_large"


def test_too_many_events_are_rejected_before_the_reply():
    def frames(request_id: object) -> bytes:
        notification = _frame({"jsonrpc": "2.0", "method": "notifications/message", "params": {}})
        return (notification * (glean_mcp_client._MAX_SSE_EVENTS + 1)).encode("utf-8") + _frame(
            _reply(request_id, {"content": []})
        ).encode("utf-8")

    with pytest.raises(GleanMcpError) as caught:
        _post(_server([], {"tools/call": frames}))
    assert caught.value.code == "stream_limit"


def test_malformed_frame_is_rejected():
    def frames(request_id: object) -> bytes:
        del request_id
        return b"data: {not json}\n\n"

    with pytest.raises(GleanMcpError) as caught:
        _post(_server([], {"tools/call": frames}))
    assert caught.value.code == "invalid_response"


def test_non_utf8_frame_is_rejected():
    def frames(request_id: object) -> bytes:
        del request_id
        return b"data: \xff\xfe\n\n"

    with pytest.raises(GleanMcpError) as caught:
        _post(_server([], {"tools/call": frames}))
    assert caught.value.code == "invalid_response"


def test_stream_without_matching_reply_is_rejected():
    def frames(request_id: object) -> bytes:
        return _frame(_reply(request_id + 1, {"content": []})).encode("utf-8")

    with pytest.raises(GleanMcpError) as caught:
        _post(_server([], {"tools/call": frames}))
    assert caught.value.code == "invalid_response"


def test_rpc_error_event_for_the_request_is_reported():
    def frames(request_id: object) -> bytes:
        error = {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32000, "message": "internal detail"}}
        return _frame(error).encode("utf-8")

    with pytest.raises(GleanMcpError) as caught:
        _post(_server([], {"tools/call": frames}))
    assert caught.value.code == "rpc_error"
    assert "internal detail" not in caught.value.message
