"""Regression tests for sdb-report parsing edge cases (wrong analysis / read failures)."""
import io
import json
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from parsers import (
    _detect_archive_format,
    _extract_rows_from_json_data,
    _node_role_from_dir_name,
    _validate_extract_path,
    build_cluster_overview,
    build_cluster_overview_from_topology,
    build_minimal_cluster_overview,
    ensure_supported_archive_format,
    extract_memory_utilization_trend,
    infer_deployment_method,
    parse_cluster_topology,
    parse_report_archive_streaming,
    parse_report_directory,
    parse_sdb_json_table,
    read_stdout,
    resolve_cluster_overview,
    resolve_memory_utilization,
)
from product_features import anonymize_report


class TestJsonRowExtraction(unittest.TestCase):
    def test_memsqlid_list_wrapper(self):
        data = [
            {
                "MemsqlID": 1,
                "MV_NODES": {
                    "rows": [
                        {"MEMSQL_ID": 1, "HOSTNAME": "n1", "ROLE": "Master Aggregator", "STATE": "online"},
                        {"MEMSQL_ID": 2, "HOSTNAME": "n2", "ROLE": "Leaf", "STATE": "online"},
                    ]
                },
            }
        ]
        rows = _extract_rows_from_json_data(data)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["ROLE"], "Master Aggregator")

    def test_parse_sdb_json_table_memsqlid_wrapper(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_json_wrap_"))
        node = root / "node-MA"
        node.mkdir()
        (node / "informationSchemaMvNodes.json").write_text(json.dumps([
            {"MemsqlID": 1, "MV_NODES": {"rows": [{"ROLE": "Leaf", "HOSTNAME": "leaf1"}]}}
        ]))
        rows = parse_sdb_json_table(str(node), "informationSchemaMvNodes.json")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["HOSTNAME"], "leaf1")


