"""Pagination contracts: GET /reports, /logs/search offset paging, full backup history."""
import asyncio
import os
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import server
from server import app
from storage import LocalReportStore
from validators import MAX_LOG_SEARCH_WINDOW, validate_offset_limit

REPORT_ID = "00000000-0000-0000-0000-000000000000"


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def store(tmp_path, monkeypatch):
    local = LocalReportStore(base_dir=tmp_path / "data")
    monkeypatch.setattr(server, "store", local)
    return local


def _uuid(i: int) -> str:
    return f"{i:08x}-0000-4000-8000-000000000000"


# ---------------------------------------------------------------------------
# validators.validate_offset_limit
# ---------------------------------------------------------------------------

def test_validate_offset_limit_normalizes():
    assert validate_offset_limit(None, None) == (0, 100)
    assert validate_offset_limit(-5, 0) == (0, 1)
    assert validate_offset_limit("7", "9999", max_limit=500) == (7, 500)
    assert validate_offset_limit("bad", "bad", default_limit=25) == (0, 25)


# ---------------------------------------------------------------------------
# GET /api/reports
# ---------------------------------------------------------------------------

def _seed_reports(store: LocalReportStore, n: int) -> list[str]:
    ids = [_uuid(i + 1) for i in range(n)]
    for rid in ids:
        _run(store.create_report_stub(rid, f"r-{rid[:8]}", 1, "zip"))
    return ids


def test_list_reports_limit_offset_and_total_header(client, store):
    ids = _seed_reports(store, 7)
    assert _run(store.count_reports()) == 7

    full = client.get("/api/reports")
    assert full.status_code == 200
    assert full.headers["X-Total-Count"] == "7"
    all_ids = [row["id"] for row in full.json()]
    assert sorted(all_ids) == sorted(ids)

    page1 = client.get("/api/reports", params={"limit": 3, "offset": 0})
    page2 = client.get("/api/reports", params={"limit": 3, "offset": 3})
    page3 = client.get("/api/reports", params={"limit": 3, "offset": 6})
    for res in (page1, page2, page3):
        assert res.status_code == 200
        assert isinstance(res.json(), list)
        assert res.headers["X-Total-Count"] == "7"
    paged = [row["id"] for res in (page1, page2, page3) for row in res.json()]
    assert paged == all_ids
    assert len(page3.json()) == 1

    past_end = client.get("/api/reports", params={"offset": 50})
    assert past_end.status_code == 200
    assert past_end.json() == []
    assert past_end.headers["X-Total-Count"] == "7"


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 501}, {"offset": -1}, {"limit": "abc"}])
def test_list_reports_invalid_params_422(client, store, params):
    assert client.get("/api/reports", params=params).status_code == 422


def test_list_reports_header_falls_back_without_count_reports(client, monkeypatch):
    class _MinimalStore:
        async def list_reports(self, limit=100, offset=0):
            rows = [{"id": _uuid(i + 1), "status": "ready"} for i in range(5)]
            return rows[offset:offset + limit]

    monkeypatch.setattr(server, "store", _MinimalStore())
    res = client.get("/api/reports", params={"limit": 2, "offset": 1})
    assert res.status_code == 200
    assert len(res.json()) == 2
    assert res.headers["X-Total-Count"] == "3"


# ---------------------------------------------------------------------------
# GET /api/reports/{id}/logs/search — parsed mode
# ---------------------------------------------------------------------------

def _parsed_logs(n: int) -> list[dict]:
    return [
        {
            "timestamp": f"2024-01-01 00:{i // 60:02d}:{i % 60:02d}",
            "severity": "ERROR",
            "message": f"needle event {i:03d}",
            "hostname": "node-a",
            "role": "leaf",
            "source": "memsql.log",
        }
        for i in range(n)
    ]


def _search(client, **params):
    params.setdefault("keyword", "needle")
    return client.get(f"/api/reports/{REPORT_ID}/logs/search", params=params)


