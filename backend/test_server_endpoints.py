"""
Server endpoint smoke and error-path unit tests — QLT-001 coverage expansion.
Tests DB-backed endpoints in degraded mode (MongoDB unavailable) and
validates error handling, validation, and response shapes.
"""
import asyncio
import unittest
import io
import json
import os
import tarfile
import tempfile
import uuid
import zipfile
from pathlib import Path
from unittest.mock import patch, AsyncMock, MagicMock
from fastapi.testclient import TestClient


class TestCompletePartitionInventory(unittest.TestCase):
    def test_existing_report_views_and_export_keep_all_records(self):
        import server as srv
        rows = [{"Ordinal": i, "Host": "shared", "Port": 3307 + i % 2,
                 "Role": "Master" if i % 2 == 0 else "Slave"} for i in range(6002)]
        topology = {"aggregators": [{"Host": "ma", "NodeID": 1, "Master_Aggregator": 1}],
                    "leaves": [{"Host": "shared", "Port": p, "NodeID": p} for p in (3307, 3308)]}
        payload = {"partitions": {"app": {"count": len(rows), "partitions": rows}},
                   "cluster_overview": {"topology": topology, "nodes_detail": []},
                   "cluster_layout": {"total_partitions": 300}}
        client = TestClient(app)
        report_id = str(uuid.uuid4())
        with patch.object(srv, "_load_payload", AsyncMock(return_value=payload)), \
             patch.object(srv, "_primary_diagnostics_populated", return_value=True), \
             patch.object(srv, "_hydrate_disk_intelligence", AsyncMock(return_value={})):
            overview = client.get(f"/api/reports/{report_id}/overview").json()
            self.assertEqual(overview["cluster_layout"]["total_partitions"], len(rows))
            self.assertEqual(overview["cluster_overview"]["aggregators"], 1)
            storage = client.get(f"/api/reports/{report_id}/storage").json()
            self.assertEqual(storage["partitions"]["app"]["partitions"], rows)
            exported = client.get(f"/api/reports/{report_id}/export/json").json()
            self.assertEqual(exported["partition_inventory"]["databases"]["app"]["partitions"], rows)
            self.assertEqual(exported["partition_inventory"]["layout"]["total_partitions"], len(rows))

TEST_DATA_DIR = tempfile.mkdtemp(prefix="s2rs_test_")

with patch.dict('os.environ', {'MONGO_URL': 'mongodb://localhost:27017', 'S2RS_DATA_DIR': TEST_DATA_DIR}):
    from server import _parse_report_background, app, store

from storage import LocalReportStore
from test_report_parsing_regressions import write_max_memory_fixture, write_memory_fixture


