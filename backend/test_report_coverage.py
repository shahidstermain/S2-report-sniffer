"""Collector coverage: absent, unreadable and captured-empty collectors stay distinct."""
import asyncio
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from grounding import get_grounding
from parsers import (
    generate_recommendations,
    json_collector_status,
    parse_report_directory,
    parse_sparse_report_file,
    text_collector_status,
    tracelog_collector_status,
)
from report_coverage import (
    ABSENT,
    AVAILABLE,
    CAPTURED_EMPTY,
    COLLECTOR_STATUSES,
    PARTIAL,
    UNREADABLE,
    UNSUPPORTED,
    build_collector_coverage,
)

TEST_DATA_DIR = tempfile.mkdtemp(prefix="s2rs_cov_test_")
with patch.dict("os.environ", {"S2RS_DATA_DIR": TEST_DATA_DIR}):
    import server
    from server import _parse_report_background

TRACELOG_LINE = "2026-12-01 10:00:00.000 INFO: Server started\n"
FREE_STDOUT = (
    "              total        used        free      shared  buff/cache   available\n"
    "Mem:          16000       8000         8000          0           0  8000\n"
    "Swap:          2000          0         2000\n"
)


def write_coverage_fixture(report: Path) -> Path:
    """MA with an empty backup history and no availability groups file; LEAF without showVariables."""
    (report / "globalInfo").mkdir(parents=True)
    ma = report / "host1-MA"
    leaf = report / "host2-LEAF"
    ma.mkdir()
    leaf.mkdir()
    (ma / "informationSchemaMvBackupHistory.json").write_text(
        json.dumps([{"MemsqlID": "A1", "columns": ["DATABASE_NAME", "STATUS"], "rows": []}])
    )
    (ma / "informationSchemaMvNodes.json").write_text(json.dumps({"rows": [
        {"ID": 1, "IP_ADDR": "host1", "PORT": 3306, "TYPE": "MA", "STATE": "online"},
        {"ID": 2, "IP_ADDR": "host2", "PORT": 3307, "TYPE": "LEAF", "STATE": "online"},
    ]}))
    (ma / "showClusterStatus.json").write_text("{not json")
    (ma / "showVariables.json").write_text(json.dumps([{"rows": [
        {"Variable_name": "memsql_version", "Value": "9.0.51"},
    ]}]))
    for node in (ma, leaf):
        (node / "memsqlTracelogs").mkdir()
        (node / "memsqlTracelogs" / "memsql.log").write_text(TRACELOG_LINE)
        (node / "free_stdout").write_text(FREE_STDOUT)
    return report


class JsonCollectorStatusTests(unittest.TestCase):
    def setUp(self):
        self.node = Path(tempfile.mkdtemp(prefix="s2rs_cov_node_"))

    def _status(self, content: str | None, has_rows: bool = False) -> str:
        if content is not None:
            (self.node / "showClusterStatus.json").write_text(content)
        return json_collector_status(str(self.node), "showClusterStatus.json", has_rows)

    def test_missing_file_is_absent(self):
        self.assertEqual(ABSENT, self._status(None))

    def test_rows_make_the_collector_available(self):
        self.assertEqual(AVAILABLE, self._status(json.dumps({"rows": [{"a": 1}]}), has_rows=True))

    def test_an_empty_result_set_is_captured_empty(self):
        for content in (
            json.dumps({"rows": []}),
            json.dumps([{"MemsqlID": "A1", "columns": ["x"], "rows": []}]),
            json.dumps({"MV": {"columns": ["x"], "rows": []}}),
        ):
            with self.subTest(content=content):
                self.assertEqual(CAPTURED_EMPTY, self._status(content))

    def test_undecodable_or_rowless_output_is_unreadable(self):
        for content in ("{not json", json.dumps({"error": "permission denied"}), json.dumps([])):
            with self.subTest(content=content):
                self.assertEqual(UNREADABLE, self._status(content))


