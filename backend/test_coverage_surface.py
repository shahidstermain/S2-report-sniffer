"""Overview, Issues, and exports surface bounded coverage and an honest score label."""
import asyncio
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from investigation import build_glean_packet
from product_features import build_markdown_export, build_portable_html
from report_coverage import (
    ASSESSED,
    LEGACY_UNKNOWN,
    MAX_PARSE_WARNING_CHARS,
    MAX_PARSE_WARNINGS,
    PARTIAL,
    REQUIRED_COLLECTORS,
    UNASSESSED,
    build_collector_coverage,
    coverage_summary,
    sanitize_capabilities,
    sanitize_parse_warnings,
    score_label,
)
from test_assessment_status import write_assessed_fixture
from test_report_coverage import write_coverage_fixture

TEST_DATA_DIR = tempfile.mkdtemp(prefix="s2rs_surface_test_")
with patch.dict("os.environ", {"S2RS_DATA_DIR": TEST_DATA_DIR}):
    import server
    from server import _parse_report_background, app

HEURISTIC_LABEL = "Sniffer heuristic"
NOT_OFFICIAL = "not an official SingleStore health verdict"
ORIGINAL_COMMAND_MARKER = "s2rs-secret-command-marker"


class ParseWarningSanitizerTests(unittest.TestCase):
    def test_absolute_paths_and_control_characters_are_removed(self):
        warnings = sanitize_parse_warnings([
            "Skipped /Users/alice/reports/report-1/host1-MA/memsqlTracelogs/x.log\x1b[31m",
            "Bad C:\\Users\\bob\\report\\file.json here",
            "Missing informationSchemaMvNodes.json / clusterTopology.json",
        ])
        self.assertEqual("Skipped <path> [31m", warnings[0])
        self.assertEqual("Bad <path> here", warnings[1])
        self.assertEqual("Missing informationSchemaMvNodes.json / clusterTopology.json", warnings[2])

    def test_count_and_length_are_bounded(self):
        warnings = sanitize_parse_warnings([f"warning {i} " + "x" * 1000 for i in range(50)])
        self.assertEqual(MAX_PARSE_WARNINGS, len(warnings))
        self.assertTrue(all(len(w) <= MAX_PARSE_WARNING_CHARS for w in warnings))
        self.assertTrue(warnings[0].endswith("..."))

    def test_non_text_duplicates_and_non_lists_are_dropped(self):
        self.assertEqual(["a"], sanitize_parse_warnings(["a", "a", None, 3, {"x": 1}, "  "]))
        self.assertEqual([], sanitize_parse_warnings("not a list"))
        self.assertEqual([], sanitize_parse_warnings(None))


class CapabilitySanitizerTests(unittest.TestCase):
    def test_missing_capabilities_stay_null(self):
        self.assertIsNone(sanitize_capabilities({}))
        self.assertIsNone(sanitize_capabilities(None))

    def test_only_known_fields_are_kept_and_bounded(self):
        cleaned = sanitize_capabilities({
            "mode": "sparse",
            "partial": True,
            "engine_version": "9" * 500,
            "version_support": "supported",
            "features": {
                "queries": {"available": False, "reason": "r" * 500, "extra": "drop"},
                "bogus": {"available": True},
            },
            "extra": "drop",
        })
        self.assertEqual({"mode", "partial", "engine_version", "version_support", "features"}, set(cleaned))
        self.assertEqual({"queries"}, set(cleaned["features"]))
        self.assertEqual({"available", "reason"}, set(cleaned["features"]["queries"]))
        self.assertLessEqual(len(cleaned["engine_version"]), 64)
        self.assertLessEqual(len(cleaned["features"]["queries"]["reason"]), 160)


def fresh_payload(status: str, **extra) -> dict:
    coverage = build_collector_coverage([])
    for name in extra.pop("evaluated", ()):
        coverage[name]["status"] = "available"
    return {"assessment_status": status, "collector_coverage": coverage, "input_mode": "bundle", **extra}


