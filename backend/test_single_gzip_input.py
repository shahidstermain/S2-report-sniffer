"""A single gzip-compressed file with no Cluster Report root is a sparse input or unsupported."""
import asyncio
import gzip
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from parsers import parse_report_archive_streaming
from report_coverage import ABSENT, AVAILABLE, UNASSESSED
from test_report_coverage import TRACELOG_LINE

TEST_DATA_DIR = tempfile.mkdtemp(prefix="s2rs_gzip_test_")
with patch.dict("os.environ", {"S2RS_DATA_DIR": TEST_DATA_DIR}):
    import server
    from server import _parse_report_background

SPARSE_WARNING = "Single compressed file without a Cluster Report root; analyzed as a sparse input."


def write_gzip(directory: Path, name: str, content: bytes) -> Path:
    path = directory / f"{name}.gz"
    with gzip.open(path, "wb") as handle:
        handle.write(content)
    return path


class SingleGzipParseTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="s2rs_gzip_in_"))

    def test_supported_tracelog_is_parsed_as_sparse(self):
        parsed = parse_report_archive_streaming(str(write_gzip(self.dir, "memsql.log", TRACELOG_LINE.encode())))
        self.assertEqual("sparse", parsed["input_mode"])
        self.assertEqual("gz", parsed["detected_format"])
        self.assertIn(SPARSE_WARNING, parsed["parse_warnings"])
        self.assertEqual(AVAILABLE, parsed["collector_coverage"]["tracelogs"]["status"])
        self.assertTrue(parsed["logs"])
        self.assertEqual([], parsed["nodes"])

    def test_supported_config_is_parsed_as_sparse(self):
        parsed = parse_report_archive_streaming(str(write_gzip(self.dir, "memsql.cnf", b"maximum_memory = 1000\n")))
        self.assertEqual("sparse", parsed["input_mode"])
        self.assertTrue(parsed["capabilities"]["partial"])
        self.assertEqual({ABSENT}, {e["status"] for e in parsed["collector_coverage"].values()})

    def test_unsupported_suffix_is_reported_without_analysis(self):
        parsed = parse_report_archive_streaming(str(write_gzip(self.dir, "core-dump", b"\x00\x01binary")))
        self.assertEqual("sparse", parsed["input_mode"])
        self.assertEqual("gz", parsed["detected_format"])
        self.assertEqual([], parsed["recommendations"])
        self.assertTrue(any("not a supported sparse input" in w for w in parsed["parse_warnings"]))
        self.assertFalse(any("No node directories detected" in w for w in parsed["parse_warnings"]))
        self.assertEqual({ABSENT}, {e["status"] for e in parsed["collector_coverage"].values()})

    def test_oversized_supported_file_is_reported_as_unsupported(self):
        archive = write_gzip(self.dir, "memsql.log", TRACELOG_LINE.encode() * 10)
        with patch("parsers.MAX_JSON_FILE_BYTES_DEFAULT", 16):
            parsed = parse_report_archive_streaming(str(archive))
        self.assertTrue(any("not a supported sparse input" in w for w in parsed["parse_warnings"]))
        self.assertEqual([], parsed["logs"])


class SingleGzipAnalysisTests(unittest.TestCase):
    def test_worker_leaves_a_single_gzip_config_unscored(self):
        report_id = str(uuid.uuid4())
        with tempfile.TemporaryDirectory() as temp_dir:
            archive = write_gzip(Path(temp_dir), "memsql.cnf", b"maximum_memory = 1000\n")

            async def analyze():
                await server.store.create_report_stub(report_id, "gz", 1, "gz")
                await _parse_report_background(report_id, str(archive), 1, anonymize=False, report_name="gz")
                return await server.store.read_report_payload(report_id)

            try:
                payload = asyncio.run(analyze())
            finally:
                asyncio.run(server.store.delete_report(report_id))
        self.assertEqual("ready", payload["status"])
        self.assertEqual("sparse", payload["input_mode"])
        self.assertEqual(UNASSESSED, payload["assessment_status"])
        self.assertIsNone(payload["health_score"])
        self.assertIn(SPARSE_WARNING, payload["parse_warnings"])


if __name__ == "__main__":
    unittest.main()