class TestNodeDirDetection(unittest.TestCase):
    def test_role_suffix_variants(self):
        cases = {
            "host-MasterAggregator": ("host", "MA"),
            "host-ChildAggregator": ("host", "CA"),
            "host-Leaf": ("host", "LEAF"),
            "db-1-MA": ("db-1", "MA"),
        }
        for name, expected in cases.items():
            self.assertEqual(_node_role_from_dir_name(name), expected)

    def test_content_based_uuid_node_dir(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_uuid_node_"))
        report = root / "report"
        node = report / "a1b2c3d4-e5f6-7890-abcd-ef1234567890"
        node.mkdir(parents=True)
        (report / "globalInfo").mkdir()
        (node / "memsqlConfig.json").write_text("{}")

        parsed = parse_report_directory(str(report), "uuid-report")
        self.assertEqual(parsed["raw_node_count"], 1)
        self.assertEqual(parsed["cluster_overview"]["total_nodes"], 1)

    def test_three_node_topology_from_directories(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_three_node_"))
        report = root / "report"
        (report / "globalInfo").mkdir(parents=True)
        for dirname in ("host-MasterAggregator", "host-ChildAggregator", "host-Leaf"):
            nd = report / dirname
            nd.mkdir()
            (nd / "memsqlConfig.json").write_text("{}")

        parsed = parse_report_directory(str(report), "three-node")
        self.assertEqual(parsed["raw_node_count"], 3)
        co = parsed["cluster_overview"]
        self.assertEqual(co["aggregators"], 2)
        self.assertEqual(co["leaves"], 1)
        self.assertEqual(co.get("topology_source"), "node_directories")


class TestRoleNormalization(unittest.TestCase):
    def test_master_aggregator_role_string(self):
        mv_nodes = [
            {"ROLE": "Master Aggregator", "STATE": "online", "HOSTNAME": "ma1"},
            {"ROLE": "Leaf", "STATE": "online", "HOSTNAME": "leaf1"},
        ]
        overview = build_cluster_overview(mv_nodes, [])
        self.assertEqual(overview["aggregators"], 1)
        self.assertEqual(overview["leaves"], 1)

    def test_topology_fallback_overview(self):
        topology = {
            "leaves": [{"ROLE": "Leaf", "HOSTNAME": "l1"}],
            "aggregators": [{"ROLE": "Master Aggregator", "HOSTNAME": "a1"}],
        }
        overview = build_cluster_overview_from_topology(topology, [])
        self.assertEqual(overview["leaves"], 1)
        self.assertEqual(overview["aggregators"], 1)


class TestStdoutLayouts(unittest.TestCase):
    def test_flat_stdout_at_node_root(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_flat_stdout_"))
        node = root / "host-Leaf"
        node.mkdir()
        (node / "free_stdout").write_text("              total        used        free\nMem:       16384000     8192000     8192000")
        text = read_stdout(str(node), "free")
        self.assertIn("Mem:", text)
        self.assertNotEqual(text, "")


class TestClusterTopologyMerge(unittest.TestCase):
    def test_merges_rows_across_memsqlid_keys(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_topo_merge_"))
        node = root / "node-MA"
        node.mkdir()
        (node / "clusterTopology.json").write_text(json.dumps({
            "1": {
                "ShowLeaves": {"rows": [{"Host": "leaf1"}]},
                "ShowAggregators": {"rows": [{"Host": "agg1"}]},
            },
            "2": {
                "ShowLeaves": {"rows": [{"Host": "leaf2"}]},
                "ShowAggregators": {"rows": [{"Host": "agg2"}]},
            },
        }))
        topo = parse_cluster_topology(str(node))
        self.assertEqual(len(topo["leaves"]), 2)
        self.assertEqual(len(topo["aggregators"]), 2)


class TestArchiveFormats(unittest.TestCase):
    def test_case_insensitive_extension_detection(self):
        self.assertEqual(_detect_archive_format("/path/REPORT.ZIP", sniff=False), "zip")
        self.assertEqual(_detect_archive_format("/path/bundle.TAR.GZ", sniff=False), "tar.gz")
        self.assertEqual(_detect_archive_format("/path/data.TGZ", sniff=False), "tar.gz")

    def test_sniffs_gzip_tar_misnamed_as_dot_tar(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_sniff_tar_"))
        report_dir = root / "report"
        node_dir = report_dir / "host-Leaf"
        node_dir.mkdir(parents=True)
        (report_dir / "globalInfo").mkdir()
        (node_dir / "memsqlConfig.json").write_text("{}")

        misnamed = root / "report.tar"
        with tarfile.open(misnamed, "w:gz") as tf:
            tf.add(report_dir, arcname="report")

        self.assertEqual(_detect_archive_format(str(misnamed)), "tar.gz")
        parsed = parse_report_archive_streaming(str(misnamed))
        self.assertEqual(parsed.get("raw_node_count"), 1)

    def test_rejects_debian_package_with_clear_message(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_deb_"))
        deb_as_tar = root / "toolbox.tar"
        deb_as_tar.write_bytes(b"!<arch>\n")
        with self.assertRaisesRegex(ValueError, "Debian package"):
            ensure_supported_archive_format(str(deb_as_tar))

    def test_dot_root_tar_member_allowed(self):
        base = tempfile.mkdtemp(prefix="s2rs_dot_root_")
        resolved = _validate_extract_path(base, ".")
        self.assertEqual(resolved, str(Path(base).resolve()))

    def test_parses_tar_with_dot_root_member(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_dot_tar_"))
        report_dir = root / "report"
        node_dir = report_dir / "host-Leaf"
        node_dir.mkdir(parents=True)
        (report_dir / "globalInfo").mkdir()
        (node_dir / "memsqlConfig.json").write_text("{}")

        tar_path = root / "report.tar.gz"
        with tarfile.open(tar_path, "w:gz") as tf:
            tf.add(report_dir, arcname=".")

        parsed = parse_report_archive_streaming(str(tar_path))
        self.assertEqual(parsed.get("raw_node_count"), 1)

    def test_parses_tar_gz_with_trailing_garbage_bytes(self):
        """sdb-report bundles may append bytes after the gzip EOF; tarfile tolerates it."""
        root = Path(tempfile.mkdtemp(prefix="s2rs_trailing_gz_"))
        report_dir = root / "report"
        node_dir = report_dir / "host-Leaf"
        node_dir.mkdir(parents=True)
        (report_dir / "globalInfo").mkdir()
        (node_dir / "memsqlConfig.json").write_text("{}")

        tar_path = root / "report.tar.gz"
        with tarfile.open(tar_path, "w:gz") as tf:
            tf.add(report_dir, arcname="report")
        with tar_path.open("ab") as fh:
            fh.write(b"TRAILING_GARBAGE_FROM_SDB_REPORT_TOOL")

        parsed = parse_report_archive_streaming(str(tar_path))
        self.assertEqual(parsed.get("raw_node_count"), 1)

    def test_parses_uppercase_zip_extension(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_upper_zip_"))
        report_dir = root / "report"
        node_dir = report_dir / "host-MA"
        node_dir.mkdir(parents=True)
        (report_dir / "globalInfo").mkdir()
        (node_dir / "memsqlConfig.json").write_text("{}")

        zip_path = root / "report.ZIP"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in report_dir.rglob("*"):
                zf.write(p, p.relative_to(report_dir.parent))

        parsed = parse_report_archive_streaming(str(zip_path))
        self.assertEqual(parsed.get("detected_format"), "zip")
        self.assertEqual(parsed.get("raw_node_count"), 1)


class TestParseWarnings(unittest.TestCase):
    def test_warning_when_no_nodes_detected(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_no_nodes_"))
        report = root / "empty"
        report.mkdir()
        (report / "globalInfo").mkdir()
        parsed = parse_report_directory(str(report), "empty")
        self.assertEqual(parsed["raw_node_count"], 0)
        warnings = parsed.get("parse_warnings") or []
        self.assertTrue(any("No node directories" in w for w in warnings))


class TestDeploymentInference(unittest.TestCase):
    def test_reads_ps_from_node_root(self):
        nodes = [{"hostname": "n1", "role": "MA", "ps": [{"cmd": "/usr/bin/kubelet"}]}]
        result = infer_deployment_method(nodes, {})
        self.assertEqual(result["method"], "Kubernetes Operator")


class TestMinimalOverview(unittest.TestCase):
    def test_build_minimal_from_parsed_nodes(self):
        nodes = [
            {"hostname": "ma", "role": "MA", "version": "8.5.0", "metrics": {"memory": {"total_mb": 1000, "used_mb": 500}}},
            {"hostname": "leaf", "role": "LEAF", "metrics": {"memory": {"total_mb": 2000, "used_mb": 1000}}},
        ]
        overview = build_minimal_cluster_overview(nodes)
        self.assertEqual(overview["total_nodes"], 2)
        self.assertEqual(overview["aggregators"], 1)
        self.assertEqual(overview["leaves"], 1)
        self.assertEqual(overview["version"], "8.5.0")

    def test_empty_mv_nodes_host_does_not_match_first_parsed_node(self):
        """Blank MV_NODES host/IP must not suffix-match every parsed hostname.

        ``"leaf-a".endswith("")`` is True in Python, so unguarded enrichment
        copied the first parsed node's OS memory/version onto every blank row
        and inflated cluster totals.
        """
        mv_nodes = [
            {
                "ID": 1,
                "IP_ADDR": "",
                "TYPE": "LEAF",
                "STATE": "online",
                "MAX_MEMORY_MB": 0,
                "MEMORY_USED_MB": 0,
            },
            {
                "ID": 2,
                "Host": "   ",
                "TYPE": "LEAF",
                "STATE": "online",
                "MAX_MEMORY_MB": 0,
                "MEMORY_USED_MB": 0,
            },
            {
                "ID": 3,
                "IP_ADDR": "leaf-known",
                "TYPE": "LEAF",
                "STATE": "online",
                "MAX_MEMORY_MB": 0,
                "MEMORY_USED_MB": 0,
            },
        ]
        parsed_nodes = [
            {
                "hostname": "leaf-a",
                "role": "LEAF",
                "version": "8.9.0",
                "metrics": {"memory": {"total_mb": 16000, "used_mb": 8000}},
            },
            {
                "hostname": "",
                "role": "LEAF",
                "version": "9.9.9",
                "metrics": {"memory": {"total_mb": 99999, "used_mb": 99999}},
            },
            {
                "hostname": "leaf-known",
                "role": "LEAF",
                "version": "8.7.0",
                "metrics": {"memory": {"total_mb": 32000, "used_mb": 1000}},
            },
        ]
        overview = build_cluster_overview(mv_nodes, parsed_nodes)
        blank_rows = [nd for nd in overview["nodes_detail"] if not str(nd.get("ip_addr") or "").strip()]
        self.assertEqual(len(blank_rows), 2)
        for nd in blank_rows:
            self.assertEqual(nd["max_memory_mb"], 0)
            self.assertEqual(nd["memory_used_mb"], 0)
            self.assertEqual(nd.get("version"), "")

        known = next(nd for nd in overview["nodes_detail"] if nd.get("ip_addr") == "leaf-known")
        # Parsed-node memory is OS memory, not SingleStore maximum_memory.
        # It may enrich identity/version, but must not be relabeled as engine memory.
        self.assertEqual(known["max_memory_mb"], 0)
        self.assertEqual(known["memory_used_mb"], 0)
        self.assertEqual(known.get("version"), "8.7.0")
        self.assertEqual(overview["total_memory_mb"], 0)
        self.assertEqual(overview["used_memory_mb"], 0)


class TestDfDashSizeEnrichment(unittest.TestCase):
    def test_parse_directory_survives_df_dash_mount_sizes(self):
        """NFS-style df Size '-' must not abort Cluster Report parsing."""
        root = Path(tempfile.mkdtemp(prefix="s2rs_df_dash_"))
        report = root / "report"
        node = report / "dbn1-LEAF"
        node.mkdir(parents=True)
        (report / "globalInfo").mkdir()
        (node / "informationSchemaMvNodes.json").write_text(json.dumps({
            "rows": [{
                "ID": 1,
                "IP_ADDR": "dbn1",
                "TYPE": "LEAF",
                "STATE": "online",
                "MAX_MEMORY_MB": 0,
                "MEMORY_USED_MB": 0,
                "TOTAL_DATA_DISK_MB": 0,
                "AVAILABLE_DATA_DISK_MB": 0,
                "NUM_CPUS": 1,
                "VERSION": "8.1.0",
            }]
        }))
        (node / "df_stdout").write_text(
            "Filesystem      Size  Used Avail Use% Mounted on\n"
            "/dev/sda1        100G   40G   60G  40% /\n"
            "server:/export     -     -     -    - /mnt/data\n"
        )
        parsed = parse_report_directory(str(report), "df-dash")
        self.assertEqual(parsed["raw_node_count"], 1)
        detail = parsed["cluster_overview"]["nodes_detail"][0]
        self.assertGreater(detail["total_disk_mb"], 0)


def free_stdout(total_mb: int, used_mb: int) -> str:
    available = total_mb - used_mb
    return (
        "              total        used        free      shared  buff/cache   available\n"
        f"Mem:          {total_mb}       {used_mb}         {available}          0           0  {available}\n"
        "Swap:             0           0           0\n"
    )


def write_memory_fixture(report: Path, layout: str) -> Path:
    """Write a Cluster Report directory for one memory-provenance layout.

    ``os_only``: two hosts with ``free`` output and no MV_NODES (host RAM 95% used).
    ``engine_only``: MV_NODES on the MA and no ``free`` output.
    ``colocated``: an MA and a leaf on ``host1`` sharing one host's ``free`` output.
    """
    (report / "globalInfo").mkdir(parents=True)
    if layout == "os_only":
        for dirname in ("host-a-MA", "host-b-LEAF"):
            node = report / dirname
            node.mkdir()
            (node / "free_stdout").write_text(free_stdout(16000, 15200))
        return report
    mv_rows = [
        {"ID": 1, "IP_ADDR": "host1", "PORT": 3306, "TYPE": "MA", "STATE": "online",
         "MAX_MEMORY_MB": 8000, "MEMORY_USED_MB": 7600, "TABLE_MEMORY_USED_MB": 5000},
        {"ID": 2, "IP_ADDR": "host1" if layout == "colocated" else "host2", "PORT": 3307,
         "TYPE": "LEAF", "STATE": "online",
         "MAX_MEMORY_MB": 6000, "MEMORY_USED_MB": 1200, "TABLE_MEMORY_USED_MB": 200},
    ]
    if layout == "engine_only":
        dirs = ("host1-MA", "host2-LEAF")
    elif layout == "colocated":
        dirs = ("host1-MA", "host1-LEAF")
    else:
        raise ValueError(layout)
    for dirname in dirs:
        node = report / dirname
        node.mkdir()
        if dirname.endswith("-MA"):
            (node / "informationSchemaMvNodes.json").write_text(json.dumps({"rows": mv_rows}))
        if layout == "colocated":
            (node / "free_stdout").write_text(free_stdout(16000, 8000))
    return report


PS_HEADER = "USER PID %CPU %MEM VSZ RSS TTY STAT START TIME COMMAND\n"
MAX_MEMORY_DEPLOYMENTS = (
    "self_managed", "self_managed_docker", "self_managed_kubelet", "kubernetes", "helios_hostname", "helios_kube", "docker", "none",
)


def write_max_memory_fixture(report: Path, *, deployment: str) -> Path:
    """Two leaves on 100,000 MB host RAM with unequal maximum_memory.

    ``leaf-1`` (95,000 MB) exceeds the self-managed ceiling; ``leaf-2`` is
    60,000 MB so consistentMaxMemory always fires. ``deployment`` picks the
    evidence written: ``self_managed`` (index.json from ``sdb-report collect``),
    ``self_managed_docker`` (that plus dockerd in ps), ``self_managed_kubelet``
    (that plus kubelet in ps), ``kubernetes``
    (kube-metadata), ``helios_hostname``, ``helios_kube`` (both), ``docker``
    (dockerd in ps), or ``none``.
    """
    if deployment not in MAX_MEMORY_DEPLOYMENTS:
        raise ValueError(deployment)
    (report / "globalInfo").mkdir(parents=True)
    if deployment in ("kubernetes", "helios_kube"):
        (report / "kube-metadata").mkdir()
        (report / "kube-metadata" / "showPods.json").write_text("{}")
    if deployment in ("self_managed", "self_managed_docker", "self_managed_kubelet"):
        (report / "index.json").write_text(json.dumps({
            "hosts": {}, "generatedBy": "collect --host leaf-1 --host leaf-2",
        }))
    prefix = "helios-" if deployment.startswith("helios") else ""
    for name, max_memory in (("leaf-1", "95000"), ("leaf-2", "60000")):
        node = report / f"{prefix}{name}-LEAF"
        node.mkdir()
        (node / "free_stdout").write_text(free_stdout(100000, 20000))
        (node / "showVariables.json").write_text(json.dumps([{"rows": [
            {"Variable_name": "maximum_memory", "Value": max_memory},
        ]}]))
        if deployment in ("docker", "self_managed_docker"):
            (node / "ps_stdout").write_text(
                PS_HEADER + "root 1 0.0 0.1 100 100 ? Ssl 10:00 0:01 /usr/bin/dockerd -H fd://\n"
            )
        if deployment == "self_managed_kubelet":
            (node / "ps_stdout").write_text(
                PS_HEADER + "root 1 0.0 0.1 100 100 ? Ssl 10:00 0:01 /usr/bin/kubelet --config=/etc/k.yaml\n"
            )
    return report


MEMORY_PRESSURE_CHECKERS = {"memoryUtilizationCritical", "memoryUtilizationWarning", "usedClusterCapacity"}


class TestMemoryProvenance(unittest.TestCase):
    def _parse(self, layout: str) -> dict:
        root = Path(tempfile.mkdtemp(prefix=f"s2rs_mem_{layout}_"))
        return parse_report_directory(str(write_memory_fixture(root / "report", layout)), layout)

    def test_os_only_report_leaves_engine_memory_unknown(self):
        parsed = self._parse("os_only")
        co = parsed["cluster_overview"]
        self.assertEqual(co["topology_source"], "node_directories")
        self.assertIsNone(co["memory_source"])
        self.assertIsNone(co["total_memory_mb"])
        self.assertIsNone(co["used_memory_mb"])
        self.assertIsNone(co.get("memory_used_pct"))
        for detail in co["nodes_detail"]:
            self.assertIsNone(detail["max_memory_mb"])
            self.assertIsNone(detail["memory_used_mb"])
            self.assertIsNone(detail["table_memory_used_mb"])
            self.assertIsNone(detail["memory_source"])
        mu = parsed["memory_utilization"]
        row = mu["per_node"]["host-a"]
        self.assertIsNone(row["engine_used_pct"])
        self.assertIsNone(row["engine_max_mb"])
        self.assertIsNone(row["engine_memory_source"])
        self.assertEqual(row["os_used_pct"], 95.0)
        self.assertEqual(row["os_memory_source"], "free")
        self.assertEqual(row["os_memory_scope"], "host")
        self.assertIsNone(mu["cluster_summary"]["avg_engine_used_pct"])
        self.assertEqual(mu["cluster_summary"]["nodes_over_90pct"], 0)
        emitted = {f["checker_id"] for f in parsed["recommendations"]}
        self.assertEqual(set(), emitted & MEMORY_PRESSURE_CHECKERS)

    def test_engine_only_report_labels_mv_nodes_memory(self):
        parsed = self._parse("engine_only")
        co = parsed["cluster_overview"]
        self.assertEqual(co["memory_source"], "MV_NODES")
        self.assertEqual(co["total_memory_mb"], 14000)
        self.assertEqual(co["used_memory_mb"], 8800)
        self.assertEqual({d["memory_source"] for d in co["nodes_detail"]}, {"MV_NODES"})
        row = parsed["memory_utilization"]["per_node"]["host1"]
        self.assertEqual(row["engine_used_pct"], 95.0)
        self.assertEqual(row["engine_memory_source"], "MV_NODES")
        self.assertEqual(row["table_memory_mb"], 5000.0)
        self.assertEqual(row["non_table_memory_mb"], 2600.0)
        self.assertEqual(row["table_memory_source"], "MV_NODES")
        self.assertIsNone(row["os_total_mb"])
        self.assertIsNone(row["os_memory_source"])
        emitted = {f["checker_id"] for f in parsed["recommendations"]}
        self.assertIn("memoryUtilizationCritical", emitted)

    def test_colocated_nodes_share_one_host_ram_total(self):
        parsed = self._parse("colocated")
        mu = parsed["memory_utilization"]
        self.assertEqual(set(mu["per_node"]), {"host1:3306", "host1:3307"})
        self.assertEqual(mu["per_node"]["host1:3306"]["engine_used_pct"], 95.0)
        self.assertEqual(mu["per_node"]["host1:3307"]["engine_used_pct"], 20.0)
        self.assertEqual(mu["cluster_summary"]["total_os_memory_mb"], 16000.0)
        self.assertEqual(mu["cluster_summary"]["total_engine_memory_mb"], 14000.0)
        self.assertEqual(parsed["cluster_overview"]["total_memory_mb"], 14000)

    def test_anonymized_colocated_memory_rows_do_not_keep_hostnames(self):
        cleaned, _manifest = anonymize_report(self._parse("colocated"))
        text = json.dumps(cleaned["memory_utilization"])
        self.assertNotIn("host1", text)
        self.assertEqual(2, len(cleaned["memory_utilization"]["per_node"]))

    def test_topology_without_memory_columns_leaves_engine_memory_unknown(self):
        topology = {
            "aggregators": [{"Host": "ma", "Port": 3306, "Master_Aggregator": 1}],
            "leaves": [{"Host": "leaf", "Port": 3307}],
        }
        parsed_nodes = [{"hostname": "ma", "metrics": {"memory": {"total_mb": 1000, "used_mb": 900}}}]
        overview = build_cluster_overview_from_topology(topology, parsed_nodes)
        self.assertIsNone(overview["memory_source"])
        self.assertIsNone(overview["total_memory_mb"])
        for detail in overview["nodes_detail"]:
            self.assertIsNone(detail["max_memory_mb"])
            self.assertIsNone(detail["memory_used_mb"])

    def test_kubernetes_evidence_is_available_before_scoring(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_mem_k8s_"))
        parsed = parse_report_directory(
            str(write_max_memory_fixture(root / "report", deployment="kubernetes")), "k8s"
        )
        self.assertEqual(parsed["deployment_method"], "Kubernetes Operator")
        emitted = {f["checker_id"] for f in parsed["recommendations"]}
        self.assertNotIn("maxMemorySettings", emitted)

    def test_rows_without_memory_columns_do_not_count_toward_totals(self):
        mv_nodes = [
            {"ID": 1, "IP_ADDR": "ma", "TYPE": "MA", "STATE": "online",
             "MAX_MEMORY_MB": 8000, "MEMORY_USED_MB": 4000},
            {"ID": 2, "IP_ADDR": "leaf-a", "TYPE": "LEAF", "STATE": "online", "MEMORY_USED_MB": 3000},
            {"ID": 3, "IP_ADDR": "leaf-b", "TYPE": "LEAF", "STATE": "online"},
        ]
        overview = build_cluster_overview(mv_nodes, [])
        self.assertEqual("MV_NODES", overview["memory_source"])
        self.assertEqual(8000, overview["total_memory_mb"])
        self.assertEqual(4000, overview["used_memory_mb"])
        self.assertEqual(50.0, overview["memory_used_pct"])
        unpaired = build_cluster_overview(mv_nodes[1:], [])
        self.assertIsNone(unpaired["total_memory_mb"])
        self.assertIsNone(unpaired["used_memory_mb"])
        self.assertNotIn("memory_used_pct", unpaired)

    def test_summary_average_uses_only_rows_with_both_engine_values(self):
        overview = {"nodes_detail": [
            {"ip_addr": "ma", "max_memory_mb": 8000, "memory_used_mb": 4000, "memory_source": "MV_NODES"},
            {"ip_addr": "leaf-a", "max_memory_mb": None, "memory_used_mb": 3000, "memory_source": "MV_NODES"},
            {"ip_addr": "leaf-b", "max_memory_mb": 8000, "memory_used_mb": None, "memory_source": "MV_NODES"},
        ]}
        summary = extract_memory_utilization_trend([], overview)["cluster_summary"]
        self.assertEqual(50.0, summary["avg_engine_used_pct"])
        self.assertEqual(8000.0, summary["total_engine_memory_mb"])
        self.assertEqual(4000.0, summary["total_used_engine_mb"])

    def test_read_time_overview_correction_omits_memory_used_pct_like_fresh_builds(self):
        legacy = {
            "topology_source": "node_directories",
            "total_memory_mb": 16000, "used_memory_mb": 15200, "memory_used_pct": 95.0,
            "nodes_detail": [{"ip_addr": "host-a", "max_memory_mb": 16000, "memory_used_mb": 15200}],
        }
        corrected = resolve_cluster_overview({"cluster_overview": legacy})
        fresh = build_minimal_cluster_overview([{"hostname": "host-a", "role": "MA"}])
        self.assertNotIn("memory_used_pct", corrected)
        self.assertNotIn("memory_used_pct", fresh)
        self.assertEqual(95.0, legacy["memory_used_pct"])

    def test_colliding_host_port_keys_keep_every_engine_row(self):
        overview = {"nodes_detail": [
            {"id": "1", "ip_addr": "host1", "port": 3306, "max_memory_mb": 8000, "memory_used_mb": 4000},
            {"id": "2", "ip_addr": "host1", "port": 3307, "max_memory_mb": 6000, "memory_used_mb": 600},
            {"id": "3", "ip_addr": "host1", "port": 3306, "max_memory_mb": 4000, "memory_used_mb": 3800},
        ]}
        nodes = [{"hostname": "host1", "free": {"total_mb": 16000, "used_mb": 8000}}]
        mu = extract_memory_utilization_trend(nodes, overview)
        per_node = mu["per_node"]
        self.assertEqual({"host1:3306", "host1:3307", "host1:3306#"}, set(per_node))
        self.assertEqual(50.0, per_node["host1:3306"]["engine_used_pct"])
        self.assertEqual(95.0, per_node["host1:3306#"]["engine_used_pct"])
        self.assertEqual({"host1"}, {row["host"] for row in per_node.values()})
        self.assertEqual(16000.0, mu["cluster_summary"]["total_os_memory_mb"])

    def test_saved_memory_without_provenance_is_recomputed_on_read(self):
        host2_free = {"total_mb": 16000, "used_mb": 15200}
        payload = {
            "nodes": [
                {"hostname": "host1", "free": {"total_mb": 16000, "used_mb": 8000}},
                {"hostname": "host2", "free": host2_free, "metrics": {"memory": host2_free}},
            ],
            "cluster_overview": {"topology_source": "mv_nodes", "nodes_detail": [
                {"id": "1", "ip_addr": "host1", "max_memory_mb": 8000, "memory_used_mb": 4000},
            ]},
            "memory_utilization": {
                "per_node": {
                    "host1": {"engine_used_pct": 50.0, "engine_used_mb": 4000.0, "engine_max_mb": 8000.0},
                    "host2": {"engine_used_pct": 95.0, "engine_used_mb": 15200.0, "engine_max_mb": 16000.0},
                },
                "cluster_summary": {"nodes_over_90pct": 1},
            },
        }
        saved = json.dumps(payload, sort_keys=True)
        resolved = resolve_memory_utilization(payload)
        self.assertEqual(saved, json.dumps(payload, sort_keys=True))
        self.assertEqual(50.0, resolved["per_node"]["host1"]["engine_used_pct"])
        self.assertIsNone(resolved["per_node"]["host2"]["engine_used_pct"])
        self.assertEqual(95.0, resolved["per_node"]["host2"]["os_used_pct"])
        self.assertEqual(0, resolved["cluster_summary"]["nodes_over_90pct"])

    def test_saved_memory_with_provenance_is_returned_as_saved(self):
        payload = {
            "nodes": [{"hostname": "host1", "free": {"total_mb": 16000, "used_mb": 8000}}],
            "cluster_overview": {"memory_source": "MV_NODES", "nodes_detail": []},
            "memory_utilization": {
                "per_node": {"host1": {"engine_used_pct": 50.0, "engine_memory_source": "MV_NODES"}},
                "cluster_summary": {"engine_memory_source": "MV_NODES"},
            },
        }
        self.assertIs(payload["memory_utilization"], resolve_memory_utilization(payload))

    def test_self_managed_maximum_memory_is_still_checked_against_host_ram(self):
        root = Path(tempfile.mkdtemp(prefix="s2rs_mem_linux_"))
        parsed = parse_report_directory(
            str(write_max_memory_fixture(root / "report", deployment="self_managed")), "linux"
        )
        self.assertEqual("Linux (sdb-deploy)", parsed["deployment_method"])
        self.assertEqual(["sdb-report:collect"], parsed["deployment_signals"])
        self.assertEqual("assessed", parsed["memory_ceiling_assessment"]["status"])
        emitted = {f["checker_id"] for f in parsed["recommendations"]}
        self.assertIn("maxMemorySettings", emitted)
        self.assertIn("consistentMaxMemory", emitted)


class TestDeploymentMemoryCeiling(unittest.TestCase):
    """Host `free` is the memory capacity only on evidenced self-managed Linux."""

    EXPECTED = {
        "kubernetes": ("Kubernetes Operator", "collector:kube-metadata"),
        "helios_hostname": ("Helios Cloud Portal", "hostname:helios"),
        "helios_kube": ("Helios Cloud Portal", "collector:kube-metadata"),
        "docker": ("Docker Dev Image", "process:docker"),
    }

    def _parse(self, deployment: str) -> dict:
        root = Path(tempfile.mkdtemp(prefix=f"s2rs_deploy_{deployment}_"))
        return parse_report_directory(
            str(write_max_memory_fixture(root / "report", deployment=deployment)), deployment
        )

    def test_container_deployments_leave_the_host_ram_ceiling_unassessed(self):
        for deployment, (method, signal) in self.EXPECTED.items():
            with self.subTest(deployment=deployment):
                parsed = self._parse(deployment)
                self.assertEqual(method, parsed["deployment_method"])
                self.assertIn(signal, parsed["deployment_signals"])
                assessment = parsed["memory_ceiling_assessment"]
                self.assertEqual("not_assessed", assessment["status"])
                self.assertEqual(method, assessment["deployment_method"])
                emitted = {f["checker_id"] for f in parsed["recommendations"]}
                self.assertNotIn("maxMemorySettings", emitted)
                self.assertIn("consistentMaxMemory", emitted)

    def test_self_managed_host_running_docker_keeps_the_ceiling_check(self):
        parsed = self._parse("self_managed_docker")
        self.assertEqual("Linux (sdb-deploy)", parsed["deployment_method"])
        self.assertEqual(["sdb-report:collect"], parsed["deployment_signals"])
        self.assertEqual("assessed", parsed["memory_ceiling_assessment"]["status"])
        emitted = {f["checker_id"] for f in parsed["recommendations"]}
        self.assertIn("maxMemorySettings", emitted)

    def test_collect_evidenced_kubernetes_worker_leaves_the_ceiling_unassessed(self):
        parsed = self._parse("self_managed_kubelet")
        self.assertEqual("Kubernetes Operator", parsed["deployment_method"])
        self.assertEqual(["process:kubelet"], parsed["deployment_signals"])
        self.assertEqual("not_assessed", parsed["memory_ceiling_assessment"]["status"])
        emitted = {f["checker_id"] for f in parsed["recommendations"]}
        self.assertNotIn("maxMemorySettings", emitted)
        self.assertIn("consistentMaxMemory", emitted)

    def test_helios_hostname_with_kube_metadata_keeps_both_signals(self):
        parsed = self._parse("helios_kube")
        self.assertIn("hostname:helios", parsed["deployment_signals"])
        self.assertIn("collector:kube-metadata", parsed["deployment_signals"])

    def test_zero_swap_is_not_assessed_on_kubernetes_or_helios(self):
        for deployment in ("kubernetes", "helios_hostname", "helios_kube", "self_managed_kubelet"):
            with self.subTest(deployment=deployment):
                parsed = self._parse(deployment)
                assessment = parsed["swap_assessment"]
                self.assertEqual("not_assessed", assessment["status"])
                self.assertEqual(parsed["deployment_method"], assessment["deployment_method"])
                self.assertIn("Kubernetes does not support swap", assessment["reason"])
                emitted = {f["checker_id"] for f in parsed["recommendations"]}
                self.assertNotIn("swapEnabled", emitted)

    def test_zero_swap_is_still_flagged_outside_kubernetes(self):
        for deployment in ("self_managed", "docker", "none"):
            with self.subTest(deployment=deployment):
                parsed = self._parse(deployment)
                self.assertEqual("assessed", parsed["swap_assessment"]["status"])
                self.assertIsNone(parsed["swap_assessment"]["reason"])
                emitted = {f["checker_id"] for f in parsed["recommendations"]}
                self.assertIn("swapEnabled", emitted)

    def test_no_deployment_evidence_is_unknown_and_unassessed(self):
        parsed = self._parse("none")
        self.assertEqual("Unknown", parsed["deployment_method"])
        self.assertIsNone(parsed["deployment_confidence"])
        self.assertEqual([], parsed["deployment_signals"])
        assessment = parsed["memory_ceiling_assessment"]
        self.assertEqual("not_assessed", assessment["status"])
        self.assertEqual("Unknown", assessment["deployment_method"])
        emitted = {f["checker_id"] for f in parsed["recommendations"]}
        self.assertNotIn("maxMemorySettings", emitted)
        self.assertIn("consistentMaxMemory", emitted)
        self.assertNotIn("Linux", json.dumps(parsed["recommendations"]))


if __name__ == "__main__":
    unittest.main()
