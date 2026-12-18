"""Assessment status: missing evidence is unscored, never 100/A."""
import asyncio
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from health_scoring import assessed_health_metrics
from report_coverage import (
    ABSENT,
    ASSESSED,
    ASSESSMENT_STATUSES,
    AVAILABLE,
    CAPTURED_EMPTY,
    LEGACY_UNKNOWN,
    PARTIAL,
    REQUIRED_COLLECTORS,
    UNASSESSED,
    assess_coverage,
    build_collector_coverage,
    report_assessment_status,
)
from test_report_coverage import TRACELOG_LINE, write_coverage_fixture

TEST_DATA_DIR = tempfile.mkdtemp(prefix="s2rs_assess_test_")
with patch.dict("os.environ", {"S2RS_DATA_DIR": TEST_DATA_DIR}):
    import server
    from server import _parse_report_background, _resolve_health_metrics, app

WARNING = {"checker_id": "x", "severity": "warning"}
INFO = {"checker_id": "y", "severity": "info"}
SPARSE_FILES = {
    "memsql.cnf": "maximum_memory = 1000\n",
    "config.json": json.dumps({"maximum_memory": 1000}),
    "memsql.log": TRACELOG_LINE,
}


def coverage_with(**statuses: str) -> dict:
    coverage = build_collector_coverage([])
    for name, status in statuses.items():
        coverage[name]["status"] = status
    return coverage


def write_assessed_fixture(report: Path) -> Path:
    """One MA node where every required collector ran; no score-bearing condition."""
    (report / "globalInfo").mkdir(parents=True)
    ma = report / "host1-MA"
    ma.mkdir()

    def write(name: str, data) -> None:
        (ma / name).write_text(json.dumps(data))

    write("informationSchemaMvNodes.json", {"rows": [
        {"ID": 1, "IP_ADDR": "host1", "PORT": 3306, "TYPE": "MA", "STATE": "online"},
    ]})
    write("showClusterStatus.json", {"rows": []})
    write("informationSchemaMvProcesslist.json", {"rows": []})
    write("showVariables.json", [{"rows": [
        {"Variable_name": "memsql_version", "Value": "9.0.51"},
        {"Variable_name": "ssl_cert", "Value": "/etc/memsql/server.crt"},
        {"Variable_name": "ssl_key", "Value": "/etc/memsql/server.key"},
        {"Variable_name": "ssl_ca", "Value": "/etc/memsql/ca.crt"},
    ]}])
    (ma / "memsqlTracelogs").mkdir()
    (ma / "memsqlTracelogs" / "memsql.log").write_text(TRACELOG_LINE)
    return report


class AssessCoverageTests(unittest.TestCase):
    def test_statuses_are_the_documented_vocabulary(self):
        self.assertEqual(("unassessed", "partial", "assessed", "legacy_unknown"), ASSESSMENT_STATUSES)

    def test_required_collectors_match_the_health_coverage_critical_set(self):
        self.assertEqual(
            {"mv_nodes", "cluster_status", "show_variables", "processlist", "tracelogs"},
            set(REQUIRED_COLLECTORS),
        )

    def test_no_evaluated_collector_and_no_score_bearing_finding_is_unassessed(self):
        self.assertEqual(UNASSESSED, assess_coverage(coverage_with(), []))
        self.assertEqual(UNASSESSED, assess_coverage(coverage_with(), [INFO]))
        self.assertEqual(UNASSESSED, assess_coverage({}, []))

    def test_a_score_bearing_finding_means_some_check_evaluated(self):
        self.assertEqual(PARTIAL, assess_coverage(coverage_with(), [WARNING]))

    def test_some_evaluated_collectors_are_partial(self):
        self.assertEqual(PARTIAL, assess_coverage(coverage_with(tracelogs=AVAILABLE), []))
        self.assertEqual(PARTIAL, assess_coverage(coverage_with(backup_history=CAPTURED_EMPTY), []))

    def test_every_required_collector_evaluated_is_assessed(self):
        full = {name: AVAILABLE for name in REQUIRED_COLLECTORS}
        self.assertEqual(ASSESSED, assess_coverage(coverage_with(**full), []))
        full["processlist"] = CAPTURED_EMPTY
        self.assertEqual(ASSESSED, assess_coverage(coverage_with(**full), [WARNING]))

    def test_a_required_collector_on_some_nodes_is_partial(self):
        statuses = {name: AVAILABLE for name in REQUIRED_COLLECTORS}
        statuses["show_variables"] = PARTIAL
        self.assertEqual(PARTIAL, assess_coverage(coverage_with(**statuses), []))
        statuses["show_variables"] = ABSENT
        self.assertEqual(PARTIAL, assess_coverage(coverage_with(**statuses), []))

    def test_saved_reports_without_a_status_are_legacy_unknown(self):
        self.assertEqual(LEGACY_UNKNOWN, report_assessment_status({}))
        self.assertEqual(LEGACY_UNKNOWN, report_assessment_status({"assessment_status": "bogus"}))
        self.assertEqual(LEGACY_UNKNOWN, report_assessment_status({"assessment_status": LEGACY_UNKNOWN}))
        for status in (UNASSESSED, PARTIAL, ASSESSED):
            self.assertEqual(status, report_assessment_status({"assessment_status": status}))


