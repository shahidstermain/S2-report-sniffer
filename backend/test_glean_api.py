"""HTTP contract for local Glean MCP. The MCP client is mocked; nothing is committed."""

import asyncio
import json
import os
import tempfile

os.environ["S2RS_DATA_DIR"] = tempfile.mkdtemp(prefix="s2rs-glean-api-")
os.environ["S2RS_DISABLE_GZIP"] = "1"
os.environ.pop("S2RS_GLEAN_MCP_TOKEN", None)
os.environ.pop("S2RS_GLEAN_MCP_COMMAND", None)
os.environ.pop("S2RS_GLEAN_MCP_ARGS", None)

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from glean_correlator import cache_get, cache_put, make_cache_key  # noqa: E402

TOKEN = "unit-test-mcp-token"
KEEP_ID = "11111111-1111-1111-1111-111111111111"
DROP_ID = "33333333-3333-3333-3333-333333333333"
UNKNOWN_ID = "22222222-2222-2222-2222-222222222222"
CLIENT = TestClient(server.app)
LOOPBACK = "http://127.0.0.1:9/mcp/x"


def _payload() -> dict:
    return {
        "health_score": 81,
        "health_grade": "B",
        "version": "8.9.12",
        "report_name": "customer-report",
        "privacy": {"anonymized": False},
        "recommendations": [{"checker_id": "oomKill", "title": "problem on leaf-a.example"}],
        "detected_log_patterns": [
            {"category": "oom", "title": "OOM Kill Detected", "sample": "leaf-a.example"}
        ],
        "nodes": [{"hostname": "leaf-a.example", "version": "8.9.12"}],
        "databases": [{"name": "salesdb"}],
    }


async def _seed(report_id: str) -> None:
    await server.store.create_report_stub(report_id, "customer-report", 10, "zip")
    await server.store.write_report_payload(report_id, _payload())
    await server.store.update_report_fields(report_id, {"status": "ready", "health_score": 81})


def setup_module() -> None:
    asyncio.run(_seed(KEEP_ID))
    asyncio.run(_seed(DROP_ID))


def test_unconfigured_status(monkeypatch):
    monkeypatch.delenv("S2RS_GLEAN_MCP_COMMAND", raising=False)
    monkeypatch.delenv("S2RS_GLEAN_MCP_ARGS", raising=False)
    monkeypatch.delenv("S2RS_GLEAN_MCP_TOKEN", raising=False)
    server.glean_settings.path.unlink(missing_ok=True)
    response = CLIENT.get("/api/glean/status")
    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is False
    assert body["enabled"] is False
    assert body["reachable"] is False
    assert body["tools"] == []
    for key in ("url", "command", "args", "token"):
        assert key not in body


def test_put_public_url_is_400():
    response = CLIENT.put(
        "/api/glean/config",
        json={"enabled": True, "transport": "http", "url": "https://example.com/mcp/x"},
    )
    assert response.status_code == 400


def test_put_stdio_is_400():
    response = CLIENT.put(
        "/api/glean/config",
        json={"enabled": True, "transport": "stdio", "command": "/bin/echo"},
    )
    assert response.status_code == 400


def test_put_developers_host_is_400():
    response = CLIENT.put(
        "/api/glean/config",
        json={"enabled": True, "transport": "http", "url": "https://developers.glean.com/mcp/x"},
    )
    assert response.status_code == 400


def test_settings_json_contains_no_token(monkeypatch):
    monkeypatch.setenv("S2RS_GLEAN_MCP_TOKEN", TOKEN)
    response = CLIENT.put(
        "/api/glean/config",
        json={"enabled": True, "transport": "http", "url": LOOPBACK},
    )
    assert response.status_code == 200
    assert TOKEN not in response.text
    assert "url" not in response.json()
    saved = json.loads(server.glean_settings.path.read_text(encoding="utf-8"))
    assert TOKEN not in json.dumps(saved)
    assert set(saved) == {"enabled", "transport", "url"}
    assert (server.glean_settings.path.stat().st_mode & 0o777) == 0o600