class NodeCollectorStatusTests(unittest.TestCase):
    def setUp(self):
        self.node = Path(tempfile.mkdtemp(prefix="s2rs_cov_node_"))
        self.logs = self.node / "memsqlTracelogs"

    def test_tracelog_statuses(self):
        self.assertEqual(ABSENT, tracelog_collector_status(str(self.node), []))
        self.logs.mkdir()
        self.assertEqual(CAPTURED_EMPTY, tracelog_collector_status(str(self.node), []))
        (self.logs / "memsql.log.zst").write_bytes(b"\x28\xb5\x2f\xfd")
        self.assertEqual(UNSUPPORTED, tracelog_collector_status(str(self.node), []))
        (self.logs / "memsql.log").write_text("garbage without timestamps\n")
        self.assertEqual(UNREADABLE, tracelog_collector_status(str(self.node), []))
        self.assertEqual(AVAILABLE, tracelog_collector_status(str(self.node), [{"message": "x"}]))

    def test_empty_tracelog_files_are_captured_empty(self):
        self.logs.mkdir()
        (self.logs / "memsql.log").write_text("")
        self.assertEqual(CAPTURED_EMPTY, tracelog_collector_status(str(self.node), []))

    def test_host_command_statuses(self):
        self.assertEqual(ABSENT, text_collector_status(str(self.node), "free", {}))
        (self.node / "free_stdout").write_text("free: command not found\n")
        self.assertEqual(UNREADABLE, text_collector_status(str(self.node), "free", {}))
        self.assertEqual(AVAILABLE, text_collector_status(str(self.node), "free", {"total_mb": 1}))


class CoverageAggregationTests(unittest.TestCase):
    def test_statuses_are_the_documented_vocabulary(self):
        self.assertEqual(
            ("available", "captured_empty", "absent", "unreadable", "partial", "unsupported"),
            COLLECTOR_STATUSES,
        )

    def test_cluster_snapshot_uses_the_best_node_observation(self):
        coverage = build_collector_coverage([
            {"backup_history": CAPTURED_EMPTY, "mv_nodes": ABSENT},
            {"backup_history": UNREADABLE, "mv_nodes": AVAILABLE},
        ])
        self.assertEqual(CAPTURED_EMPTY, coverage["backup_history"]["status"])
        self.assertEqual("cluster", coverage["backup_history"]["scope"])
        self.assertEqual({"captured_empty": 1, "unreadable": 1}, coverage["backup_history"]["nodes"])
        self.assertEqual(AVAILABLE, coverage["mv_nodes"]["status"])

    def test_node_local_collector_on_some_nodes_is_partial(self):
        coverage = build_collector_coverage([
            {"show_variables": AVAILABLE, "tracelogs": AVAILABLE},
            {"show_variables": ABSENT, "tracelogs": AVAILABLE},
        ])
        self.assertEqual(PARTIAL, coverage["show_variables"]["status"])
        self.assertEqual("node", coverage["show_variables"]["scope"])
        self.assertEqual(AVAILABLE, coverage["tracelogs"]["status"])

    def test_node_local_collector_without_evaluated_nodes_keeps_the_failure(self):
        coverage = build_collector_coverage([{"free": UNREADABLE}, {"free": ABSENT}])
        self.assertEqual(UNREADABLE, coverage["free"]["status"])

    def test_no_nodes_means_every_collector_is_absent(self):
        coverage = build_collector_coverage([])
        self.assertTrue(coverage)
        self.assertEqual({ABSENT}, {entry["status"] for entry in coverage.values()})


