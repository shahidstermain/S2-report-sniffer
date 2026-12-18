"""Bundle capabilities are computed from recorded collector coverage, never guessed."""
import tempfile
import unittest
from pathlib import Path

from parsers import parse_report_directory
from product_features import build_bundle_capabilities
from report_coverage import sanitize_capabilities
from test_report_coverage import write_coverage_fixture

FEATURES = (
    "overview", "charts", "nodes", "storage", "queries", "logs", "log-search", "config", "recommendations",
)


def coverage(**statuses: str) -> dict:
    """Coverage block with every collector ``absent`` except the named ones."""
    names = (
        "mv_nodes", "cluster_status", "processlist", "backup_history", "availability_groups",
        "show_variables", "tracelogs", "free", "df",
    )
    return {name: {"status": statuses.get(name, "absent")} for name in names}


class BundleCapabilityComputationTests(unittest.TestCase):
    def test_unrecorded_coverage_returns_none(self):
        for payload in ({}, {"collector_coverage": None}, {"collector_coverage": {}}, {"collector_coverage": []}):
            self.assertIsNone(build_bundle_capabilities(payload), payload)

    def test_shape_matches_the_existing_capability_contract(self):
        caps = build_bundle_capabilities({"collector_coverage": coverage(mv_nodes="available")})
        self.assertEqual({"mode", "partial", "engine_version", "version_support", "features"}, set(caps))
        self.assertEqual("bundle", caps["mode"])
        self.assertEqual(set(FEATURES), set(caps["features"]))
        for state in caps["features"].values():
            self.assertEqual({"available", "reason"}, set(state))
            self.assertIsInstance(state["available"], bool)
        self.assertIsNotNone(sanitize_capabilities(caps))

    def test_available_and_captured_empty_collectors_enable_their_tabs(self):
        caps = build_bundle_capabilities({"collector_coverage": coverage(
            mv_nodes="available", processlist="captured_empty", show_variables="partial",
            tracelogs="available", df="captured_empty",
        )})
        features = caps["features"]
        for name in ("overview", "nodes", "queries", "config", "logs", "log-search", "storage"):
            self.assertTrue(features[name]["available"], name)
        self.assertFalse(caps["partial"])

    def test_verified_absent_collector_disables_only_its_tab(self):
        caps = build_bundle_capabilities({"collector_coverage": coverage(
            mv_nodes="available", show_variables="available", tracelogs="available", df="available",
        )})
        self.assertFalse(caps["features"]["queries"]["available"])
        self.assertIn("processlist", caps["features"]["queries"]["reason"])
        self.assertTrue(caps["partial"])
        for name in ("overview", "nodes", "storage", "config", "logs", "log-search", "charts", "recommendations"):
            self.assertTrue(caps["features"][name]["available"], name)

    def test_unreadable_and_unsupported_count_as_not_available(self):
        caps = build_bundle_capabilities({"collector_coverage": coverage(
            mv_nodes="available", processlist="unreadable", show_variables="unsupported",
        )})
        self.assertFalse(caps["features"]["queries"]["available"])
        self.assertFalse(caps["features"]["config"]["available"])

    def test_saved_data_keeps_a_tab_enabled_when_its_collector_is_absent(self):
        payload = {
            "collector_coverage": coverage(mv_nodes="available"),
            "query_patterns": {"repeated_patterns": [{"x": 1}], "slow_queries": []},
            "storage": [{"database": "d"}],
            "log_count": 12,
            "nodes": [{"hostname": "h", "show_variables": {"a": "b"}}],
        }
        features = build_bundle_capabilities(payload)["features"]
        self.assertTrue(features["queries"]["available"])
        self.assertTrue(features["storage"]["available"])
        self.assertTrue(features["logs"]["available"])
        self.assertTrue(features["config"]["available"])

    def test_empty_analytics_skeletons_are_not_data(self):
        payload = {
            "collector_coverage": coverage(mv_nodes="available"),
            "query_patterns": {"analyzer_version": 2, "slow_queries": [], "slow_count": 0},
            "query_analysis": {"summary": {"long_running_count": 0}, "long_running": []},
        }
        self.assertFalse(build_bundle_capabilities(payload)["features"]["queries"]["available"])

    def test_tabs_without_a_single_source_collector_stay_enabled(self):
        features = build_bundle_capabilities({"collector_coverage": coverage()})["features"]
        self.assertTrue(features["charts"]["available"])
        self.assertTrue(features["recommendations"]["available"])

    def test_collector_missing_from_coverage_is_unknown_and_stays_enabled(self):
        features = build_bundle_capabilities(
            {"collector_coverage": {"mv_nodes": {"status": "available"}}}
        )["features"]
        for name in FEATURES:
            self.assertTrue(features[name]["available"], name)

    def test_version_comes_from_the_report_when_present(self):
        caps = build_bundle_capabilities(
            {"collector_coverage": coverage(mv_nodes="available"), "version": "8.7.12"}
        )
        self.assertEqual("8.7.12", caps["engine_version"])
        self.assertEqual("supported", caps["version_support"])


class BundleCapabilityParseTests(unittest.TestCase):
    def test_full_archive_parse_records_computed_capabilities(self):
        root = write_coverage_fixture(Path(tempfile.mkdtemp(prefix="s2rs_bcap_")) / "report")
        parsed = parse_report_directory(str(root), "report")
        caps = parsed["capabilities"]
        self.assertEqual("bundle", caps["mode"])
        features = caps["features"]
        for name in ("overview", "nodes", "logs", "log-search", "config", "charts", "recommendations"):
            self.assertTrue(features[name]["available"], name)
        # processlist and df are absent and cluster_status is unreadable; no saved data contradicts them.
        for name in ("queries", "storage"):
            self.assertFalse(features[name]["available"], name)
        self.assertTrue(caps["partial"])

    def test_computed_capabilities_use_recorded_coverage_not_a_rescan(self):
        root = write_coverage_fixture(Path(tempfile.mkdtemp(prefix="s2rs_bcap_")) / "report")
        parsed = parse_report_directory(str(root), "report")
        self.assertEqual(parsed["capabilities"], build_bundle_capabilities(parsed))


class LegacyCapabilityTests(unittest.TestCase):
    def test_legacy_payload_without_coverage_keeps_stored_capabilities(self):
        stored = {"mode": "bundle", "partial": False, "features": {"queries": {"available": True, "reason": "Available"}}}
        self.assertEqual(stored["features"], sanitize_capabilities(stored)["features"])
        self.assertIsNone(build_bundle_capabilities({"capabilities": stored}))
        self.assertIsNone(sanitize_capabilities({}))


if __name__ == "__main__":
    unittest.main()
