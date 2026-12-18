import asyncio
import json
from unittest.mock import patch

from fastapi.testclient import TestClient

import server
from storage import LocalReportStore

REPORT_ID = "00000000-0000-0000-0000-000000000123"


async def _parse_with_store(
    store: LocalReportStore,
    source_path: str,
    *,
    anonymize: bool,
) -> None:
    await store.create_report_stub(REPORT_ID, "Anonymized Report", 0, "sparse")
    with patch.object(server, "store", store):
        await server._parse_report_background(
            REPORT_ID,
            source_path,
            0,
            anonymize=anonymize,
            report_name="customer-prod.log",
        )


def test_background_parse_anonymizes_logs_and_payload_before_persistence(tmp_path):
    source = tmp_path / "customer-prod.log"
    source.write_text(
        "2026-07-12 10:20:30.123 ERROR host=db-prod-01 "
        "connect 10.23.45.67 password=S2RS_RAW_SENTINEL_SECRET\n",
        encoding="utf-8",
    )
    store = LocalReportStore(tmp_path / "data")

    asyncio.run(_parse_with_store(store, str(source), anonymize=True))

    logs_blob = store._report_logs_path(REPORT_ID).read_text(encoding="utf-8")
    payload = asyncio.run(store.read_report_payload(REPORT_ID))
    persisted_blob = logs_blob + json.dumps(payload)
    assert "customer-prod.log" not in persisted_blob
    assert "db-prod-01" not in persisted_blob
    assert "10.23.45.67" not in persisted_blob
    assert "S2RS_RAW_SENTINEL_SECRET" not in persisted_blob
    assert payload["privacy"]["anonymized"] is True


def test_anonymized_directory_import_does_not_persist_local_source_paths(tmp_path):
    source_dir = tmp_path / "customer-prod-report"
    source_dir.mkdir()
    store = LocalReportStore(tmp_path / "data")

    asyncio.run(_parse_with_store(store, str(source_dir), anonymize=True))

    payload = asyncio.run(store.read_report_payload(REPORT_ID))
    fields = asyncio.run(store.get_report_fields(REPORT_ID, fields=["extracted_path"]))
    assert "report_root" not in payload
    assert "import_source_path" not in payload
    assert not fields.get("extracted_path")


def test_non_anonymized_parse_preserves_raw_log_values(tmp_path):
    source = tmp_path / "customer-prod.log"
    source.write_text(
        "2026-07-12 10:20:30.123 ERROR connect 10.23.45.67 "
        "password=S2RS_RAW_SENTINEL_SECRET\n",
        encoding="utf-8",
    )
    store = LocalReportStore(tmp_path / "data")

    asyncio.run(_parse_with_store(store, str(source), anonymize=False))

    logs_blob = store._report_logs_path(REPORT_ID).read_text(encoding="utf-8")
    assert "customer-prod.log" in logs_blob
    assert "10.23.45.67" in logs_blob
    assert "S2RS_RAW_SENTINEL_SECRET" in logs_blob


def test_anonymized_parse_failure_does_not_persist_raw_exception_text(tmp_path):
    source = tmp_path / "customer-prod.log"
    source.write_text("invalid", encoding="utf-8")
    store = LocalReportStore(tmp_path / "data")
    asyncio.run(store.create_report_stub(REPORT_ID, "Anonymized Report", 0, "sparse"))

    with (
        patch.object(server, "store", store),
        patch.object(
            server,
            "parse_sparse_report_file",
            side_effect=ValueError(
                "/private/customer-leaf-01/S2RS_RAW_SENTINEL_SECRET"
            ),
        ),
    ):
        asyncio.run(
            server._parse_report_background(
                REPORT_ID,
                str(source),
                0,
                anonymize=True,
                report_name="customer-prod.log",
            )
        )

    fields = asyncio.run(
        store.get_report_fields(
            REPORT_ID,
            fields=["status", "error", "progress_json"],
        )
    )
    persisted_blob = json.dumps(fields)
    assert fields["status"] == "error"
    assert "customer-leaf-01" not in persisted_blob
    assert "S2RS_RAW_SENTINEL_SECRET" not in persisted_blob