class ParsedCoverageTests(unittest.TestCase):
    def test_directory_parse_reports_each_collector_status(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_cov_dir_"))
        parsed = parse_report_directory(str(write_coverage_fixture(root / "report")), "report")
        statuses = {name: entry["status"] for name, entry in parsed["collector_coverage"].items()}
        self.assertEqual(CAPTURED_EMPTY, statuses["backup_history"])
        self.assertEqual(ABSENT, statuses["availability_groups"])
        self.assertEqual(UNREADABLE, statuses["cluster_status"])
        self.assertEqual(AVAILABLE, statuses["mv_nodes"])
        self.assertEqual(ABSENT, statuses["processlist"])
        self.assertEqual(PARTIAL, statuses["show_variables"])
        self.assertEqual(AVAILABLE, statuses["tracelogs"])
        self.assertEqual(AVAILABLE, statuses["free"])
        self.assertEqual(ABSENT, statuses["df"])
        for node in parsed["nodes"]:
            self.assertNotIn("collector_status", node)

    def test_sparse_inputs_report_absent_cluster_collectors(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_cov_sparse_"))
        files = {
            "memsql.cnf": "maximum_memory = 1000\n",
            "config.json": json.dumps({"maximum_memory": 1000}),
            "memsql.log": TRACELOG_LINE,
        }
        for name, content in files.items():
            with self.subTest(name=name):
                path = root / name
                path.write_text(content)
                coverage = parse_sparse_report_file(str(path))["collector_coverage"]
                expected_tracelogs = AVAILABLE if name.endswith(".log") else ABSENT
                self.assertEqual(expected_tracelogs, coverage["tracelogs"]["status"])
                self.assertEqual(ABSENT, coverage["backup_history"]["status"])
                self.assertEqual(ABSENT, coverage["availability_groups"]["status"])
                self.assertEqual(ABSENT, coverage["mv_nodes"]["status"])


MISSING_INPUT_CHECKERS = {"backupHistory", "highAvailability"}
SPARSE_FILES = {
    "memsql.cnf": "maximum_memory = 1000\n",
    "config.json": json.dumps({"maximum_memory": 1000}),
    "memsql.log": TRACELOG_LINE,
}


class MissingInputFindingTests(unittest.TestCase):
    def test_sparse_inputs_do_not_claim_missing_backups_or_ha(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_cov_sparse_"))
        for name, content in SPARSE_FILES.items():
            with self.subTest(name=name):
                path = root / name
                path.write_text(content)
                emitted = {r["checker_id"] for r in parse_sparse_report_file(str(path))["recommendations"]}
                self.assertFalse(emitted & MISSING_INPUT_CHECKERS)

    def test_directory_with_absent_collectors_omits_missing_input_findings(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_cov_dir_"))
        report = write_coverage_fixture(root / "report")
        (report / "host1-MA" / "informationSchemaMvBackupHistory.json").unlink()
        emitted = {r["checker_id"] for r in parse_report_directory(str(report), "report")["recommendations"]}
        self.assertFalse(emitted & MISSING_INPUT_CHECKERS)

    def test_directory_with_captured_empty_backup_history_keeps_the_finding(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_cov_dir_"))
        parsed = parse_report_directory(str(write_coverage_fixture(root / "report")), "report")
        emitted = {r["checker_id"] for r in parsed["recommendations"]}
        self.assertIn("backupHistory", emitted)
        self.assertNotIn("highAvailability", emitted)

    def test_grounding_states_the_captured_empty_requirement(self):
        for checker_id in MISSING_INPUT_CHECKERS:
            with self.subTest(checker_id=checker_id):
                self.assertIn("absent or unreadable", get_grounding(checker_id)["criterion"])

    def test_fallback_rules_need_a_captured_empty_backup_history(self):
        def fallback_titles(report: dict) -> set:
            with patch("superchecker.run_superchecker", side_effect=RuntimeError("boom")):
                return {r["title"] for r in generate_recommendations(report)}

        self.assertNotIn("No backup history found", fallback_titles({}))
        absent = {"collector_coverage": build_collector_coverage([])}
        self.assertNotIn("No backup history found", fallback_titles(absent))
        captured = {"collector_coverage": build_collector_coverage([{"backup_history": CAPTURED_EMPTY}])}
        self.assertIn("No backup history found", fallback_titles(captured))


class PersistedCoverageTests(unittest.TestCase):
    def test_worker_saves_collector_coverage(self):
        report_id = str(uuid.uuid4())
        with tempfile.TemporaryDirectory() as temp_dir:
            report = write_coverage_fixture(Path(temp_dir) / "report")

            async def analyze():
                await server.store.create_report_stub(report_id, "coverage", 1, "directory")
                await _parse_report_background(report_id, str(report), 1, anonymize=True, report_name="coverage")
                return await server.store.read_report_payload(report_id)

            try:
                payload = asyncio.run(analyze())
            finally:
                asyncio.run(server.store.delete_report(report_id))
        coverage = payload["collector_coverage"]
        self.assertEqual(CAPTURED_EMPTY, coverage["backup_history"]["status"])
        self.assertEqual(PARTIAL, coverage["show_variables"]["status"])
        self.assertEqual({"available": 1, "absent": 1}, coverage["show_variables"]["nodes"])


if __name__ == "__main__":
    unittest.main()