class AssessedHealthMetricsTests(unittest.TestCase):
    def test_unassessed_is_never_scored(self):
        self.assertEqual((None, None, None), assessed_health_metrics([], UNASSESSED))
        self.assertEqual((None, None, None), assessed_health_metrics([INFO], UNASSESSED))

    def test_partial_without_score_bearing_findings_is_not_scored(self):
        self.assertEqual((None, None, None), assessed_health_metrics([], PARTIAL))
        self.assertEqual((None, None, None), assessed_health_metrics([INFO], PARTIAL))

    def test_partial_with_findings_keeps_the_severity_index(self):
        self.assertEqual((95, "A", 5), assessed_health_metrics([WARNING, INFO], PARTIAL))

    def test_assessed_clean_report_scores_100(self):
        self.assertEqual((100, "A", 0), assessed_health_metrics([INFO], ASSESSED))

    def test_fresh_null_score_is_not_recomputed_on_read(self):
        for status in (UNASSESSED, PARTIAL):
            payload = {"assessment_status": status, "health_score": None, "recommendations": [INFO]}
            self.assertEqual((None, None, None), _resolve_health_metrics(payload))

    def test_legacy_null_score_keeps_the_existing_read_path(self):
        payload = {"health_score": None, "recommendations": [WARNING]}
        self.assertEqual((95, "A", 5), _resolve_health_metrics(payload))


class AnalyzedReportScoreTests(unittest.TestCase):
    """List, Overview, Issues, and triage agree on the stored assessment."""

    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def _analyze(self, source: Path, detected_format: str) -> dict:
        report_id = str(uuid.uuid4())

        async def analyze():
            await server.store.create_report_stub(report_id, "assess", 1, detected_format)
            await _parse_report_background(report_id, str(source), 1, anonymize=False, report_name="assess")
            payload = await server.store.read_report_payload(report_id)
            row = await server.store.get_report_fields(report_id, fields=["health_score", "cluster_risk_score"])
            return payload, row

        try:
            payload, row = asyncio.run(analyze())
            views = self._views(report_id)
        finally:
            asyncio.run(server.store.delete_report(report_id))
        return {"payload": payload, "row": row, **views}

    def _views(self, report_id: str) -> dict:
        listed = [r for r in self.client.get("/api/reports").json() if r["id"] == report_id]
        return {
            "list": listed[0],
            "overview": self.client.get(f"/api/reports/{report_id}/overview").json(),
            "recommendations": self.client.get(f"/api/reports/{report_id}/recommendations").json(),
            "triage": self.client.get(f"/api/reports/{report_id}/triage").json(),
        }

    def _assert_views(self, result: dict, status: str, score, grade, risk) -> None:
        self.assertEqual(status, result["payload"]["assessment_status"])
        self.assertEqual(score, result["payload"]["health_score"])
        self.assertEqual(grade, result["payload"]["health_grade"])
        self.assertEqual(risk, result["payload"]["cluster_risk_score"])
        # SQLite stores health_score as TEXT; only nullness and value matter here.
        stored = result["row"]["health_score"]
        self.assertEqual(score, None if stored is None else int(stored))
        stored_risk = result["row"]["cluster_risk_score"]
        self.assertEqual(risk, None if stored_risk is None else int(stored_risk))
        for view in ("list", "overview", "recommendations", "triage"):
            with self.subTest(view=view):
                body = result[view]
                self.assertEqual(status, body["assessment_status"])
                self.assertEqual(score, body["health_score"])
                self.assertEqual(grade, body["health_grade"])
                if view != "triage":
                    self.assertEqual(risk, body["cluster_risk_score"])

    def test_sparse_inputs_are_not_scored(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            for name, content in SPARSE_FILES.items():
                with self.subTest(name=name):
                    path = Path(temp_dir) / name
                    path.write_text(content)
                    result = self._analyze(path, "file")
                    expected = PARTIAL if name.endswith(".log") else UNASSESSED
                    self._assert_views(result, expected, None, None, None)

    def test_assessed_clean_report_scores_100(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            result = self._analyze(write_assessed_fixture(Path(temp_dir) / "report"), "directory")
        severities = {r["severity"] for r in result["payload"]["recommendations"]}
        self.assertFalse(severities & {"critical", "warning"})
        self._assert_views(result, ASSESSED, 100, "A", 0)

    def test_partial_report_with_findings_keeps_a_numeric_score(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            result = self._analyze(write_coverage_fixture(Path(temp_dir) / "report"), "directory")
        recs = result["payload"]["recommendations"]
        self.assertIn("backupHistory", {r["checker_id"] for r in recs})
        score = result["payload"]["health_score"]
        self.assertIsInstance(score, int)
        self._assert_views(result, PARTIAL, score, result["payload"]["health_grade"],
                           result["payload"]["cluster_risk_score"])

    def test_legacy_report_keeps_stored_values_without_rewrite(self):
        report_id = str(uuid.uuid4())
        payload = {
            "status": "ready",
            "health_score": 88,
            "health_grade": "B",
            "cluster_risk_score": 12,
            "recommendations": [dict(WARNING, title="Legacy finding")],
        }
        asyncio.run(server.store.create_report_stub(report_id, "legacy", 1, "zip"))
        asyncio.run(server.store.write_report_payload(report_id, payload))
        asyncio.run(server.store.update_report_fields(report_id, {"status": "ready", "health_score": 88}))
        try:
            path = server.store._report_payload_path(report_id)
            original = path.read_bytes()
            views = self._views(report_id)
            saved = asyncio.run(server.store.read_report_payload(report_id))
            self.assertEqual(original, path.read_bytes())
            self.assertEqual(json.loads(original), saved)
        finally:
            asyncio.run(server.store.delete_report(report_id))
        self.assertNotIn("assessment_status", saved)
        self.assertEqual((88, "B", 12), (saved["health_score"], saved["health_grade"], saved["cluster_risk_score"]))
        for view in ("list", "overview", "recommendations", "triage"):
            with self.subTest(view=view):
                self.assertEqual(LEGACY_UNKNOWN, views[view]["assessment_status"])
                self.assertEqual(88, views[view]["health_score"])
                self.assertEqual("B", views[view]["health_grade"])


if __name__ == "__main__":
    unittest.main()