def test_rehydrate_rejects_anonymized_reports_without_mutating_payload(
    tmp_path,
):
    source_dir = tmp_path / "customer-leaf-01"
    source_dir.mkdir()
    store = LocalReportStore(tmp_path / "data")
    asyncio.run(store.create_report_stub(REPORT_ID, "Anonymized Report", 1, "directory"))
    original_payload = {
        "id": REPORT_ID,
        "report_name": "Anonymized Report",
        "privacy": {"anonymized": True},
        "nodes": [{"hostname": "NODE_1"}],
        "recommendations": [
            {"title": "Issue on NODE_1", "description": "host NODE_1 OOM"}
        ],
        "extended_diagnostics": {},
    }
    asyncio.run(store.write_report_payload(REPORT_ID, original_payload))
    raw_diagnostics = {
        "cpu_health": {
            "per_node": {
                "customer-leaf-01": {
                    "hostname": "customer-leaf-01",
                    "message": "connect 10.23.45.67",
                }
            }
        }
    }

    with (
        patch.object(server, "store", store),
        patch.object(
            server,
            "_resolve_allowed_import_path",
            return_value=source_dir,
        ),
        patch.object(
            server,
            "hydrate_extended_diagnostics",
            return_value=raw_diagnostics,
        ) as hydrate_mock,
    ):
        response = TestClient(
            server.app,
            raise_server_exceptions=False,
        ).post(
            f"/api/reports/{REPORT_ID}/rehydrate-diagnostics",
            json={"path": str(source_dir)},
        )

    payload = asyncio.run(store.read_report_payload(REPORT_ID))
    persisted_blob = json.dumps(payload)
    detail = response.json().get("detail") or response.json()
    assert response.status_code == 409
    assert detail.get("error") == "anonymized_rehydrate_unsupported"
    hydrate_mock.assert_not_called()
    assert payload["nodes"] == original_payload["nodes"]
    assert payload["recommendations"] == original_payload["recommendations"]
    assert payload.get("extended_diagnostics") == {}
    assert "customer-leaf-01" not in persisted_blob
    assert "10.23.45.67" not in persisted_blob
    assert payload["privacy"]["anonymized"] is True


def test_storage_hydration_never_exposes_raw_schema_under_concurrency(tmp_path, monkeypatch):
    store = LocalReportStore(tmp_path / "data")
    asyncio.run(store.create_report_stub(REPORT_ID, "Anonymized Report", 1, "directory"))
    seeded = {
        "id": REPORT_ID,
        "report_name": "Anonymized Report",
        "privacy": {"anonymized": True},
        "nodes": [
            {
                "hostname": "NODE_1",
                "information_schema_tables": [
                    {
                        "TABLE_SCHEMA": "customer_pii_db",
                        "TABLE_NAME": "users",
                        "TABLE_TYPE": "BASE TABLE",
                        "STORAGE_TYPE": "COLUMNSTORE",
                    }
                ],
            }
        ],
    }
    asyncio.run(store.write_report_payload(REPORT_ID, seeded))
    pre_call_cached = store._payload_cache.get(REPORT_ID).payload
    pre_call_snapshot = json.loads(json.dumps(pre_call_cached))

    original_write = store.write_report_payload

    async def slow_write(report_id, payload):
        await asyncio.sleep(0.05)
        await original_write(report_id, payload)

    monkeypatch.setattr(store, "write_report_payload", slow_write)

    async def run_pair():
        return await asyncio.gather(
            server.get_report_storage(REPORT_ID),
            server.get_report_storage(REPORT_ID),
        )

    with patch.object(server, "store", store):
        first, second = asyncio.run(run_pair())

    for response in (first, second):
        assert "customer_pii_db" not in json.dumps(response, default=str)
    assert "customer_pii_db" not in json.dumps(store._payload_cache.get(REPORT_ID).payload)
    assert pre_call_cached == pre_call_snapshot
    assert "table_storage" not in pre_call_cached