def test_unknown_report_is_404():
    response = CLIENT.post(f"/api/glean/reports/{UNKNOWN_ID}/enrich", json={})
    assert response.status_code == 404


def test_cross_origin_post_is_403():
    response = CLIENT.post(
        f"/api/glean/reports/{UNKNOWN_ID}/enrich",
        json={},
        headers={"Origin": "https://example.com"},
    )
    assert response.status_code == 403


def test_enrich_does_not_change_report_bytes_or_health_score(monkeypatch):
    path = server.store._report_payload_path(KEEP_ID)
    before = path.read_bytes()
    score = json.loads(before)["health_score"]
    monkeypatch.setenv("S2RS_GLEAN_MCP_TOKEN", TOKEN)
    configured = CLIENT.put(
        "/api/glean/config",
        json={"enabled": True, "transport": "http", "url": LOOPBACK},
    )
    assert configured.status_code == 200

    async def fake_call_search(self, arguments_or_builder):
        del self, arguments_or_builder
        return {"content": [{"type": "text", "text": "opaque glean text"}]}

    async def fail_write(*args, **kwargs):
        del args, kwargs
        raise AssertionError("write_report_payload must not run during enrich")

    monkeypatch.setattr(server.GleanMcpClient, "call_search", fake_call_search)
    monkeypatch.setattr(server.store, "write_report_payload", fail_write)
    response = CLIENT.post(
        f"/api/glean/reports/{KEEP_ID}/enrich",
        json={"case_id": "#123456"},
    )
    assert response.status_code == 200
    body = response.json()
    rendered = json.dumps(body)
    assert body["mode"] == "anonymized"
    assert body["report_id"] == KEEP_ID
    assert body["status"] == "ok"
    assert "customer-report" not in rendered
    assert "leaf-a.example" not in rendered
    assert "salesdb" not in rendered
    assert TOKEN not in rendered
    assert path.read_bytes() == before
    assert json.loads(path.read_bytes())["health_score"] == score


def test_delete_drops_the_cache_entry():
    key = make_cache_key(DROP_ID, None, "abc123")
    cache_put(DROP_ID, key, {"summary": "cached", "status": "ok"})
    assert cache_get(key) is not None
    response = CLIENT.delete(f"/api/reports/{DROP_ID}")
    assert response.status_code == 200
    assert cache_get(key) is None


def test_raw_mode_is_rejected_before_any_outbound_call(monkeypatch):
    async def fail_call(self, arguments_or_builder):
        del self, arguments_or_builder
        raise AssertionError("no Glean call may run for a raw-mode request")

    monkeypatch.setattr(server.GleanMcpClient, "call_search", fail_call)
    response = CLIENT.post(
        f"/api/glean/reports/{KEEP_ID}/enrich",
        json={"case_id": "654321", "mode": "raw", "refresh": True},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["error"] == "unsupported_mode"


def test_put_token_field_is_400():
    response = CLIENT.put(
        "/api/glean/config",
        json={"enabled": True, "transport": "http", "url": LOOPBACK, "token": TOKEN},
    )
    assert response.status_code == 400
    assert TOKEN not in response.text


def test_raw_text_is_capped_and_unparsed_flag_is_set(monkeypatch):
    configured = CLIENT.put(
        "/api/glean/config",
        json={"enabled": True, "transport": "http", "url": LOOPBACK},
    )
    assert configured.status_code == 200

    async def big_text(self, arguments_or_builder):
        del self, arguments_or_builder
        return {"content": [{"type": "text", "text": "opaque " * 5000}]}

    monkeypatch.setattr(server.GleanMcpClient, "call_search", big_text)
    response = CLIENT.post(
        f"/api/glean/reports/{KEEP_ID}/enrich",
        json={"case_id": "654321", "refresh": True},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["parsed"] is False
    assert len(body["raw_text"]) <= server._GLEAN_RAW_TEXT_LIMIT
    assert body["zendesk"] == [] and body["slack"] == []