class CoverageSummaryTests(unittest.TestCase):
    def test_collection_scope(self):
        cases = [
            ({"input_mode": "sparse"}, "sparse"),
            ({"input_mode": "bundle", "node_count": 1, "cluster_overview": {"total_nodes": 3}}, "one_host"),
            ({"input_mode": "bundle", "node_count": 1, "cluster_overview": {"total_nodes": 1}}, "ordinary"),
            ({"input_mode": "bundle", "node_count": 3, "cluster_overview": {"total_nodes": 3}}, "ordinary"),
            ({"input_mode": "bundle", "node_count": 0}, "unknown"),
            ({}, "unknown"),
        ]
        for payload, expected in cases:
            with self.subTest(payload=payload):
                summary = coverage_summary(payload, health_score=None, kubernetes=None)
                self.assertEqual(expected, summary["scope"]["collection"])

    def test_masked_and_kubernetes_are_reported_only_when_evidenced(self):
        unknown = coverage_summary({}, health_score=None, kubernetes=None)["scope"]
        self.assertIsNone(unknown["masked"])
        self.assertIsNone(unknown["kubernetes"])
        known = coverage_summary(
            {"privacy": {"anonymized": True}}, health_score=None, kubernetes=True
        )["scope"]
        self.assertTrue(known["masked"])
        self.assertTrue(known["kubernetes"])
        self.assertFalse(coverage_summary({"privacy": {"anonymized": False}}, health_score=None,
                                          kubernetes=False)["scope"]["masked"])

    def test_filtered_scope_is_not_claimed_without_evidence(self):
        self.assertNotIn("filtered", coverage_summary({}, health_score=None, kubernetes=None)["scope"])

    def test_legacy_reports_are_historical_with_unknown_coverage(self):
        summary = coverage_summary({"health_score": 88}, health_score=88, kubernetes=None)
        self.assertEqual(LEGACY_UNKNOWN, summary["assessment_status"])
        self.assertEqual({}, summary["collectors"])
        self.assertIsNone(summary["missing_required_collectors"])
        self.assertEqual("historical", summary["score_scope"])
        self.assertIn(HEURISTIC_LABEL, summary["score_note"])
        self.assertIn(NOT_OFFICIAL, summary["score_note"])

    def test_unassessed_report_is_not_scored(self):
        summary = coverage_summary(fresh_payload(UNASSESSED), health_score=None, kubernetes=None)
        self.assertEqual("not_scored", summary["score_scope"])
        self.assertEqual(list(REQUIRED_COLLECTORS), summary["required_collectors"])
        self.assertEqual(sorted(REQUIRED_COLLECTORS), sorted(summary["missing_required_collectors"]))
        self.assertIn("Not scored", summary["score_note"])

    def test_partial_numeric_score_is_limited_to_observed_findings(self):
        payload = fresh_payload(PARTIAL, evaluated=("mv_nodes", "tracelogs"))
        summary = coverage_summary(payload, health_score=95, kubernetes=None)
        self.assertEqual("observed_findings", summary["score_scope"])
        self.assertIn("limited to observed findings", summary["score_note"])
        self.assertIn(HEURISTIC_LABEL, summary["score_note"])
        self.assertEqual(["cluster_status", "show_variables", "processlist"], summary["missing_required_collectors"])
        self.assertIn("cluster_status", summary["score_note"])

    def test_assessed_report_has_full_scope(self):
        payload = fresh_payload(ASSESSED, evaluated=REQUIRED_COLLECTORS)
        summary = coverage_summary(payload, health_score=100, kubernetes=None)
        self.assertEqual("full", summary["score_scope"])
        self.assertEqual([], summary["missing_required_collectors"])
        self.assertIn(NOT_OFFICIAL, summary["score_note"])

    def test_collector_entries_are_bounded_to_the_known_vocabulary(self):
        payload = fresh_payload(PARTIAL)
        payload["collector_coverage"]["injected"] = {"status": "available"}
        payload["collector_coverage"]["mv_nodes"] = {"status": "bogus", "scope": "cluster", "nodes": {"bogus": 1}}
        collectors = coverage_summary(payload, health_score=None, kubernetes=None)["collectors"]
        self.assertNotIn("injected", collectors)
        self.assertEqual("absent", collectors["mv_nodes"]["status"])
        self.assertEqual({}, collectors["mv_nodes"]["nodes"])


class ScoreLabelTests(unittest.TestCase):
    def test_labels(self):
        self.assertEqual("not scored", score_label(None, UNASSESSED))
        self.assertEqual("not scored", score_label(None, PARTIAL))
        self.assertEqual("unknown", score_label(None, LEGACY_UNKNOWN))
        self.assertEqual("?", score_label(None, LEGACY_UNKNOWN, missing="?"))
        self.assertEqual("0", score_label(0, ASSESSED))
        self.assertEqual("72", score_label(72, LEGACY_UNKNOWN))
        self.assertEqual("95 (limited to observed findings)", score_label(95, PARTIAL))
        self.assertEqual("5", score_label(5, PARTIAL, limited=False))


class ExportLabelTests(unittest.TestCase):
    def test_unscored_reports_never_render_none_or_zero(self):
        payload = {"report_name": "r", "assessment_status": UNASSESSED, "health_score": None,
                   "health_grade": None, "cluster_risk_score": None, "recommendations": []}
        markdown = build_markdown_export(payload)
        self.assertIn("Finding Severity Index (Sniffer):** not scored", markdown)
        self.assertIn("Finding risk score (Sniffer):** not scored", markdown)
        html_doc = build_portable_html(payload)
        self.assertIn("<b>not scored</b>Sniffer severity index", html_doc)
        self.assertIn("<b>not scored</b>Sniffer finding risk", html_doc)
        packet = build_glean_packet(payload, report_id=str(uuid.uuid4()))
        text = json.dumps(packet)
        self.assertIn("Finding Severity Index (Sniffer):** not scored", text)
        self.assertNotIn("Severity Index (Sniffer):** None", text)

    def test_zero_score_is_not_rendered_as_unknown(self):
        payload = {"report_name": "r", "assessment_status": ASSESSED, "health_score": 0,
                   "cluster_risk_score": 100, "recommendations": []}
        self.assertIn("Finding Severity Index (Sniffer):** 0", build_markdown_export(payload))

    def test_partial_score_is_labelled_in_exports(self):
        payload = {"report_name": "r", "assessment_status": PARTIAL, "health_score": 95,
                   "health_grade": "A", "cluster_risk_score": 5, "recommendations": []}
        self.assertIn("95 (limited to observed findings)", build_markdown_export(payload))


class AnalyzedCoverageViewTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def _analyze(self, source: Path, detected_format: str) -> dict:
        report_id = str(uuid.uuid4())

        async def analyze():
            await server.store.create_report_stub(report_id, "surface", 1, detected_format)
            await _parse_report_background(report_id, str(source), 1, anonymize=False, report_name="surface")

        try:
            asyncio.run(analyze())
            payload_bytes = Path(server.store._report_payload_path(report_id)).read_bytes()
            logs_path = Path(server.store._report_payload_path(report_id)).parent / "logs.jsonl"
            result = {
                "payload_bytes": payload_bytes,
                "logs_bytes": logs_path.read_bytes() if logs_path.exists() else b"",
                "overview": self.client.get(f"/api/reports/{report_id}/overview").json(),
                "recommendations": self.client.get(f"/api/reports/{report_id}/recommendations").json(),
                "triage": self.client.get(f"/api/reports/{report_id}/triage").json(),
                "exports": [
                    self.client.get(f"/api/reports/{report_id}/export/{kind}").text
                    for kind in ("slack", "markdown", "html", "glean", "json")
                ],
            }
        finally:
            asyncio.run(server.store.delete_report(report_id))
        return result

    def test_sparse_input_surfaces_mode_capabilities_warnings_and_coverage(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "memsql.cnf"
            path.write_text("maximum_memory = 1000\n")
            result = self._analyze(path, "file")
        overview = result["overview"]
        self.assertEqual("sparse", overview["input_mode"])
        self.assertTrue(overview["capabilities"]["partial"])
        self.assertIn("Partial input: unavailable dashboard sections are disabled.", overview["parse_warnings"])
        self.assertIn("collector_availability", overview)
        coverage = overview["coverage"]
        self.assertEqual(UNASSESSED, coverage["assessment_status"])
        self.assertEqual("sparse", coverage["scope"]["collection"])
        self.assertEqual("not_scored", coverage["score_scope"])
        for view in ("recommendations", "triage"):
            with self.subTest(view=view):
                self.assertEqual(coverage, result[view]["coverage"])
        self.assertIn("health_coverage", result["recommendations"])
        slack = json.loads(result["exports"][0])
        self.assertIn("Finding Severity Index (Sniffer) not scored", slack["title"])
        self.assertNotIn("None", slack["title"])

    def test_full_archive_capabilities_come_from_collector_coverage(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            result = self._analyze(write_coverage_fixture(Path(temp_dir) / "report"), "directory")
        overview = result["overview"]
        self.assertEqual("bundle", overview["input_mode"])
        features = overview["capabilities"]["features"]
        self.assertTrue(features["overview"]["available"])
        self.assertFalse(features["queries"]["available"])
        coverage = overview["coverage"]
        self.assertEqual(PARTIAL, coverage["assessment_status"])
        self.assertEqual("observed_findings", coverage["score_scope"])
        self.assertEqual("ordinary", coverage["scope"]["collection"])
        self.assertEqual("partial", coverage["collectors"]["show_variables"]["status"])

    def test_index_original_command_is_not_persisted_or_exported(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = write_assessed_fixture(Path(temp_dir) / "report")
            (report / "index.json").write_text(json.dumps({
                "originalCommand": f"sdb-report collect --password {ORIGINAL_COMMAND_MARKER}",
                "version": "8.9.1",
            }))
            result = self._analyze(report, "directory")
        marker = ORIGINAL_COMMAND_MARKER.encode()
        self.assertNotIn(marker, result["payload_bytes"])
        self.assertNotIn(marker, result["logs_bytes"])
        for text in result["exports"]:
            self.assertNotIn(ORIGINAL_COMMAND_MARKER, text)

    def test_legacy_report_coverage_is_unknown(self):
        report_id = str(uuid.uuid4())
        payload = {"status": "ready", "health_score": 72, "health_grade": "C",
                   "cluster_risk_score": 28, "recommendations": []}
        asyncio.run(server.store.create_report_stub(report_id, "legacy", 1, "zip"))
        asyncio.run(server.store.write_report_payload(report_id, payload))
        try:
            overview = self.client.get(f"/api/reports/{report_id}/overview").json()
            recs = self.client.get(f"/api/reports/{report_id}/recommendations").json()
        finally:
            asyncio.run(server.store.delete_report(report_id))
        self.assertIsNone(overview["input_mode"])
        self.assertIsNone(overview["capabilities"])
        self.assertEqual([], overview["parse_warnings"])
        self.assertEqual(LEGACY_UNKNOWN, overview["coverage"]["assessment_status"])
        self.assertEqual("historical", overview["coverage"]["score_scope"])
        self.assertEqual(overview["coverage"], recs["coverage"])
        self.assertEqual(72, overview["health_score"])


if __name__ == "__main__":
    unittest.main()