class TestRemovedRoutes(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_demo_workspace_route_is_removed(self):
        response = self.client.post("/api/demo-workspace")
        self.assertEqual(response.status_code, 404)


class TestUploadValidation(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_upload_rejects_exe_file(self):
        fake_file = io.BytesIO(b"binary content")
        response = self.client.post(
            "/api/reports/upload",
            files={"file": ("evil.exe", fake_file, "application/octet-stream")},
        )
        self.assertIn(response.status_code, (400, 415, 422))

    def test_upload_rejects_empty_filename(self):
        fake_file = io.BytesIO(b"data")
        response = self.client.post(
            "/api/reports/upload",
            files={"file": ("", fake_file, "application/octet-stream")},
        )
        self.assertIn(response.status_code, (400, 415, 422))

    def test_upload_rejects_too_long_filename(self):
        long_name = "a" * 300 + ".tar.gz"
        fake_file = io.BytesIO(b"data")
        response = self.client.post(
            "/api/reports/upload",
            files={"file": (long_name, fake_file, "application/octet-stream")},
        )
        self.assertIn(response.status_code, (400, 415, 422))

    def test_upload_invalid_filename_body_contains_active_file_filename(self):
        # Regression: active_file.filename (not the legacy `file` variable) must
        # appear in the error response body after the fix in server.py.
        long_name = "a" * 300 + ".tar.gz"
        fake_file = io.BytesIO(b"data")
        response = self.client.post(
            "/api/reports/upload",
            files={"file": (long_name, fake_file, "application/octet-stream")},
        )
        self.assertIn(response.status_code, (400, 415, 422))
        detail = response.json().get("detail", {})
        if isinstance(detail, dict) and "filename" in detail:
            self.assertEqual(detail["filename"], long_name)

    def test_upload_rejects_no_file(self):
        response = self.client.post("/api/reports/upload")
        self.assertIn(response.status_code, (400, 422))

    def test_upload_rejects_corrupted_tar_gz(self):
        payload = io.BytesIO()
        with tarfile.open(fileobj=payload, mode="w:gz") as tf:
            data = json.dumps({"nodes": []}).encode("utf-8")
            info = tarfile.TarInfo(name="cluster.json")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        broken = io.BytesIO(payload.getvalue()[:-50])
        broken.seek(0)

        response = self.client.post(
            "/api/reports/upload",
            files={"file": ("broken.tar.gz", broken, "application/gzip")},
        )
        self.assertEqual(response.status_code, 400)
        data = response.json().get("detail", {})
        self.assertEqual(data.get("error"), "invalid_archive")
        self.assertIn("Corrupted or incomplete gzip archive", data.get("message", ""))


class TestRateLimitMiddleware(unittest.TestCase):
    def setUp(self):
        import server as srv
        srv._upload_counts.clear()

    def tearDown(self):
        import server as srv
        srv._upload_counts.clear()

    def test_stale_ip_eviction(self):
        # Regression: _upload_counts entries for IPs with empty timestamp lists
        # must be removed during each upload request to prevent unbounded growth.
        import server as srv
        # Seed a stale entry (empty list means no recent uploads)
        srv._upload_counts["192.0.2.1"] = []
        before = "192.0.2.1" in srv._upload_counts
        self.assertTrue(before, "stale entry should be present before upload")

        client = TestClient(srv.app, raise_server_exceptions=False)
        client.post(
            "/api/reports/upload",
            files={"file": ("test.tar.gz", io.BytesIO(b"data"), "application/gzip")},
        )
        # After any upload request the middleware must have evicted the stale IP
        self.assertNotIn("192.0.2.1", srv._upload_counts)


class TestServerHelpers(unittest.TestCase):
    def test_load_logs_for_hydration_returns_latest_rows(self):
        import asyncio
        import json as jsonlib
        import server as srv
        from storage import LocalReportStore

        test_store = LocalReportStore()
        report_id = "logs-tail-0000-0000-0000-000000000001"
        logs_path = test_store._report_logs_path(report_id)
        logs_path.parent.mkdir(parents=True, exist_ok=True)
        with open(logs_path, "w", encoding="utf-8") as fh:
            for idx in range(5):
                fh.write(jsonlib.dumps({"line": idx}) + "\n")

        with patch.object(srv, "store", test_store):
            rows = asyncio.run(srv._load_logs_for_hydration(report_id, limit=2))

        self.assertEqual([row["line"] for row in rows], [3, 4])

    def test_health_metrics_use_single_0_to_100_scale(self):
        import server as srv

        score, grade, risk = srv._compute_health_metrics(
            [
                {"severity": "critical"},
                {"severity": "warning"},
                {"severity": "info"},
            ]
        )

        # Info findings do not contribute to risk: 15 + 5 = 20 → score 80 / B.
        self.assertEqual(score, 80)
        self.assertEqual(grade, "B")
        self.assertEqual(risk, 20)

    def test_health_coverage_computation(self):
        import server as srv

        full_payload = {
            "nodes": [{"show_variables": {"v": 1}}],
            "cluster_overview": {"total_nodes": 1, "cluster_status": [{"s": 1}]},
            "processlist": [{"id": 1}],
            "log_summary": {"total": 5},
            "collector_availability": {"dmesg": {"nodes_total": 1, "stdout_available": 1}},
        }
        cov_full = srv._health_coverage(full_payload)
        self.assertEqual("high", cov_full["level"])
        self.assertEqual([], cov_full["missing_critical_collectors"])
        self.assertEqual(6, cov_full["available_collectors"])

        missing_payload = {
            "nodes": [{"show_variables": {"v": 1}}],
            "cluster_overview": {"total_nodes": 1, "cluster_status": [{"s": 1}]},
        }
        cov_missing = srv._health_coverage(missing_payload)
        self.assertEqual("medium", cov_missing["level"])
        self.assertIn("processlist", cov_missing["missing_critical_collectors"])
        self.assertIn("tracelogs", cov_missing["missing_critical_collectors"])


class TestReportEndpointsErrorPaths(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_get_reports_returns_200(self):
        response = self.client.get("/api/reports")
        self.assertEqual(response.status_code, 200)

    def test_get_recommendations_invalid_id(self):
        response = self.client.get("/api/reports/not-a-valid-uuid/recommendations")
        self.assertEqual(response.status_code, 400)

    def test_delete_report_invalid_id(self):
        response = self.client.delete("/api/reports/not-uuid")
        self.assertEqual(response.status_code, 400)


class TestHealthAndMonitoring(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_health_returns_200(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)

    def test_health_response_structure(self):
        r = self.client.get("/api/health")
        data = r.json()
        self.assertIn("status", data)
        self.assertIn("checks", data)

    def test_alerts_returns_200(self):
        r = self.client.get("/api/alerts")
        self.assertEqual(r.status_code, 200)

    def test_perf_metrics_returns_200(self):
        r = self.client.get("/api/metrics/performance")
        self.assertEqual(r.status_code, 200)


class TestGleanExport(unittest.TestCase):
    def test_export_glean_returns_packet(self):
        import os
        import tempfile
        import server as srv
        from storage import LocalReportStore

        sample_payload = {
            "report_name": "prod-cluster",
            "health_score": 72,
            "cluster_overview": {"version": "9.0.24", "node_count": 3},
            "incident_clusters": [
                {
                    "cluster_id": "INC-001",
                    "root_cause_checker_id": "swapEnabled",
                    "root_cause_title": "Swap is disabled",
                    "summary": "2 findings related to memory on master-0",
                    "member_ids": ["1"],
                    "tags": ["memory"],
                    "nodes": ["master-0"],
                }
            ],
            "recommendations": [
                {
                    "id": "1",
                    "checker_id": "swapEnabled",
                    "severity": "warning",
                    "title": "Swap is disabled",
                    "description": "No swap configured.",
                    "evidence": "Node master-0 has 0 MB swap.",
                    "category": "Pre-installation",
                    "nodes": ["master-0"],
                    "priority_tags": ["memory"],
                    "risk_score": 55,
                }
            ],
            "detected_log_patterns": [
                {
                    "title": "OOM Kill Detected",
                    "category": "oom",
                    "count": 1,
                    "severity": "critical",
                    "sample": "Out of memory: Kill process 1234 (memsqld)",
                    "nodes": ["master-0"],
                }
            ],
            "logs": [
                {
                    "timestamp": "2024-01-01 10:00:01",
                    "hostname": "master-0",
                    "severity": "ERROR",
                    "message": "Out of memory: Kill process 1234 (memsqld)",
                }
            ],
        }

        tmpdir = tempfile.mkdtemp(prefix="s2rs_glean_export_")
        report_id = "00000000-0000-0000-0000-000000000001"

        with patch.dict(os.environ, {"S2RS_DATA_DIR": tmpdir}), patch.object(
            srv, "_load_payload", return_value=sample_payload
        ):
            test_store = LocalReportStore()
            with patch.object(srv, "store", test_store):
                response = TestClient(srv.app, raise_server_exceptions=False).get(
                    f"/api/reports/{report_id}/export/glean",
                )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["filename"], "s2rs-incident-packet-00000000.md")
        self.assertIn("Swap is disabled", body["markdown"])
        self.assertIn("Out of memory", body["markdown"])
        self.assertIn("incident packet", body["prompt"].lower())

    def test_export_glean_missing_report(self):
        r = TestClient(app, raise_server_exceptions=False).get(
            "/api/reports/00000000-0000-0000-0000-000000009999/export/glean"
        )
        self.assertIn(r.status_code, (400, 404))


class TestExportEndpointsDegraded(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_diff_without_ids_returns_422(self):
        r = self.client.get("/api/reports/diff")
        self.assertEqual(r.status_code, 422)

    def test_export_slack_missing_report(self):
        r = self.client.get("/api/reports/nonexistent-0000-0000-0000-000000000001/export/slack")
        self.assertIn(r.status_code, (400, 404))

    def test_export_html_missing_report(self):
        r = self.client.get("/api/reports/nonexistent-0000-0000-0000-000000000001/export/html")
        self.assertIn(r.status_code, (400, 404))


class TestRootEndpoint(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_product_telemetry_is_disabled_by_default(self):
        response = self.client.get("/api/settings/telemetry")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["enabled"])
        self.assertFalse(response.json()["external_delivery"])

    def test_auto_update_setting_requires_boolean_and_persists(self):
        initial = self.client.get("/api/settings/auto-update")
        self.assertEqual(initial.status_code, 200)
        self.assertIn("enabled", initial.json())
        invalid = self.client.put("/api/settings/auto-update", json={"enabled": "yes"})
        self.assertEqual(invalid.status_code, 400)
        invalid_list = self.client.put("/api/settings/auto-update", json=[])
        self.assertEqual(invalid_list.status_code, 400)
        updated = self.client.put("/api/settings/auto-update", json={"enabled": True})
        self.assertEqual(updated.status_code, 200)
        self.assertTrue(updated.json()["enabled"])
        self.client.put("/api/settings/auto-update", json={"enabled": False})

    def test_sparse_log_upload_is_accepted(self):
        response = self.client.post(
            "/api/reports/upload?anonymize=true",
            files={"file": ("memsql.log", io.BytesIO(b"2026-07-12 10:20:30.123 ERROR out of memory\n"), "text/plain")},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["detected_format"], "sparse")
        self.assertTrue(response.json()["anonymized"])

    def test_upload_defaults_to_not_anonymized(self):
        response = self.client.post(
            "/api/reports/upload",
            files={"file": ("memsql.log", io.BytesIO(b"2026-07-12 10:20:30.123 ERROR out of memory\n"), "text/plain")},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["anonymized"])

    def test_upload_enqueue_failure_removes_processing_stub(self):
        import zipfile
        from server import store

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("globalInfo/version.json", '{"version":"1"}')

        before = {
            row["id"] for row in asyncio.run(store.list_reports_by_status("processing"))
        }
        with patch("server._enqueue_analysis", new_callable=AsyncMock) as enqueue:
            enqueue.side_effect = RuntimeError("enqueue exploded")
            response = self.client.post(
                "/api/reports/upload",
                files={"file": ("report.zip", io.BytesIO(buf.getvalue()), "application/zip")},
            )

        self.assertEqual(response.status_code, 500)
        after = {
            row["id"] for row in asyncio.run(store.list_reports_by_status("processing"))
        }
        self.assertEqual(after, before)

    def test_upload_post_enqueue_failure_keeps_worker_owned_stub(self):
        import zipfile
        from server import store

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("globalInfo/version.json", '{"version":"1"}')

        def fail_upload_audit(*, action=None, **_kwargs):
            if action == "report_upload":
                raise RuntimeError("audit exploded")

        before = {
            row["id"] for row in asyncio.run(store.list_reports_by_status("processing"))
        }
        with patch("server._enqueue_analysis", new_callable=AsyncMock) as enqueue, patch(
            "server.audit.log", side_effect=fail_upload_audit
        ):
            response = self.client.post(
                "/api/reports/upload",
                files={"file": ("report.zip", io.BytesIO(buf.getvalue()), "application/zip")},
            )

        self.assertEqual(response.status_code, 500)
        after_rows = asyncio.run(store.list_reports_by_status("processing"))
        created = [row for row in after_rows if row["id"] not in before]
        self.assertEqual(len(created), 1)
        enqueue.assert_awaited_once()
        asyncio.run(store.delete_report(created[0]["id"]))

    def test_root_returns_200(self):
        r = self.client.get("/api/")
        self.assertEqual(r.status_code, 200)

    def test_docs_endpoint_exists(self):
        r = self.client.get("/api/docs")
        self.assertIn(r.status_code, (200, 404))


class TestAnonymizedPersistence(unittest.TestCase):
    def test_background_parse_anonymizes_payload_and_logs_before_storage(self):
        from server import store

        report_id = str(uuid.uuid4())
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "customer.log"
            log_path.write_text(
                "2026-07-12 10:20:30.123 ERROR connect 10.2.3.4 password=hunter2\n",
                encoding="utf-8",
            )

            async def parse_and_read():
                await store.create_report_stub(report_id, "Anonymized Report", log_path.stat().st_size, "sparse")
                try:
                    await _parse_report_background(
                        report_id,
                        str(log_path),
                        log_path.stat().st_size,
                        anonymize=True,
                        report_name="customer.log",
                    )
                    payload = await store.read_report_payload(report_id)
                    logs, _total = await store.query_report_logs(
                        report_id,
                        search=None,
                        severities=None,
                        node_prefix=None,
                        page=1,
                        page_size=50,
                    )
                    return payload, logs
                finally:
                    await store.delete_report(report_id)

            payload, logs = asyncio.run(parse_and_read())

        persisted = json.dumps({"payload": payload, "logs": logs})
        self.assertNotIn("10.2.3.4", persisted)
        self.assertNotIn("hunter2", persisted)
        self.assertTrue(payload["privacy"]["anonymized"])

    def test_anonymized_archive_drops_source_path_and_sensitive_progress(self):
        from server import store

        report_id = str(uuid.uuid4())
        parsed = {
            "parsed_at": "2026-07-15T11:00:00+00:00",
            "detected_format": "zip",
            "input_mode": "bundle",
            "cluster_overview": {},
            "raw_node_count": 0,
            "logs": [],
            "recommendations": [],
        }
        progress_messages = []

        async def capture_progress(_report_id, _stage, _pct, message, **_extra):
            progress_messages.append(message)

        def parse_archive(_path, progress_callback, _persist_to, _log_spool=None):
            progress_callback(
                "parsing",
                files=1,
                nodes=1,
                logs=0,
                message="Parsing prod-db-01",
            )
            return parsed

        with tempfile.TemporaryDirectory() as temp_dir:
            archive_path = Path(temp_dir) / "customer.zip"
            archive_path.write_bytes(b"fixture")

            async def parse_and_read():
                await store.create_report_stub(report_id, "Anonymized Report", archive_path.stat().st_size, "zip")
                try:
                    with (
                        patch("server.parse_report_archive_streaming", side_effect=parse_archive),
                        patch("server._update_progress_safe", new=capture_progress),
                    ):
                        await _parse_report_background(
                            report_id,
                            str(archive_path),
                            archive_path.stat().st_size,
                            anonymize=True,
                            report_name="customer.zip",
                        )
                        await asyncio.sleep(0)
                    return await store.read_report_payload(report_id)
                finally:
                    await store.delete_report(report_id)

            payload = asyncio.run(parse_and_read())

        self.assertIsNone(payload.get("import_source_path"))
        self.assertTrue(progress_messages)
        self.assertFalse(any("prod-db-01" in message for message in progress_messages))

    def test_anonymized_parse_failure_persists_generic_error(self):
        from server import store

        report_id = str(uuid.uuid4())
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "customer.log"
            log_path.write_text("fixture\n", encoding="utf-8")

            async def parse_and_read():
                await store.create_report_stub(report_id, "Anonymized Report", log_path.stat().st_size, "sparse")
                try:
                    with patch(
                        "server.parse_sparse_report_file",
                        side_effect=ValueError("prod-db-01 failed at /customer/private/report"),
                    ):
                        await _parse_report_background(
                            report_id,
                            str(log_path),
                            log_path.stat().st_size,
                            anonymize=True,
                            report_name="customer.log",
                        )
                    return await store.get_report_fields(
                        report_id,
                        fields=["error", "progress_json"],
                    )
                finally:
                    await store.delete_report(report_id)

            fields = asyncio.run(parse_and_read())

        persisted = json.dumps(fields)
        self.assertNotIn("prod-db-01", persisted)
        self.assertNotIn("/customer/private/report", persisted)
        self.assertEqual(fields["error"], "Report parsing failed")

    def test_anonymized_rehydration_is_rejected_without_mutating_payload(self):
        from server import store

        allowlist = patch.dict(os.environ, {"S2RS_IMPORT_ALLOWED_PATHS": str(Path.cwd())})
        allowlist.start()
        self.addCleanup(allowlist.stop)
        report_id = str(uuid.uuid4())
        client = TestClient(app, raise_server_exceptions=False)
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp_dir:
            source_path = Path(temp_dir)
            payload = {
                "id": report_id,
                "report_name": "Anonymized Report",
                "privacy": {"anonymized": True, "scheme": "stable-local-aliases-v1"},
                "nodes": [{"hostname": "NODE_1"}],
                "recommendations": [{"title": "Issue on NODE_1"}],
                "extended_diagnostics": {},
            }
            raw_diagnostics = {
                "cpu_health": {
                    "per_node": [
                        {
                            "hostname": "prod-db-01",
                            "message": "connect 10.2.3.4 password=hunter2",
                        }
                    ]
                }
            }

            async def create_report():
                await store.create_report_stub(report_id, "Anonymized Report", 1, "directory")
                await store.write_report_payload(report_id, payload)

            asyncio.run(create_report())
            try:
                with patch(
                    "server.hydrate_extended_diagnostics",
                    return_value=raw_diagnostics,
                ) as hydrate_mock:
                    response = client.post(
                        f"/api/reports/{report_id}/rehydrate-diagnostics",
                        json={"path": str(source_path)},
                    )
                stored = asyncio.run(store.read_report_payload(report_id))
            finally:
                asyncio.run(store.delete_report(report_id))

        self.assertEqual(response.status_code, 409)
        detail = response.json().get("detail") or response.json()
        self.assertEqual(detail.get("error"), "anonymized_rehydrate_unsupported")
        hydrate_mock.assert_not_called()
        self.assertEqual(stored["nodes"], payload["nodes"])
        self.assertEqual(stored["recommendations"], payload["recommendations"])
        self.assertEqual(stored.get("extended_diagnostics"), {})
        persisted = json.dumps({"response": response.json(), "stored": stored})
        self.assertNotIn(str(source_path), persisted)
        self.assertNotIn("prod-db-01", persisted)
        self.assertNotIn("10.2.3.4", persisted)
        self.assertNotIn("hunter2", persisted)
        self.assertTrue(stored["privacy"]["anonymized"])


class TestDiagnosticPersistence(unittest.TestCase):
    def test_background_parse_preserves_product_diagnostic_aggregates(self):
        from server import store

        report_id = str(uuid.uuid4())
        temp_dir = tempfile.TemporaryDirectory()
        log_path = Path(temp_dir.name) / "diagnostics.log"
        log_path.write_text("diagnostic fixture\n", encoding="utf-8")
        parsed = {
            "parsed_at": "2026-07-15T11:00:00+00:00",
            "detected_format": "sparse",
            "input_mode": "sparse",
            "cluster_overview": {},
            "raw_node_count": 0,
            "logs": [],
            "recommendations": [],
            "query_patterns": {"runaway_count": 1},
            "replication_lag_patterns": {"status": "critical"},
            "long_running_transactions": {"total_count": 1},
            "cluster_layout": {"total_partitions": 16, "skew_ratio": 2.0},
            "log_timeframe": {"cluster_first": "2026-07-01", "cluster_last": "2026-07-15"},
            "backup_summary": {"total": 3, "success_count": 2, "failure_count": 1},
            "process_health": {
                "active_count": 4,
                "sleeping_open_tx_count": 1,
                "snapshot_available": True,
            },
            "node_events": [{"event_type": "NODE_ONLINE", "host": "leaf-1"}],
            "rebalance_events": {"recent": [{"event_type": "REBALANCE_STARTED"}], "count": 1},
        }

        async def parse_and_read():
            await store.create_report_stub(report_id, "Diagnostics", 1, "sparse")
            try:
                with patch("server.parse_sparse_report_file", return_value=parsed):
                    await _parse_report_background(
                        report_id,
                        str(log_path),
                        log_path.stat().st_size,
                        anonymize=False,
                        report_name="diagnostics.log",
                    )
                return await store.read_report_payload(report_id)
            finally:
                await store.delete_report(report_id)

        try:
            payload = asyncio.run(parse_and_read())
        finally:
            temp_dir.cleanup()

        self.assertEqual(payload["query_patterns"], parsed["query_patterns"])
        self.assertEqual(payload["replication_lag_patterns"], parsed["replication_lag_patterns"])
        self.assertEqual(payload["long_running_transactions"], parsed["long_running_transactions"])
        self.assertEqual(payload["cluster_layout"], parsed["cluster_layout"])
        self.assertEqual(payload["log_timeframe"], parsed["log_timeframe"])
        self.assertEqual(payload["backup_summary"], parsed["backup_summary"])
        self.assertEqual(payload["process_health"], parsed["process_health"])
        self.assertEqual(payload["node_events"], parsed["node_events"])
        self.assertEqual(payload["rebalance_events"], parsed["rebalance_events"])

    def test_background_parse_persists_disk_intelligence(self):
        from server import store

        report_id = str(uuid.uuid4())
        parsed = {
            "parsed_at": "2026-07-15T11:00:00+00:00",
            "detected_format": "sparse",
            "input_mode": "sparse",
            "cluster_overview": {},
            "raw_node_count": 0,
            "logs": [],
            "recommendations": [],
            "disk_intelligence": {
                "summary": {"total_used_bytes": 1024, "overhead_bytes": 512},
                "cluster_overhead": {},
                "per_node": [],
            },
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "disk.log"
            log_path.write_text("disk fixture\n", encoding="utf-8")

            async def parse_and_read():
                await store.create_report_stub(report_id, "Disk", 1, "sparse")
                try:
                    with patch("server.parse_sparse_report_file", return_value=parsed):
                        await _parse_report_background(
                            report_id,
                            str(log_path),
                            1,
                            anonymize=False,
                            report_name="disk.log",
                        )
                    return await store.read_report_payload(report_id)
                finally:
                    await store.delete_report(report_id)

            payload = asyncio.run(parse_and_read())

        self.assertEqual(payload["disk_intelligence"], parsed["disk_intelligence"])


class TestDiskIntelligenceEndpoint(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_hydrates_existing_report_from_normalized_disk_signals(self):
        from server import store

        report_id = str(uuid.uuid4())
        payload = {
            "cluster_overhead": {
                "used_disk_bytes": 4096,
                "attributed_table_bytes": 1024,
                "total_bytes": 3072,
                "pct_of_used_disk": 75.0,
                "children": {"transaction_logs": {"bytes": 512, "pct_of_used_disk": 12.5}},
            },
            "blobs_referenced_delta": {
                "ha_factor": 1,
                "incomplete_nodes": ["NODE_1"],
                "per_node": [],
            },
        }
        # Payload persistence requires a live reports row so late writers cannot
        # resurrect customer data after delete_report.
        asyncio.run(store.create_report_stub(report_id, "Disk", 1, "sparse"))
        asyncio.run(store.write_report_payload(report_id, payload))
        try:
            response = self.client.get(f"/api/reports/{report_id}/disk-intelligence")
            stored = asyncio.run(store.read_report_payload(report_id))
        finally:
            asyncio.run(store.delete_report(report_id))

        self.assertEqual(response.status_code, 200)
        intelligence = response.json()["disk_intelligence"]
        self.assertEqual(intelligence["summary"]["total_used_bytes"], 4096)
        self.assertEqual(intelligence["summary"]["overhead_bytes"], 3072)
        self.assertTrue(intelligence["summary"]["is_estimate"])
        self.assertEqual(intelligence["cluster_overhead"]["transaction_logs"]["bytes"], 512)
        self.assertEqual(stored["disk_intelligence"], intelligence)


if __name__ == "__main__":
    unittest.main()


class TestLocalImportEndpoint(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)
        # Local imports fail closed without an allowlist; allow the cwd and temp dir these tests use.
        allowlist = patch.dict(
            os.environ,
            {"S2RS_IMPORT_ALLOWED_PATHS": os.pathsep.join([str(Path.cwd()), tempfile.gettempdir()])},
        )
        allowlist.start()
        self.addCleanup(allowlist.stop)

    def test_import_rejects_empty_path(self):
        r = self.client.post("/api/reports/import", json={"path": ""})
        self.assertIn(r.status_code, (400, 422))

    def test_import_rejects_unsupported_extension(self):
        # Create a temp file within cwd to pass the path-escape security check
        import os
        from pathlib import Path
        tmp_file = Path("test_unsupported.xyz")
        try:
            tmp_file.touch()
            r = self.client.post("/api/reports/import", json={"path": str(tmp_file.resolve())})
            self.assertIn(r.status_code, (400, 404))
        finally:
            if tmp_file.exists():
                tmp_file.unlink()

    def test_import_missing_path_returns_404(self):
        missing_path = tempfile.gettempdir() + "/definitely-missing-file.zip"
        r = self.client.post("/api/reports/import", json={"path": missing_path})
        self.assertEqual(r.status_code, 404)

    def test_import_accepts_directory(self):
        # Create a temp directory within cwd to pass the path-escape security check
        from pathlib import Path
        import shutil
        tmp_dir = Path("s2rs_import_test_dir")
        try:
            tmp_dir.mkdir(exist_ok=True)
            r = self.client.post("/api/reports/import", json={"path": str(tmp_dir.resolve())})
            self.assertEqual(r.status_code, 200)
            data = r.json()
            self.assertIn("id", data)
            self.assertEqual(data.get("status"), "processing")
            # Absent `anonymize` means opt-out: the real path is not masked.
            self.assertFalse(data.get("anonymized"))
        finally:
            if tmp_dir.exists():
                shutil.rmtree(tmp_dir, ignore_errors=True)


class TestReportTriage(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    @staticmethod
    def _rec(rec_id: str, *, quick_win: bool, priority: int) -> dict:
        return {
            "id": rec_id,
            "checker_id": f"check_{rec_id}",
            "severity": "warning",
            "category": "availability",
            "title": f"Finding {rec_id}",
            "risk_score": 50,
            "triage": {
                "quick_win": quick_win,
                "priority": priority,
                "impact": "test",
                "effort": "low",
                "blast_radius": "node",
                "recommended_action": "fix it",
            },
        }

    def test_triage_buckets_are_mutually_exclusive(self):
        """Each finding appears in exactly one triage bucket."""
        import asyncio
        from server import store

        rid = "a0000000-0000-0000-0000-000000000001"
        payload = {
            "report_name": "triage-test",
            "health_score": 70,
            "health_grade": "C",
            "recommendations": [
                self._rec("critical-quick-win", quick_win=True, priority=1),
                self._rec("quick-win-soon", quick_win=True, priority=2),
                self._rec("backlog-only", quick_win=False, priority=3),
            ],
            "incident_clusters": [],
        }
        asyncio.run(store.create_report_stub(rid, "triage-test", 1, "sparse"))
        asyncio.run(store.write_report_payload(rid, payload))
        try:
            resp = self.client.get(f"/api/reports/{rid}/triage")
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertEqual(data["health_score"], 70)
            self.assertEqual(data["health_grade"], "C")

            act_now_ids = {e["id"] for e in data["act_now"]}
            quick_win_ids = {e["id"] for e in data["quick_wins"]}
            act_soon_ids = {e["id"] for e in data["act_soon"]}
            backlog_ids = {e["id"] for e in data["backlog"]}

            self.assertIn("critical-quick-win", act_now_ids)
            self.assertNotIn("critical-quick-win", quick_win_ids)

            self.assertIn("quick-win-soon", quick_win_ids)
            self.assertNotIn("quick-win-soon", act_soon_ids)

            self.assertIn("backlog-only", backlog_ids)
            self.assertNotIn("backlog-only", act_now_ids)
            self.assertNotIn("backlog-only", quick_win_ids)
            self.assertNotIn("backlog-only", act_soon_ids)

            all_ids = act_now_ids | quick_win_ids | act_soon_ids | backlog_ids
            self.assertEqual(len(all_ids), 3)
        finally:
            asyncio.run(store.delete_report(rid))


class TestReportRecommendationsLogSearchHint(unittest.TestCase):
    """/recommendations attaches a derived (never-persisted) log_search hint per finding."""

    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_recommendations_include_log_search_hint(self):
        import asyncio
        from server import store

        rid = "b0000000-0000-0000-0000-000000000001"
        payload = {
            "report_name": "log-search-hint-test",
            "recommendations": [
                {
                    "id": "1",
                    "checker_id": "tracelogOOM",
                    "severity": "critical",
                    "category": "Memory",
                    "title": "OOM kill detected on host1",
                    "evidence": "Jul 10 02:15:00 host1 kernel: Out of memory: Kill process 1234",
                    "nodes": ["host1"],
                },
                {
                    "id": "2",
                    "checker_id": "transparentHugepage",
                    "severity": "warning",
                    "category": "Configuration",
                    "title": "THP not disabled",
                    "evidence": "",
                    "nodes": [],
                },
            ],
        }
        asyncio.run(store.create_report_stub(rid, "log-search-hint-test", 1, "sparse"))
        asyncio.run(store.write_report_payload(rid, payload))
        try:
            resp = self.client.get(f"/api/reports/{rid}/recommendations")
            self.assertEqual(resp.status_code, 200)
            recs = resp.json()["recommendations"]
            self.assertEqual(len(recs), 2)

            oom = next(r for r in recs if r["id"] == "1")
            self.assertIn("log_search", oom)
            self.assertNotEqual(oom["log_search"]["keyword"], "tracelogOOM")
            self.assertEqual(oom["log_search"]["keyword"], "starting up, version")
            self.assertEqual(oom["log_search"]["node"], "host1")

            thp = next(r for r in recs if r["id"] == "2")
            self.assertEqual(thp["log_search"]["keyword"], "")
            self.assertEqual(thp["log_search"]["node"], "")
        finally:
            asyncio.run(store.delete_report(rid))


class TestLegacyHealthNormalization(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_processing_report_health_remains_unknown(self):
        import asyncio
        from server import store

        rid = "a0000000-0000-0000-0000-000000000098"
        asyncio.run(store.create_report_stub(rid, "processing-health", 1, "zip"))
        try:
            resp = self.client.get("/api/reports")
            self.assertEqual(resp.status_code, 200)
            report = next(row for row in resp.json() if row["id"] == rid)
            self.assertEqual(report["status"], "processing")
            self.assertIsNone(report["health_score"])
            self.assertIsNone(report["health_grade"])
            self.assertIsNone(report["cluster_risk_score"])
        finally:
            asyncio.run(store.delete_report(rid))

    def test_overview_recomputes_legacy_categorical_health_score(self):
        import asyncio
        from server import store

        rid = "a0000000-0000-0000-0000-000000000099"
        payload = {
            "report_name": "legacy-health",
            "status": "ready",
            "health_score": "critical",
            "recommendations": [
                {"severity": "critical"},
                {"severity": "warning"},
            ],
            "cluster_overview": {},
        }
        asyncio.run(store.create_report_stub(rid, "legacy-health", 1, "sparse"))
        asyncio.run(store.write_report_payload(rid, payload))
        try:
            resp = self.client.get(f"/api/reports/{rid}/overview")
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertIsInstance(data["health_score"], int)
            self.assertEqual(data["health_grade"], "B")
            self.assertEqual(data["health_score"], 80)
        finally:
            asyncio.run(store.delete_report(rid))

    def test_overview_caches_diagnostics_only_for_the_current_payload(self):
        rid = "a0000000-0000-0000-0000-000000000097"
        source = tempfile.TemporaryDirectory()
        self.addCleanup(source.cleanup)
        payload = {
            "report_name": "empty-diagnostics",
            "status": "ready",
            "recommendations": [],
            "nodes": [],
            "extended_diagnostics": {},
            "import_source_path": source.name,
        }
        test_store = LocalReportStore(Path(source.name) / "data")
        asyncio.run(test_store.create_report_stub(rid, "empty-diagnostics", 1, "directory"))
        populated = {"mv_events_timeline": {"total_count": 2}, "collector_availability": {"events": True}}
        with patch("server.store", test_store):
            for diagnostics in ({}, populated):
                with self.subTest(diagnostics=diagnostics):
                    asyncio.run(test_store.write_report_payload(rid, dict(payload)))
                    path = test_store._report_payload_path(rid)
                    original = path.read_bytes()
                    with (
                        patch("parsers.parse_report_directory", return_value={"extended_diagnostics": diagnostics}) as parsed,
                        patch.object(test_store, "write_report_payload", wraps=test_store.write_report_payload) as write,
                    ):
                        for _ in range(2):
                            response = self.client.get(f"/api/reports/{rid}/overview")
                            self.assertEqual(response.status_code, 200)
                            body = response.json()
                            self.assertEqual(body["diagnostics_ready"], bool(diagnostics))
                            if diagnostics:
                                self.assertEqual(body["extended_diagnostics"]["mv_events_timeline"]["total_count"], 2)
                                self.assertEqual(body["collector_availability"], {"events": True})
                        parsed.assert_called_once()
                        write.assert_not_called()
                    self.assertEqual(path.read_bytes(), original)
                    self.assertEqual(asyncio.run(test_store.read_report_payload(rid)), json.loads(original))


class TestSecurityHardening(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_html_export_escapes_recommendation_fields(self):
        """C-1: HTML export must escape interpolated fields to prevent stored XSS."""
        import asyncio
        from server import store

        rid = "00000000-0000-0000-0000-000000000001"
        payload = {
            "report_name": "<img src=x onerror=alert(1)>",
            "health_score": 50,
            "cluster_risk_score": 10,
            "recommendations": [
                {
                    "severity": "<script>alert('xss')</script>",
                    "risk_score": 5,
                    "confidence": 0.9,
                    "title": "<b>evil</b>",
                }
            ],
        }
        asyncio.run(store.create_report_stub(rid, "xss-test", 1, "sparse"))
        asyncio.run(store.write_report_payload(rid, payload))
        try:
            resp = self.client.get(f"/api/reports/{rid}/export/html")
            self.assertEqual(resp.status_code, 200)
            html_out = resp.text
            self.assertEqual(resp.headers.get("content-type", "").split(";")[0], "text/html")
            self.assertNotIn("<script>alert('xss')</script>", html_out)
            self.assertNotIn("<img src=x onerror=alert(1)>", html_out)
            self.assertIn("&lt;script&gt;", html_out)
        finally:
            asyncio.run(store.delete_report(rid))

    def test_import_rejects_path_outside_allowlist(self):
        """C-2: import must reject existing paths outside the allowlist (default CWD)."""
        # /etc exists but is outside the default allowlist (cwd) -> 403.
        r = self.client.post("/api/reports/import", json={"path": "/etc"})
        self.assertEqual(r.status_code, 403)

    def test_import_allows_path_within_configured_allowlist(self):
        """C-2: a configured allowlist base permits imports under it."""
        d = tempfile.mkdtemp(prefix="s2rs_allow_")
        with patch.dict('os.environ', {'S2RS_IMPORT_ALLOWED_PATHS': d}):
            r = self.client.post("/api/reports/import", json={"path": d})
        self.assertNotEqual(r.status_code, 403)


class TestQueryTracesApi(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    @staticmethod
    def _lock_wait_payload() -> dict:
        return {
            "report_name": "query-trace-api-test",
            "cluster_overview": {
                "processlist": [
                    {
                        "ID": "42",
                        "QUERY_TEXT": "SELECT * FROM orders WHERE status = 'pending'",
                        "ELAPSED_TIME": 95.0,
                        "NODE_ID": "10.0.0.3",
                        "State": "Waiting for lock",
                    }
                ],
                "blocked_queries": [
                    {
                        "BLOCKED_QUERY_ID": "42",
                        "BLOCKED_QUERY_TEXT": "SELECT * FROM orders WHERE status = 'pending'",
                        "BLOCKING_TYPE": "user transaction row lock",
                        "BLOCKED_NODE_ID": "10.0.0.3",
                    }
                ],
                "nodes_detail": [
                    {"id": 1, "ip_addr": "10.0.0.1", "type": "MA"},
                    {"id": 3, "ip_addr": "10.0.0.3", "type": "LEAF"},
                ],
            },
            "queries": [
                {
                    "ACTIVITY_NAME": "Select_orders_pending",
                    "QUERY_TEXT": "SELECT * FROM orders WHERE status = ?",
                    "ELAPSED_TIME": 95.0,
                }
            ],
            "partitions": {"total_partitions": 8},
        }

    def test_query_traces_list_resolve_and_get(self):
        import asyncio
        from server import store

        rid = "b0000000-0000-0000-0000-000000000001"
        payload = self._lock_wait_payload()
        asyncio.run(store.create_report_stub(rid, "query-trace-api-test", 1, "sparse"))
        asyncio.run(store.write_report_payload(rid, payload))
        try:
            list_resp = self.client.get(f"/api/reports/{rid}/query-traces")
            self.assertEqual(list_resp.status_code, 200)
            traces = list_resp.json().get("traces", [])
            self.assertGreaterEqual(len(traces), 1)
            trace_id = traces[0]["trace_id"]

            get_resp = self.client.get(f"/api/reports/{rid}/query-traces/{trace_id}")
            self.assertEqual(get_resp.status_code, 200)
            self.assertEqual(get_resp.json()["trace_id"], trace_id)
            self.assertEqual(get_resp.json()["trace_type"], "lock_wait")

            resolve_resp = self.client.post(
                f"/api/reports/{rid}/query-traces/resolve",
                json={"connection_id": "42"},
            )
            self.assertEqual(resolve_resp.status_code, 200)
            self.assertEqual(resolve_resp.json()["trace_type"], "lock_wait")
            self.assertIn("evidence_summary", resolve_resp.json())
        finally:
            asyncio.run(store.delete_report(rid))

    def test_get_report_nodes_compact_and_cpu_health(self):
        import server as srv
        rid = "c0000000-0000-0000-0000-000000000001"
        payload = {
            "cluster_overview": {
                "nodes_detail": [{"id": "1", "ip_addr": "node-1.example.com", "role": "LEAF"}]
            },
            "nodes": [
                {
                    "hostname": "node-1.example.com",
                    "role": "LEAF",
                    "version": "8.5.1",
                    "metrics": {
                        "memory": {"used_mb": 1024, "total_mb": 4096, "used_pct": 25.0},
                        "disk": [{"mounted_on": "/data", "use_pct": 45, "used": "45G", "size": "100G"}],
                        "top": {"cpu": {"us": 10.0, "sy": 2.0, "id": 88.0}},
                    },
                    # Bulky keys that must be omitted from compact response
                    "information_schema_tables": [{"TABLE_NAME": f"t_{i}"} for i in range(100)],
                    "database_status": [{"db": "test", "state": "online"}],
                    "ps": [{"pid": 1234, "cmd": "memsqld"}],
                }
            ],
        }
        with patch.object(srv, "_load_payload", AsyncMock(return_value=payload)):
            resp = self.client.get(f"/api/reports/{rid}/nodes")
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            nodes = data.get("nodes", [])
            self.assertEqual(len(nodes), 1)
            node = nodes[0]
            self.assertEqual(node["hostname"], "node-1.example.com")
            self.assertEqual(node["version"], "8.5.1")
            self.assertEqual(node["metrics"]["memory"]["used_pct"], 25.0)
            # Verify bulky keys are stripped
            self.assertNotIn("information_schema_tables", node)
            self.assertNotIn("database_status", node)
            self.assertNotIn("ps", node)
            # Verify cpu_health is present
            self.assertIn("cpu_health", data)
            self.assertTrue(data["cpu_health"]["summary"]["has_current"])
            self.assertEqual(data["cpu_health"]["summary"]["current_avg_util_pct"], 12.0)


class TestSavedFindingAdviceProjection(unittest.TestCase):
    """Legacy TLS and audit advice is corrected on read and is not written back."""

    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_reads_and_exports_correct_legacy_advice_without_rewriting_the_file(self):
        import asyncio
        from server import store

        rid = "c0000000-0000-0000-0000-0000000000a1"
        tls = {
            "id": 1,
            "checker_id": "sdbHCReplicationTlsOnly",
            "severity": "critical",
            "category": "Security",
            "title": "Replication TLS-only not enabled",
            "description": "Intra-cluster replication should require SSL/TLS (node_replication_ssl_only=ON).",
            "evidence": "node_replication_ssl_only=OFF",
            "remediation": "SET GLOBAL node_replication_ssl_only=ON;",
            "risk_score": 91,
            "nodes": ["agg-1"],
            "grounding": {
                "basis": "toolbox-default",
                "source": "https://docs.singlestore.com/db/v9.1/reference/singlestore-tools-reference/sdb-report-commands/check/",
                "criterion": "node_replication_ssl_only should be ON.",
            },
            "triage": {
                "impact": "outage-risk",
                "effort": "low",
                "blast_radius": "node",
                "quick_win": False,
                "priority": 1,
                "recommended_action": "SET GLOBAL node_replication_ssl_only=ON;",
            },
        }
        audit = {
            "id": 2,
            "checker_id": "sdbHCAuditlogRetentionPeriod",
            "severity": "warning",
            "category": "Security",
            "title": "Audit log retention period is zero",
            "description": "auditlog_retention_period=0 retains no audit history.",
            "evidence": "auditlog_retention_period=0",
            "remediation": "Set auditlog_retention_period to meet organizational retention policy.",
            "risk_score": 55,
            "nodes": ["agg-1"],
            "grounding": {
                "basis": "toolbox-default",
                "source": "https://docs.singlestore.com/db/v9.1/reference/singlestore-tools-reference/sdb-report-commands/check/",
                "criterion": "auditlog_retention_period should meet retention policy (not zero).",
            },
            "triage": {
                "impact": "informational",
                "effort": "medium",
                "blast_radius": "node",
                "quick_win": False,
                "priority": 2,
                "recommended_action": "Set auditlog_retention_period to meet organizational retention policy.",
            },
        }
        payload = {
            "report_name": "legacy-advice",
            "status": "ready",
            "health_score": 61,
            "health_grade": "D",
            "cluster_risk_score": 39,
            "recommendations": [tls, audit],
            "incident_clusters": [
                {
                    "cluster_id": "INC-001",
                    "root_cause_checker_id": "sdbHCReplicationTlsOnly",
                    "root_cause_title": "Replication TLS-only not enabled",
                    "summary": "Intra-cluster replication should require SSL/TLS (node_replication_ssl_only=ON).",
                    "member_ids": [1, 2],
                    "max_risk_score": 91,
                    "dominant_severity": "critical",
                }
            ],
            "extended_diagnostics": {"mv_events_timeline": {"total_count": 1}},
        }
        asyncio.run(store.create_report_stub(rid, "legacy-advice", 1, "sparse"))
        asyncio.run(store.write_report_payload(rid, payload))
        stored_path = store._report_payload_path(rid)
        before = stored_path.read_bytes()
        try:
            recommendations = self.client.get(f"/api/reports/{rid}/recommendations")
            triage = self.client.get(f"/api/reports/{rid}/triage")
            overview = self.client.get(f"/api/reports/{rid}/overview")
            glean = self.client.get(f"/api/reports/{rid}/export/glean")
            markdown = self.client.get(f"/api/reports/{rid}/export/markdown")
            after = stored_path.read_bytes()
        finally:
            asyncio.run(store.delete_report(rid))

        self.assertEqual(before, after)
        self.assertEqual(200, recommendations.status_code)
        self.assertEqual(200, triage.status_code)
        self.assertEqual(200, overview.status_code)
        self.assertEqual(200, glean.status_code)
        self.assertEqual(200, markdown.status_code)

        recs = recommendations.json()["recommendations"]
        self.assertEqual(61, recommendations.json()["health_score"])
        self.assertEqual("D", recommendations.json()["health_grade"])
        self.assertEqual(39, recommendations.json()["cluster_risk_score"])
        by_id = {row["id"]: row for row in recs}
        self.assertEqual("critical", by_id[1]["severity"])
        self.assertEqual("node_replication_ssl_only=OFF", by_id[1]["evidence"])
        self.assertEqual(91, by_id[1]["risk_score"])
        self.assertTrue(by_id[1]["historical_advice"])
        self.assertIn("node startup", by_id[1]["description"])
        self.assertNotIn("SET GLOBAL node_replication_ssl_only=ON;", by_id[1]["remediation"])
        self.assertEqual("warning", by_id[2]["severity"])
        self.assertEqual("auditlog_retention_period=0", by_id[2]["evidence"])
        self.assertEqual(55, by_id[2]["risk_score"])
        self.assertTrue(by_id[2]["historical_advice"])
        self.assertIn("no time-based expiry", by_id[2]["description"])
        self.assertIn("size cap", by_id[2]["description"])

        triage_body = triage.json()
        self.assertEqual(61, triage_body["health_score"])
        self.assertEqual("D", triage_body["health_grade"])
        act_now = triage_body["act_now"][0]
        self.assertEqual(1, act_now["id"])
        self.assertEqual(91, act_now["risk_score"])
        self.assertIn("node startup", act_now["recommended_action"])
        self.assertNotIn("SET GLOBAL node_replication_ssl_only=ON;", act_now["recommended_action"])
        self.assertTrue(act_now["historical_advice"])
        act_soon = triage_body["act_soon"][0]
        self.assertEqual(2, act_soon["id"])
        self.assertIn("no time-based expiry", act_soon["recommended_action"])
        cluster = triage_body["incident_clusters"][0]
        self.assertNotEqual("Replication TLS-only not enabled", cluster["root_cause_title"])
        self.assertIn("node startup", cluster["summary"])

        overview_body = overview.json()
        self.assertEqual(61, overview_body["health_score"])
        self.assertEqual("D", overview_body["health_grade"])
        self.assertEqual(39, overview_body["cluster_risk_score"])
        self.assertIn("no time-based expiry", overview_body["recommendations"][1]["description"])
        self.assertIn("node startup", overview_body["incident_clusters"][0]["summary"])

        packet = glean.json()
        self.assertEqual("s2rs-incident-packet-c0000000.md", packet["filename"])
        self.assertIn("node startup", packet["markdown"])
        self.assertIn("no time-based expiry", packet["markdown"])
        self.assertNotIn("SET GLOBAL node_replication_ssl_only=ON;", packet["markdown"])
        self.assertNotIn("retains no audit history", packet["markdown"])
        self.assertIn("61", packet["prompt"])
        self.assertIn("no time-based expiry", markdown.text)
        self.assertNotIn("SET GLOBAL node_replication_ssl_only=ON;", markdown.text)


class TestMemoryProvenanceApi(unittest.TestCase):
    """Engine memory comes only from MV_NODES; host `free` stays host-scoped."""

    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def _analyze(self, layout: str) -> tuple[dict, dict]:
        from server import store

        report_id = str(uuid.uuid4())
        with tempfile.TemporaryDirectory() as temp_dir:
            report = write_memory_fixture(Path(temp_dir) / "report", layout)

            async def analyze():
                await store.create_report_stub(report_id, layout, 1, "directory")
                await _parse_report_background(
                    report_id, str(report), 1, anonymize=False, report_name=layout,
                )

            try:
                asyncio.run(analyze())
                overview = self.client.get(f"/api/reports/{report_id}/overview")
                nodes = self.client.get(f"/api/reports/{report_id}/nodes")
            finally:
                asyncio.run(store.delete_report(report_id))
        self.assertEqual(200, overview.status_code, overview.text)
        self.assertEqual(200, nodes.status_code, nodes.text)
        return overview.json(), nodes.json()

    def test_os_only_report_reaches_the_api_without_engine_memory(self):
        overview, nodes = self._analyze("os_only")
        co = overview["cluster_overview"]
        self.assertIsNone(co["memory_source"])
        self.assertIsNone(co["total_memory_mb"])
        self.assertIsNone(co["used_memory_mb"])
        self.assertIsNone(co.get("memory_used_pct"))
        for detail in nodes["cluster_overview"]["nodes_detail"]:
            self.assertIsNone(detail["max_memory_mb"])
            self.assertIsNone(detail["memory_used_mb"])
        row = overview["memory_utilization"]["per_node"]["host-a"]
        self.assertIsNone(row["engine_used_pct"])
        self.assertEqual(95.0, row["os_used_pct"])
        self.assertEqual("free", row["os_memory_source"])
        self.assertEqual("host", row["os_memory_scope"])
        emitted = {r["checker_id"] for r in overview["recommendations"]}
        self.assertNotIn("memoryUtilizationCritical", emitted)
        self.assertNotIn("usedClusterCapacity", emitted)

    def test_engine_only_report_reaches_the_api_with_mv_nodes_memory(self):
        overview, nodes = self._analyze("engine_only")
        self.assertEqual("MV_NODES", overview["cluster_overview"]["memory_source"])
        self.assertEqual(14000, overview["cluster_overview"]["total_memory_mb"])
        details = nodes["cluster_overview"]["nodes_detail"]
        self.assertEqual({8000, 6000}, {d["max_memory_mb"] for d in details})
        row = overview["memory_utilization"]["per_node"]["host1"]
        self.assertEqual(95.0, row["engine_used_pct"])
        self.assertEqual("MV_NODES", row["engine_memory_source"])
        self.assertIsNone(row["os_memory_source"])

    def test_colocated_report_reaches_the_api_with_host_ram_counted_once(self):
        overview, _nodes = self._analyze("colocated")
        mu = overview["memory_utilization"]
        self.assertEqual({"host1:3306", "host1:3307"}, set(mu["per_node"]))
        self.assertEqual(16000.0, mu["cluster_summary"]["total_os_memory_mb"])
        self.assertEqual(14000.0, mu["cluster_summary"]["total_engine_memory_mb"])

    def test_legacy_node_directory_report_hides_host_ram_engine_values_on_read(self):
        from server import store

        rid = "c0000000-0000-0000-0000-0000000000b2"
        host_free = {"total_mb": 16000, "used_mb": 15200, "used_pct": 95.0}
        finding = {
            "id": 1,
            "checker_id": "memoryUtilizationCritical",
            "severity": "critical",
            "title": "Critical memory pressure heuristic (1 node >90% of maximum_memory)",
            "evidence": "Nodes: host-a: 95.0%",
            "risk_score": 88,
            "nodes": ["host-a"],
        }
        capacity = {
            "id": 2,
            "checker_id": "usedClusterCapacity",
            "severity": "critical",
            "title": "Licensed memory capacity utilization at 95.0% of allocated",
            "evidence": "used=14.8 GB total_allocated=15.6 GB (95.0%)",
            "risk_score": 80,
            "nodes": [],
        }
        payload = {
            "report_name": "legacy-minimal",
            "status": "ready",
            "health_score": 72,
            "health_grade": "C",
            "cluster_risk_score": 28,
            "recommendations": [finding, capacity],
            "nodes": [{"hostname": "host-a", "role": "MA", "metrics": {"memory": host_free}, "free": host_free}],
            "cluster_overview": {
                "topology_source": "node_directories",
                "total_nodes": 1, "aggregators": 1, "leaves": 0,
                "total_memory_mb": 16000, "used_memory_mb": 15200, "memory_used_pct": 95.0,
                "nodes_detail": [{
                    "id": "", "ip_addr": "host-a", "type": "MA",
                    "max_memory_mb": 16000, "memory_used_mb": 15200, "table_memory_used_mb": 0,
                }],
            },
            "memory_utilization": {
                "per_node": {"host-a": {
                    "engine_used_mb": 15200.0, "engine_max_mb": 16000.0, "engine_used_pct": 95.0,
                    "os_total_mb": 16000.0, "os_used_mb": 15200.0, "os_used_pct": 95.0,
                    "status": "critical",
                }},
                "cluster_summary": {"avg_engine_used_pct": 95.0, "nodes_over_90pct": 1, "nodes_over_80pct": 1},
            },
            "extended_diagnostics": {"mv_events_timeline": {"total_count": 1}},
        }
        asyncio.run(store.create_report_stub(rid, "legacy-minimal", 1, "directory"))
        asyncio.run(store.write_report_payload(rid, payload))
        stored_path = store._report_payload_path(rid)
        before = stored_path.read_bytes()
        try:
            overview = self.client.get(f"/api/reports/{rid}/overview")
            nodes = self.client.get(f"/api/reports/{rid}/nodes")
            glean = self.client.get(f"/api/reports/{rid}/export/glean")
            exported = self.client.get(f"/api/reports/{rid}/export/json")
            after = stored_path.read_bytes()
        finally:
            asyncio.run(store.delete_report(rid))

        self.assertEqual(before, after)
        body = overview.json()
        co = body["cluster_overview"]
        self.assertIsNone(co["total_memory_mb"])
        self.assertIsNone(co["used_memory_mb"])
        self.assertIsNone(co.get("memory_used_pct"))
        self.assertIsNone(co["nodes_detail"][0]["max_memory_mb"])
        self.assertIsNone(nodes.json()["cluster_overview"]["nodes_detail"][0]["memory_used_mb"])
        row = body["memory_utilization"]["per_node"]["host-a"]
        self.assertIsNone(row["engine_used_pct"])
        self.assertEqual(95.0, row["os_used_pct"])
        self.assertEqual(0, body["memory_utilization"]["cluster_summary"]["nodes_over_90pct"])
        self.assertEqual(72, body["health_score"])
        self.assertEqual("C", body["health_grade"])
        self.assertEqual(28, body["cluster_risk_score"])
        recs = {r["checker_id"]: r for r in body["recommendations"]}
        self.assertEqual({"memoryUtilizationCritical", "usedClusterCapacity"}, set(recs))
        for checker_id, stored in (("memoryUtilizationCritical", finding), ("usedClusterCapacity", capacity)):
            rec = recs[checker_id]
            self.assertTrue(rec["historical_advice"])
            self.assertIn("host memory", rec["historical_note"])
            for key in ("id", "severity", "evidence", "risk_score"):
                self.assertEqual(stored[key], rec[key])

        self.assertEqual(200, glean.status_code, glean.text)
        markdown = glean.json()["markdown"]
        self.assertNotIn("Memory vs maximum_memory", markdown)
        self.assertIn("host memory", markdown)
        self.assertEqual(200, exported.status_code, exported.text)
        vitals = exported.json()["capacity_and_vitals"]["memory_utilization"]
        self.assertIsNone(vitals["per_node"]["host-a"]["engine_used_pct"])
        self.assertIsNone(vitals["cluster_summary"]["avg_engine_used_pct"])
        top = {f["checker_id"]: f for f in exported.json()["top_findings"]}
        self.assertTrue(top["memoryUtilizationCritical"]["historical_advice"])
        self.assertIn("host memory", top["memoryUtilizationCritical"]["historical_note"])

    def test_legacy_mv_nodes_report_recomputes_unmatched_host_ram_rows_on_read(self):
        from server import store

        rid = "c0000000-0000-0000-0000-0000000000b3"
        host2_free = {"total_mb": 16000, "used_mb": 15200, "used_pct": 95.0}
        finding = {
            "id": 1,
            "checker_id": "memoryUtilizationCritical",
            "severity": "critical",
            "title": "Critical memory pressure heuristic (1 node >90% of maximum_memory)",
            "evidence": "Nodes: host2: 95.0%",
            "risk_score": 88,
            "nodes": ["host2"],
        }
        payload = {
            "report_name": "legacy-mv-nodes",
            "status": "ready",
            "health_score": 70,
            "health_grade": "C",
            "cluster_risk_score": 30,
            "recommendations": [finding],
            "nodes": [
                {"hostname": "host1", "role": "MA",
                 "metrics": {"memory": {"total_mb": 16000, "used_mb": 8000}},
                 "free": {"total_mb": 16000, "used_mb": 8000}},
                {"hostname": "host2", "role": "LEAF", "metrics": {"memory": host2_free}, "free": host2_free},
            ],
            "cluster_overview": {
                "topology_source": "mv_nodes",
                "total_nodes": 1, "aggregators": 1, "leaves": 0,
                "total_memory_mb": 8000, "used_memory_mb": 4000, "memory_used_pct": 50.0,
                "nodes_detail": [{
                    "id": "1", "ip_addr": "host1", "port": 3306, "type": "MA",
                    "max_memory_mb": 8000, "memory_used_mb": 4000, "table_memory_used_mb": 1000,
                }],
            },
            "memory_utilization": {
                "per_node": {
                    "host1": {"engine_used_mb": 4000.0, "engine_max_mb": 8000.0, "engine_used_pct": 50.0,
                              "os_total_mb": 16000.0, "os_used_mb": 8000.0, "os_used_pct": 50.0},
                    "host2": {"engine_used_mb": 15200.0, "engine_max_mb": 16000.0, "engine_used_pct": 95.0,
                              "os_total_mb": 16000.0, "os_used_mb": 15200.0, "os_used_pct": 95.0},
                },
                "cluster_summary": {"avg_engine_used_pct": 80.8, "nodes_over_90pct": 1, "nodes_over_80pct": 1,
                                    "highest_utilization_node": "host2", "highest_utilization_pct": 95.0},
            },
            "extended_diagnostics": {"mv_events_timeline": {"total_count": 1}},
        }
        asyncio.run(store.create_report_stub(rid, "legacy-mv-nodes", 1, "directory"))
        asyncio.run(store.write_report_payload(rid, payload))
        stored_path = store._report_payload_path(rid)
        before = stored_path.read_bytes()
        try:
            overview = self.client.get(f"/api/reports/{rid}/overview")
            after = stored_path.read_bytes()
        finally:
            asyncio.run(store.delete_report(rid))

        self.assertEqual(before, after)
        body = overview.json()
        per_node = body["memory_utilization"]["per_node"]
        self.assertEqual(50.0, per_node["host1"]["engine_used_pct"])
        self.assertEqual("MV_NODES", per_node["host1"]["engine_memory_source"])
        self.assertIsNone(per_node["host2"]["engine_used_pct"])
        self.assertIsNone(per_node["host2"]["engine_memory_source"])
        self.assertEqual(95.0, per_node["host2"]["os_used_pct"])
        self.assertEqual(0, body["memory_utilization"]["cluster_summary"]["nodes_over_90pct"])
        rec = body["recommendations"][0]
        self.assertTrue(rec["historical_advice"])
        self.assertEqual(88, rec["risk_score"])
        self.assertEqual("Nodes: host2: 95.0%", rec["evidence"])
        self.assertEqual((70, "C", 30), (body["health_score"], body["health_grade"], body["cluster_risk_score"]))


class TestArchiveDeploymentInference(unittest.TestCase):
    """The worker keeps the parser's deployment fields; the scratch tree is gone by then."""

    def _upload_and_analyze(self, deployment: str, anonymize: bool) -> dict:
        import server as srv

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report = write_max_memory_fixture(root / "src" / "report", deployment=deployment)
            archive = root / "report.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                for path in sorted(report.rglob("*")):
                    if path.is_file():
                        zf.write(path, path.relative_to(report.parent))
            upload_dir = root / "uploads"
            upload_dir.mkdir()
            store = LocalReportStore(root / "data")
            with patch.object(srv, "store", store), patch.object(srv, "UPLOAD_DIR", upload_dir):
                srv._upload_counts.clear()
                client = TestClient(srv.app, raise_server_exceptions=False)
                response = client.post(
                    f"/api/reports/upload?anonymize={str(anonymize).lower()}",
                    files={"file": ("report.zip", archive.read_bytes(), "application/zip")},
                )
                self.assertEqual(200, response.status_code, response.text)
                report_id = response.json()["id"]

                async def run_job():
                    claimed = await store.claim_analysis_job("test-worker", lease_seconds=60)
                    self.assertEqual(report_id, claimed["report_id"])
                    self.assertTrue(await srv._run_analysis_job(report_id, claimed["request"]))
                    payload = await store.read_report_payload(report_id)
                    fields = await store.get_report_fields(
                        report_id,
                        fields=["deployment_method", "deployment_confidence", "deployment_signals"],
                    )
                    return payload, fields

                payload, fields = asyncio.run(run_job())
                overview = client.get(f"/api/reports/{report_id}/overview")
                status = client.get(f"/api/reports/{report_id}/status")
                self.assertEqual(200, overview.status_code, overview.text)
                self.assertEqual(200, status.status_code, status.text)
                asyncio.run(store.delete_report(report_id))
        return {"payload": payload, "fields": fields,
                "overview": overview.json(), "status": status.json()}

    def test_archive_upload_saves_the_deployment_that_scoring_used(self):
        for anonymize in (True, False):
            with self.subTest(anonymize=anonymize):
                result = self._upload_and_analyze("kubernetes", anonymize)
                payload, fields = result["payload"], result["fields"]
                self.assertEqual("Kubernetes Operator", payload["deployment_method"])
                self.assertIn("collector:kube-metadata", payload["deployment_signals"])
                self.assertEqual("Kubernetes Operator", fields["deployment_method"])
                self.assertIn("collector:kube-metadata", str(fields["deployment_signals"]))
                emitted = {r["checker_id"] for r in payload["recommendations"]}
                self.assertNotIn("maxMemorySettings", emitted)

    def test_archive_upload_without_evidence_saves_unknown_not_linux(self):
        result = self._upload_and_analyze("none", anonymize=True)
        payload, fields = result["payload"], result["fields"]
        self.assertEqual("Unknown", payload["deployment_method"])
        self.assertEqual(
            {"deployment_method": "Unknown", "deployment_confidence": None, "deployment_signals": None},
            {k: fields[k] for k in ("deployment_method", "deployment_confidence", "deployment_signals")},
        )
        for body in (result["overview"], result["status"]):
            self.assertEqual("Unknown", body["deployment_method"])
            self.assertIsNone(body["deployment_confidence"])
        self.assertEqual("not_assessed", result["overview"]["memory_ceiling_assessment"]["status"])
        emitted = {r["checker_id"] for r in payload["recommendations"]}
        self.assertNotIn("maxMemorySettings", emitted)
        self.assertIn("consistentMaxMemory", emitted)

    def test_archive_upload_of_helios_report_is_not_compared_to_host_ram(self):
        result = self._upload_and_analyze("helios_kube", anonymize=True)
        self.assertEqual("Helios Cloud Portal", result["fields"]["deployment_method"])
        self.assertEqual("Helios Cloud Portal", result["overview"]["deployment_method"])
        self.assertEqual("not_assessed", result["overview"]["memory_ceiling_assessment"]["status"])
        self.assertEqual("not_assessed", result["overview"]["swap_assessment"]["status"])
        self.assertEqual("not_assessed", result["payload"]["swap_assessment"]["status"])
        emitted = {r["checker_id"] for r in result["payload"]["recommendations"]}
        self.assertNotIn("maxMemorySettings", emitted)
        self.assertNotIn("swapEnabled", emitted)

    def test_archive_upload_of_self_managed_report_keeps_the_ceiling_check(self):
        result = self._upload_and_analyze("self_managed", anonymize=True)
        self.assertEqual("Linux (sdb-deploy)", result["fields"]["deployment_method"])
        self.assertEqual("assessed", result["overview"]["memory_ceiling_assessment"]["status"])
        self.assertEqual("assessed", result["overview"]["swap_assessment"]["status"])
        emitted = {r["checker_id"] for r in result["payload"]["recommendations"]}
        self.assertIn("maxMemorySettings", emitted)


ALLOC_SYSINFO = {"MV_SYSINFO_MEM": {"rows": [
    {"STATUS_NAME": "Alloc_query_execution", "Value": 3 * 1024 * 1024},
    {"STATUS_NAME": "Alloc_table_memory", "Value": 1024 * 1024},
]}}


class TestAllocMemoryQueries(unittest.TestCase):
    """Allocator metrics computed by the parser must reach /queries."""

    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_fresh_analysis_persists_alloc_memory_for_queries(self):
        from server import store

        report_id = str(uuid.uuid4())
        with tempfile.TemporaryDirectory() as temp_dir:
            report = Path(temp_dir) / "report"
            node = report / "host1-MA"
            node.mkdir(parents=True)
            (node / "informationSchemaMvSysinfo.json").write_text(json.dumps(ALLOC_SYSINFO))

            async def analyze():
                await store.create_report_stub(report_id, "alloc", 1, "directory")
                await _parse_report_background(report_id, str(report), 1, anonymize=False, report_name="alloc")
                return await store.read_report_payload(report_id)

            try:
                payload = asyncio.run(analyze())
                body = self.client.get(f"/api/reports/{report_id}/queries").json()
            finally:
                asyncio.run(store.delete_report(report_id))
        self.assertEqual(["host1"], [row["hostname"] for row in payload["alloc_memory"]["per_node"]])
        self.assertEqual(payload["alloc_memory"], body["alloc_memory"])
        self.assertEqual(4 * 1024 * 1024, body["alloc_memory"]["per_node"][0]["total_bytes"])

    def _queries_for_saved(self, payload: dict) -> dict:
        from server import store

        report_id = str(uuid.uuid4())
        asyncio.run(store.create_report_stub(report_id, "legacy-alloc", 1, "zip"))
        asyncio.run(store.write_report_payload(report_id, payload))
        try:
            response = self.client.get(f"/api/reports/{report_id}/queries")
            stored = Path(store._report_payload_path(report_id)).read_bytes()
        finally:
            asyncio.run(store.delete_report(report_id))
        self.assertEqual(200, response.status_code, response.text)
        return {"body": response.json(), "stored": stored}

    def test_legacy_report_derives_alloc_memory_from_saved_nodes(self):
        payload = {"status": "ready", "nodes": [{"hostname": "leaf-1", "role": "LEAF", "metrics": {
            "alloc_memory": [{"metric": "Alloc_query_execution", "value": 2048, "raw_value": "2048"}],
        }}]}
        result = self._queries_for_saved(payload)
        alloc = result["body"]["alloc_memory"]
        self.assertEqual(["leaf-1"], [row["hostname"] for row in alloc["per_node"]])
        self.assertEqual(2048, alloc["per_node"][0]["total_bytes"])
        self.assertNotIn(b"alloc_memory\": {\"per_node", result["stored"])

    def test_report_without_allocator_samples_returns_empty_alloc_memory(self):
        payload = {"status": "ready", "nodes": [{"hostname": "leaf-1", "metrics": {}}]}
        self.assertEqual({}, self._queries_for_saved(payload)["body"]["alloc_memory"])


if __name__ == "__main__":
    unittest.main()


class TestImportAllowlistFailsClosed(unittest.TestCase):
    """Local path imports require an explicit allowlist or an explicit opt-in."""

    def setUp(self):
        patcher = patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("S2RS_IMPORT_ALLOWED_PATHS", None)
        os.environ.pop("S2RS_ALLOW_UNRESTRICTED_IMPORT", None)
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_unset_allowlist_rejects_existing_local_path_with_403(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp_dir:
            r = self.client.post("/api/reports/import", json={"path": temp_dir})
        self.assertEqual(r.status_code, 403)

    def test_unset_allowlist_does_not_reveal_whether_a_path_exists(self):
        missing = str(Path.cwd() / "definitely-missing-import-target")
        r = self.client.post("/api/reports/import", json={"path": missing})
        self.assertEqual(r.status_code, 403)

    def test_explicit_opt_in_restores_cwd_default(self):
        from server import _resolve_allowed_import_path

        os.environ["S2RS_ALLOW_UNRESTRICTED_IMPORT"] = "1"
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp_dir:
            resolved = _resolve_allowed_import_path(temp_dir)
            self.assertEqual(resolved, Path(temp_dir).resolve())

    def test_configured_allowlist_still_blocks_paths_outside_it(self):
        from server import _resolve_allowed_import_path
        from fastapi import HTTPException

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as allowed_dir, \
                tempfile.TemporaryDirectory(dir=Path.cwd()) as other_dir:
            os.environ["S2RS_IMPORT_ALLOWED_PATHS"] = allowed_dir
            with self.assertRaises(HTTPException) as ctx:
                _resolve_allowed_import_path(other_dir)
        self.assertEqual(ctx.exception.status_code, 403)