def test_parsed_search_offset_pages(client, store):
    _run(store.create_report_stub(REPORT_ID, "r", 1, "zip"))
    _run(store.write_report_logs(REPORT_ID, _parsed_logs(25)))

    first = _search(client, max_results=10)
    assert first.status_code == 200
    body = first.json()
    assert body["search_mode"] == "parsed"
    assert body["offset"] == 0
    assert body["limit"] == 10
    assert body["max_window"] == MAX_LOG_SEARCH_WINDOW
    assert body["total"] == 25
    assert body["truncated"] is True

    pages = [body] + [_search(client, max_results=10, offset=o).json() for o in (10, 20)]
    for page in pages:
        assert page["total"] == 25
    assert [len(p["matches"]) for p in pages] == [10, 10, 5]
    assert pages[1]["offset"] == 10
    assert pages[2]["truncated"] is False

    messages = [m["message"] for p in pages for m in p["matches"]]
    assert messages == [f"needle event {i:03d}" for i in range(25)]

    beyond = _search(client, max_results=10, offset=30).json()
    assert beyond["matches"] == []
    assert beyond["total"] == 25
    assert beyond["truncated"] is False


def test_search_offset_at_window_returns_400(client, store):
    _run(store.create_report_stub(REPORT_ID, "r", 1, "zip"))
    res = _search(client, offset=MAX_LOG_SEARCH_WINDOW)
    assert res.status_code == 400
    assert res.json()["detail"]["error"] == "offset_out_of_range"


def test_search_window_shrinks_with_wide_context(client, store):
    assert server._log_search_window(2) == MAX_LOG_SEARCH_WINDOW
    assert server._log_search_window(0) == MAX_LOG_SEARCH_WINDOW
    wide = server._log_search_window(20)
    assert 2000 <= wide < MAX_LOG_SEARCH_WINDOW

    _run(store.create_report_stub(REPORT_ID, "r", 1, "zip"))
    _run(store.write_report_logs(REPORT_ID, _parsed_logs(5)))
    res = _search(client, context_lines=20, offset=wide)
    assert res.status_code == 400
    assert res.json()["detail"]["max_window"] == wide

    res = _search(client, context_lines=20)
    assert res.status_code == 200
    assert res.json()["max_window"] == wide


def test_search_page_clamped_to_window(client, store):
    _run(store.create_report_stub(REPORT_ID, "r", 1, "zip"))
    _run(store.write_report_logs(REPORT_ID, _parsed_logs(5)))
    res = _search(client, max_results=2000, offset=MAX_LOG_SEARCH_WINDOW - 1)
    assert res.status_code == 200
    body = res.json()
    assert body["matches"] == []
    assert body["limit"] == 2000
    assert body["total"] == 5


def test_parsed_storage_accepts_window_beyond_legacy_2000(store):
    _run(store.create_report_stub(REPORT_ID, "r", 1, "zip"))
    logs = [
        {"timestamp": "2024-01-01 00:00:00", "severity": "INFO", "message": f"needle {i}",
         "hostname": "node-a", "role": "leaf", "source": "memsql.log"}
        for i in range(2500)
    ]
    _run(store.write_report_logs(REPORT_ID, logs))
    matches, total, truncated = _run(store.search_report_logs(
        report_id=REPORT_ID, keyword="needle", regex=False, case_sensitive=False,
        severities=None, node_prefix=None, limit=MAX_LOG_SEARCH_WINDOW,
    ))
    assert total == 2500
    assert len(matches) == 2500
    assert truncated is False


# ---------------------------------------------------------------------------
# GET /api/reports/{id}/logs/search — raw mode
# ---------------------------------------------------------------------------

def _raw_root(base) -> str:
    root = os.path.join(str(base), "report_root")
    for node, start in (("node-a-LEAF", 0), ("node-b-LEAF", 30)):
        logs_dir = os.path.join(root, node, "memsqlTracelogs")
        os.makedirs(logs_dir)
        with open(os.path.join(logs_dir, "memsql_memsql.log"), "w") as fh:
            for i in range(start, start + 12):
                fh.write(f"{i} 2024-01-01 00:00:{i:02d}.000 ERROR: needle raw {i:02d}\n")
    return root


def test_raw_search_offset_pages(client, store, tmp_path):
    _run(store.create_report_stub(REPORT_ID, "r", 1, "tar.gz"))
    _run(store.set_extracted_path(REPORT_ID, _raw_root(tmp_path)))

    full = _search(client, max_results=100).json()
    assert full["search_mode"] == "raw"
    assert full["total"] == 24
    assert full["truncated"] is False
    full_lines = [m["line"] for m in full["matches"]]

    pages = [_search(client, max_results=10, offset=o).json() for o in (0, 10, 20)]
    for page in pages:
        assert page["search_mode"] == "raw"
        assert page["total"] == 24
        assert page["limit"] == 10
        assert page["max_window"] == MAX_LOG_SEARCH_WINDOW
    assert [p["offset"] for p in pages] == [0, 10, 20]
    assert [p["truncated"] for p in pages] == [True, True, False]
    assert [m["line"] for p in pages for m in p["matches"]] == full_lines
    assert pages[0]["matches"][0]["context_after"]


# ---------------------------------------------------------------------------
# Analysis path persists the full parser-capped backup history
# ---------------------------------------------------------------------------

def test_analysis_persists_full_backup_history(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    upload_dir = tmp_path / "uploads"
    data_dir.mkdir()
    upload_dir.mkdir()
    local = LocalReportStore(data_dir)
    monkeypatch.setattr(server, "store", local)
    monkeypatch.setattr(server, "UPLOAD_DIR", upload_dir)

    report_id = "77777777-7777-4777-8777-777777777777"
    _run(local.create_report_stub(report_id, "Synthetic", 10, "zip"))
    archive = upload_dir / "bundle.zip"
    archive.write_bytes(b"parser-is-mocked")
    _run(local.enqueue_analysis_job(report_id, {"archive_path": str(archive)}))
    assert _run(local.claim_analysis_job("worker", lease_seconds=60)) is not None

    backups = [
        {"BACKUP_ID": i, "DATABASE_NAME": "db", "STATUS": "Success",
         "START_TIMESTAMP": f"2024-01-{(i % 28) + 1:02d} 00:00:00"}
        for i in range(120)
    ]

    def fake_parse(*_args, **_kwargs):
        return {
            "parsed_at": datetime.now(timezone.utc).isoformat(),
            "detected_format": "zip",
            "raw_node_count": 1,
            "cluster_overview": {"version": "8.9.0"},
            "nodes": [{"hostname": "leaf-1"}],
            "recommendations": [],
            "logs": [],
            "backup_history": backups,
        }

    monkeypatch.setattr(server, "parse_report_archive_streaming", fake_parse)
    monkeypatch.setattr(server, "process_isolation_enabled", lambda: False)
    monkeypatch.setattr(
        server,
        "infer_deployment_method",
        lambda *_a, **_k: {"method": "unknown", "confidence": 0, "signals": []},
    )

    ok = _run(server._parse_report_background(
        report_id,
        str(archive),
        archive.stat().st_size,
        remove_source_after_parse=True,
        anonymize=False,
        lease_worker_id="worker",
        lease_seconds=60,
    ))
    assert ok is True
    payload = _run(local.read_report_payload(report_id))
    assert len(payload["backup_history"]) == 120
    assert payload["backup_history"][0]["BACKUP_ID"] == 0

    client = TestClient(app)
    overview = client.get(f"/api/reports/{report_id}/overview")
    assert overview.status_code == 200
    assert len(overview.json()["backup_history"]) == 120
    config = client.get(f"/api/reports/{report_id}/config")
    assert config.status_code == 200
    assert len(config.json()["backup_history"]) == 120
