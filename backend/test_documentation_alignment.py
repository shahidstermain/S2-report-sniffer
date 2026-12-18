import unittest
from ipaddress import IPv4Address
from socket import INADDR_ANY
from unittest import mock

from grounding import DOCUMENTED, HEURISTIC, get_grounding
from parsers import build_config_health, generate_recommendations
from superchecker import _CheckerState


def _findings_for(report: dict, method: str) -> list[dict]:
    state = _CheckerState(report)
    getattr(state, method)()
    return state.findings


def _finding_text(findings: list[dict]) -> str:
    parts = []
    for finding in findings:
        grounding = finding.get("grounding") if isinstance(finding.get("grounding"), dict) else {}
        triage = finding.get("triage") if isinstance(finding.get("triage"), dict) else {}
        parts.extend([
            str(finding.get("title") or ""),
            str(finding.get("description") or ""),
            str(finding.get("remediation") or ""),
            str(finding.get("evidence") or ""),
            str(grounding.get("criterion") or ""),
            str(triage.get("recommended_action") or ""),
        ])
    return "\n".join(parts)


class GroundingAlignmentTests(unittest.TestCase):
    def test_operational_thresholds_are_labeled_as_heuristics(self):
        for checker_id in (
            "cgroupMemoryUsage",
            "backupReliability",
            "cpuIowait",
            "diskMountDiscard",
            "diskMountNoatime",
            "memoryUtilizationCritical",
            "partitionCoreRatio",
            "replicationLag",
            "replicationLagDegraded",
            "tcpKeepalive",
            "usedClusterCapacity",
        ):
            with self.subTest(checker_id=checker_id):
                self.assertEqual(HEURISTIC, get_grounding(checker_id)["basis"])

    def test_cpu_governor_is_documented(self):
        grounding = get_grounding("cpuGovernor")
        self.assertEqual(DOCUMENTED, grounding["basis"])
        self.assertIn("performance", grounding["criterion"])

    def test_all_superchecker_checker_ids_are_grounded(self):
        import re
        from pathlib import Path
        from grounding import GROUNDING
        sc_path = Path(__file__).parent / "superchecker.py"
        with open(sc_path) as f:
            sc_code = f.read()
        checker_ids = set(re.findall(r'checker_id=[\"\x27]([a-zA-Z0-9_]+)[\"\x27]', sc_code))
        missing = checker_ids - set(GROUNDING.keys())
        self.assertEqual(set(), missing, f"Ungrounded checker IDs: {missing}")

    def test_documented_maximum_memory_formula_is_exact(self):
        grounding = get_grounding("maxMemorySettings")
        self.assertEqual(DOCUMENTED, grounding["basis"])
        self.assertIn("0.91 * RAM - 1 MB", grounding["criterion"])
        self.assertIn("maximum_table_memory <91%", grounding["criterion"])

    def test_long_running_query_grounding_matches_runtime_bands(self):
        criterion = get_grounding("longRunningQueries")["criterion"]
        self.assertIn(">30s", criterion)
        self.assertIn(">300s", criterion)


class CheckerAlignmentTests(unittest.TestCase):
    def test_query_elapsed_bands_are_30_and_300_seconds(self):
        warning = _findings_for(
            {"query_patterns": {
                "slow_count": 1,
                "runaway_count": 0,
                "max_elapsed_sec": 31,
                "slow_queries": [{"user": "u", "database": "db", "query_text": "select 1"}],
            }},
            "_check_query_patterns",
        )
        critical = _findings_for(
            {"query_patterns": {
                "slow_count": 0,
                "runaway_count": 1,
                "max_elapsed_sec": 301,
                "runaway_queries": [{"user": "u", "database": "db", "query_text": "select 1"}],
            }},
            "_check_query_patterns",
        )
        self.assertEqual("slowQueries", warning[0]["checker_id"])
        self.assertEqual("warning", warning[0]["severity"])
        self.assertEqual("runawayQueries", critical[0]["checker_id"])
        self.assertEqual("critical", critical[0]["severity"])

    def test_disk_latency_uses_documented_10_and_25_ms_bands_for_ssd(self):
        def report(read_ms: float) -> dict:
            return {
                "nodes": [{
                    "hostname": "leaf-1",
                    "metrics": {
                        "disk_latency": [{
                            "device": "nvme0n1",
                            "read_await_ms": read_ms,
                            "write_await_ms": 0,
                            "util_pct": 0,
                            "rota": 0,
                        }]
                    },
                }]
            }

        self.assertEqual([], _findings_for(report(6), "_check_disk_latency"))
        self.assertEqual(
            "warning",
            _findings_for(report(11), "_check_disk_latency")[0]["severity"],
        )
        self.assertEqual(
            "critical",
            _findings_for(report(26), "_check_disk_latency")[0]["severity"],
        )

    def test_posix_data_filesystems_are_not_rejected(self):
        report = {
            "nodes": [{
                "hostname": "leaf-1",
                "metrics": {
                    "mounts": [{
                        "mount": "/data",
                        "fstype": "zfs",
                        "is_data_device": "true",
                    }]
                },
            }]
        }
        findings = _findings_for(report, "_check_numa_ssd_filesystem")
        self.assertFalse(any(f["checker_id"] == "filesystemType" for f in findings))

    def test_volatile_data_filesystem_is_rejected(self):
        report = {
            "nodes": [{
                "hostname": "leaf-1",
                "metrics": {
                    "mounts": [{
                        "mount": "/data",
                        "fstype": "tmpfs",
                        "is_data_device": "true",
                    }]
                },
            }]
        }
        findings = _findings_for(report, "_check_numa_ssd_filesystem")
        self.assertEqual("filesystemType", findings[0]["checker_id"])

    def test_data_and_general_disk_thresholds_are_distinct(self):
        report = {
            "nodes": [{
                "hostname": "leaf-1",
                "metrics": {
                    "disk": [
                        {"mounted_on": "/data", "use_pct": 65, "iuse_pct": 0},
                        {"mounted_on": "/var", "use_pct": 65, "iuse_pct": 0},
                    ]
                },
            }]
        }
        findings = _findings_for(report, "_check_disk_usage_and_inodes")
        disk_findings = [f for f in findings if f["checker_id"] == "diskUsage"]
        self.assertEqual(1, len(disk_findings))
        self.assertIn("/data", disk_findings[0]["evidence"])

    def test_kubernetes_maximum_memory_is_not_compared_to_host_ram(self):
        report = {
            "deployment_method": "Kubernetes Operator",
            "nodes": [{
                "hostname": "leaf-1",
                "show_variables": {"maximum_memory": 99_000, "maximum_table_memory": 95_000},
                "metrics": {"memory": {"total_mb": 100_000}},
            }],
        }
        findings = _findings_for(report, "_check_versions_license_and_max_memory")
        self.assertNotIn("maxMemorySettings", {f["checker_id"] for f in findings})

    def test_kubernetes_host_memory_usage_omits_maximum_memory_ratio(self):
        report = {
            "deployment_method": "Kubernetes Operator",
            "nodes": [{
                "hostname": "leaf-1",
                "show_variables": {"maximum_memory": 95_000},
                "metrics": {"memory": {"total_mb": 100_000, "used_pct": 85.0}},
            }],
        }
        findings = _findings_for(report, "_check_cluster_memory_usage")
        usage = [f for f in findings if f["checker_id"] == "clusterMemoryUsage"]
        self.assertEqual(1, len(usage))
        self.assertEqual("warning", usage[0]["severity"])
        self.assertNotIn("ratio", usage[0]["evidence"])

    def test_kubernetes_reclamation_signal_does_not_use_host_ram(self):
        def report(method):
            return {
                "deployment_method": method,
                "cluster_overhead": {"used_disk_bytes": 100, "unreferenced_blobs_bytes": 90},
                "nodes": [{
                    "hostname": "leaf-1",
                    "show_variables": {"maximum_memory_mb": 95_000},
                    "metrics": {"memory": {"total_mb": 100_000}},
                }],
            }

        self_managed = _findings_for(report("Linux (sdb-deploy)"), "_check_reclamation_stalled")
        kubernetes = _findings_for(report("Kubernetes Operator"), "_check_reclamation_stalled")
        self.assertIn("reclamationStalled", {f["checker_id"] for f in self_managed})
        self.assertNotIn("reclamationStalled", {f["checker_id"] for f in kubernetes})

    def test_host_ram_ceiling_runs_only_on_evidenced_self_managed_linux(self):
        def report(method):
            base = {
                "cluster_overhead": {"used_disk_bytes": 100, "unreferenced_blobs_bytes": 90},
                "nodes": [{
                    "hostname": "leaf-1",
                    "show_variables": {"maximum_memory": 99_000, "maximum_table_memory": 95_000,
                                       "maximum_memory_mb": 95_000},
                    "metrics": {"memory": {"total_mb": 100_000, "used_pct": 85.0}},
                }],
            }
            if method is not None:
                base["deployment_method"] = method
            return base

        def emitted(method):
            findings = []
            for check in ("_check_versions_license_and_max_memory",
                          "_check_cluster_memory_usage", "_check_reclamation_stalled"):
                findings.extend(_findings_for(report(method), check))
            return findings

        linux = emitted("Linux (sdb-deploy)")
        self.assertIn("maxMemorySettings", {f["checker_id"] for f in linux})
        self.assertIn("reclamationStalled", {f["checker_id"] for f in linux})
        for method in ("Helios Cloud Portal", "Docker Dev Image", "Unknown", None):
            with self.subTest(method=method):
                findings = emitted(method)
                ids = {f["checker_id"] for f in findings}
                self.assertNotIn("maxMemorySettings", ids)
                self.assertNotIn("reclamationStalled", ids)
                usage = [f for f in findings if f["checker_id"] == "clusterMemoryUsage"]
                self.assertEqual(1, len(usage))
                self.assertNotIn("ratio", usage[0]["evidence"])

    def test_maximum_table_memory_must_stay_below_91_percent(self):
        report = {
            "deployment_method": "Linux (sdb-deploy)",
            "nodes": [{
                "hostname": "leaf-1",
                "show_variables": {
                    "maximum_memory": 80_000,
                    "maximum_table_memory": 91_000,
                },
                "metrics": {"memory": {"total_mb": 100_000}},
            }],
        }
        findings = _findings_for(report, "_check_versions_license_and_max_memory")
        table_memory = [
            f for f in findings
            if f["checker_id"] == "maxMemorySettings"
            and "maximum_table_memory=" in f["evidence"]
        ]
        self.assertEqual(1, len(table_memory))

    def test_replication_tls_off_with_certificates_emits_no_runtime_set_advice(self):
        findings = _findings_for(
            {"nodes": [{
                "hostname": "agg-1",
                "show_variables_all": {
                    "ssl_cert": "/certs/server-cert.pem",
                    "ssl_key": "/certs/server-key.pem",
                    "node_replication_ssl_only": "OFF",
                },
            }]},
            "_check_security_checklist",
        )
        self.assertNotIn("sdbHCReplicationTlsOnly", {f["checker_id"] for f in findings})
        text = _finding_text(findings)
        self.assertNotIn("SET GLOBAL node_replication_ssl_only", text)

    def test_replication_tls_on_does_not_claim_observed_encryption(self):
        findings = _findings_for(
            {"nodes": [{
                "hostname": "agg-1",
                "show_variables_all": {
                    "ssl_cert": "/certs/server-cert.pem",
                    "ssl_key": "/certs/server-key.pem",
                    "node_replication_ssl_only": "ON",
                },
            }]},
            "_check_security_checklist",
        )
        self.assertNotIn("sdbHCReplicationTlsOnly", {f["checker_id"] for f in findings})
        text = _finding_text(findings).lower()
        self.assertNotIn("set global node_replication_ssl_only=on", text)
        self.assertNotIn("active encryption was observed", text)
        self.assertNotIn("replication traffic is encrypted", text)

    def test_audit_retention_zero_does_not_claim_discarded_history(self):
        findings = _findings_for(
            {"nodes": [{
                "hostname": "agg-1",
                "show_variables_all": {"auditlog_retention_period": "0"},
            }]},
            "_check_security_checklist",
        )
        self.assertNotIn("sdbHCAuditlogRetentionPeriod", {f["checker_id"] for f in findings})
        text = _finding_text(findings).lower()
        self.assertNotIn("retains no audit history", text)
        self.assertNotIn("discarded", text)
        self.assertNotIn("data loss", text)

    def test_audit_and_replication_tls_grounding_matches_documented_meaning(self):
        audit = get_grounding("sdbHCAuditlogRetentionPeriod")
        tls = get_grounding("sdbHCReplicationTlsOnly")
        self.assertEqual(DOCUMENTED, audit["basis"])
        self.assertEqual(DOCUMENTED, tls["basis"])
        self.assertNotIn("not zero", audit["criterion"].lower())
        self.assertIn("no time-based expiry", audit["criterion"])
        self.assertIn("size cap", audit["criterion"])
        self.assertNotIn("should be ON", tls["criterion"])
        self.assertIn("OFF", tls["criterion"])
        self.assertIn("cross-cluster", tls["criterion"])
        self.assertIn("node startup", tls["criterion"])
        self.assertEqual(
            "https://docs.singlestore.com/db/v10/security/audit-logging/configuring-audit-logging/",
            audit["source"],
        )
        self.assertEqual(
            "https://docs.singlestore.com/db/v10/reference/configuration-reference/engine-variables/list-of-engine-variables/",
            tls["source"],
        )

    def test_superchecker_resilience_to_malformed_and_null_inputs(self):
        from superchecker import run_superchecker

        malformed_reports = [
            {},
            {"nodes": None, "cluster_overview": None},
            {"nodes": [None, {}, {"hostname": None, "metrics": None, "show_variables": None, "config": None, "os_checks": None}]},
            {"nodes": [{"metrics": {"memory": None, "disk": None, "cpu": None, "ps": None, "mounts": None}}]},
            {"cluster_overview": {"total_nodes": "bad", "total_memory_mb": "bad", "nodes_detail": [None, {}]}},
        ]
        for rep in malformed_reports:
            with self.subTest(rep=rep):
                # Must execute cleanly without unhandled exception
                findings = run_superchecker(rep)
                self.assertIsInstance(findings, list)


def _thp_node(host: str, enabled: str, defrag: str) -> dict:
    thp = {"enabled": enabled, "defrag": defrag}
    if not defrag:
        del thp["defrag"]
    return {"hostname": host, "os_checks": {"thp": thp}}


class HostCheckAlignmentTests(unittest.TestCase):
    """D1c: host checks follow System Requirements and Recommendations."""

    def test_thp_madvise_is_within_the_toolbox_criterion(self):
        findings = _findings_for(
            {"nodes": [_thp_node(
                "leaf-1",
                "always [madvise] never",
                "always defer defer+madvise [madvise] never",
            )]},
            "_check_preinstall_kernel_memory_network",
        )
        self.assertNotIn("transparentHugepage", {f["checker_id"] for f in findings})

    def test_thp_outside_never_or_madvise_is_flagged(self):
        for enabled, defrag in (
            ("[always] madvise never", "always defer defer+madvise madvise [never]"),
            ("always madvise [never]", "always defer [defer+madvise] madvise never"),
        ):
            with self.subTest(enabled=enabled, defrag=defrag):
                findings = _findings_for(
                    {"nodes": [_thp_node("leaf-1", enabled, defrag)]},
                    "_check_preinstall_kernel_memory_network",
                )
                thp = [f for f in findings if f["checker_id"] == "transparentHugepage"]
                self.assertEqual(1, len(thp))
                self.assertIn("[never]", thp[0]["remediation"])

    def test_thp_with_only_one_readable_setting_is_unknown(self):
        findings = _findings_for(
            {"nodes": [_thp_node("leaf-1", "always madvise [never]", "")]},
            "_check_preinstall_kernel_memory_network",
        )
        self.assertNotIn("transparentHugepage", {f["checker_id"] for f in findings})

    def _min_free_findings(self, min_free_kbytes, memory):
        node = {
            "hostname": "leaf-1",
            "metrics": {"memory": memory, "sys_info": {"vm.min_free_kbytes": min_free_kbytes}},
        }
        return [
            f for f in _findings_for({"nodes": [node]}, "_check_missing_checkers")
            if f["checker_id"] == "minFreeKbytes"
        ]

    def test_min_free_kbytes_floor_is_one_percent_of_small_host_ram(self):
        # 8 GiB host: 1% of RAM is 83886 kB, below the old fixed 153600 kB.
        self.assertEqual([], self._min_free_findings("100000", {"total_mb": 8192}))
        low = self._min_free_findings("80000", {"total_mb": 8192})
        self.assertEqual(1, len(low))
        self.assertIn("recommended_min=83886", low[0]["evidence"])
        self.assertIn("vm.min_free_kbytes=83886", low[0]["remediation"])
        self.assertNotIn("153600", low[0]["evidence"] + low[0]["remediation"])

    def test_min_free_kbytes_floor_caps_at_4_gb_on_large_hosts(self):
        # 512 GiB host: 1% of RAM exceeds 4 GB, so the floor is 4194304 kB.
        low = self._min_free_findings("200000", {"total_mb": 524288})
        self.assertEqual(1, len(low))
        self.assertIn("recommended_min=4194304", low[0]["evidence"])
        self.assertEqual([], self._min_free_findings("4194304", {"total_mb": 524288}))

    def test_min_free_kbytes_is_unassessed_without_host_ram(self):
        self.assertEqual([], self._min_free_findings("1000", {}))

    def test_min_free_kbytes_grounding_states_the_documented_floor(self):
        criterion = get_grounding("minFreeKbytes")["criterion"]
        self.assertIn("1% of system RAM or 4 GB, whichever is smaller", criterion)
        self.assertIn("unassessed", criterion)

    def _swap_enabled_findings(self, memory):
        node = {"hostname": "leaf-1", "metrics": {"memory": memory, "sys_info": {}}}
        return [
            f for f in _findings_for({"nodes": [node]}, "_check_missing_checkers")
            if f["checker_id"] == "swapEnabled"
        ]

    def test_swap_check_is_unassessed_without_free_output(self):
        self.assertEqual([], self._swap_enabled_findings({}))
        self.assertEqual([], self._swap_enabled_findings({"total_mb": 65536}))

    def test_zero_swap_is_still_flagged(self):
        findings = self._swap_enabled_findings({"total_mb": 65536, "swap_total_mb": 0})
        self.assertEqual(1, len(findings))
        self.assertEqual("Swap is disabled", findings[0]["title"])

    def test_swap_below_ten_percent_of_ram_is_flagged(self):
        findings = self._swap_enabled_findings({"total_mb": 65536, "swap_total_mb": 2048})
        self.assertEqual(1, len(findings))
        self.assertIn("10%", findings[0]["title"])
        self.assertIn("swap_total_mb=2048", findings[0]["evidence"])
        self.assertIn("recommended_min_mb=6554", findings[0]["evidence"])

    def test_swap_at_or_above_ten_percent_of_ram_passes(self):
        self.assertEqual([], self._swap_enabled_findings({"total_mb": 65536, "swap_total_mb": 8192}))

    def test_swap_is_not_assessed_on_kubernetes_deployments(self):
        def findings(deployment, swap_mb):
            node = {"hostname": "leaf-1", "metrics": {
                "memory": {"total_mb": 65536, "swap_total_mb": swap_mb}, "sys_info": {},
            }}
            report = {"nodes": [node], "deployment_method": deployment}
            return [
                f for f in _findings_for(report, "_check_missing_checkers")
                if f["checker_id"] == "swapEnabled"
            ]

        for deployment in ("Kubernetes Operator", "Helios Cloud Portal"):
            with self.subTest(deployment=deployment):
                self.assertEqual([], findings(deployment, 0))
                self.assertEqual([], findings(deployment, 2048))
        for deployment in ("Unknown", "Linux (sdb-deploy)", "Docker Dev Image", None):
            with self.subTest(deployment=deployment):
                self.assertEqual(1, len(findings(deployment, 0)))
        criterion = get_grounding("swapEnabled")["criterion"]
        self.assertIn("Kubernetes does not support swap", criterion)
        self.assertIn("not assessed", criterion)

    def test_swap_totals_may_be_floats(self):
        zero = self._swap_enabled_findings({"total_mb": 65536, "swap_total_mb": 0.0})
        self.assertEqual(["Swap is disabled"], [f["title"] for f in zero])
        partial = self._swap_enabled_findings({"total_mb": 65536, "swap_total_mb": "2048.0"})
        self.assertEqual(1, len(partial))
        self.assertIn("swap_total_mb=2048 ", partial[0]["evidence"])
        self.assertEqual([], self._swap_enabled_findings({"total_mb": 65536, "swap_total_mb": "n/a"}))

    def test_committed_memory_falls_back_to_the_numeric_overcommit_mode(self):
        findings = self._committed_findings(80.0, {"vm.overcommit_memory": {"numeric": 2}})
        self.assertIn("vm.overcommit_memory=2", findings[0]["evidence"])

    def test_partial_swap_is_unassessed_without_host_ram(self):
        self.assertEqual([], self._swap_enabled_findings({"swap_total_mb": 2048}))

    def test_fallback_swap_rule_follows_toolbox_bands_and_never_advises_swappiness_zero(self):
        def report(swap_used_pct):
            return {
                "nodes": [{"hostname": "leaf-1", "metrics": {"memory": {
                    "total_mb": 65536, "used_pct": 10,
                    "swap_total_mb": 8192, "swap_used_mb": int(8192 * swap_used_pct / 100),
                    "swap_used_pct": swap_used_pct,
                }}}],
                "cluster_overview": {}, "config_health": {"os_checks": []},
            }

        with mock.patch("superchecker.run_superchecker", side_effect=RuntimeError("boom")):
            within = generate_recommendations(report(3.0))
            caution = generate_recommendations(report(8.0))
            not_recommended = generate_recommendations(report(12.0))
        self.assertFalse([r for r in within if "Swap" in r["title"]])
        caution_swap = [r for r in caution if "Swap" in r["title"]]
        self.assertEqual(["warning"], [r["severity"] for r in caution_swap])
        self.assertEqual(["critical"], [r["severity"] for r in not_recommended if "Swap" in r["title"]])
        text = " ".join(r["remediation"] for r in caution_swap)
        self.assertNotIn("swappiness=0", text)

    def _nice_findings(self, process_limits, sys_info=None):
        node = {
            "hostname": "leaf-1",
            "config": {"process_limits": process_limits},
            "metrics": {"memory": {}, "sys_info": sys_info or {}},
        }
        return [
            f for f in _findings_for({"nodes": [node]}, "_check_missing_checkers")
            if f["checker_id"] == "maxNicePriority"
        ]

    def test_nice_limit_below_minus_ten_is_flagged_from_process_limits(self):
        findings = self._nice_findings({"nice_priority_soft": 0, "nice_priority_hard": 0})
        self.assertEqual(1, len(findings))
        self.assertIn("nice_priority_soft=0", findings[0]["evidence"])
        self.assertIn("nice -10", findings[0]["remediation"])
        self.assertNotIn("sched_rt_runtime_us", findings[0]["remediation"])

    def test_nice_limit_at_minus_ten_or_unlimited_passes(self):
        self.assertEqual([], self._nice_findings({"nice_priority_soft": 30, "nice_priority_hard": 30}))
        self.assertEqual([], self._nice_findings({"nice_priority_soft": "unlimited", "nice_priority_hard": "unlimited"}))

    def test_nice_limit_is_unassessed_without_process_limits(self):
        self.assertEqual([], self._nice_findings({}))

    def test_nice_grounding_explains_the_process_limits_encoding(self):
        criterion = get_grounding("maxNicePriority")["criterion"]
        self.assertIn("memsql - nice -10", criterion)
        self.assertIn("30", criterion)
        self.assertIn("unassessed", criterion)

    def _committed_findings(self, commit_pct, sysctl):
        node = {
            "hostname": "leaf-1",
            "metrics": {"memory_committed": {"commit_pct": commit_pct}},
            "os_checks": {"sysctl": sysctl},
        }
        return [
            f for f in _findings_for({"nodes": [node]}, "_check_swap_faults_committed_memory")
            if f["checker_id"] == "memoryCommitted"
        ]

    def test_committed_memory_severity_follows_toolbox_bands_not_overcommit_mode(self):
        mode_2 = {"vm.overcommit_memory": {"value": "2", "numeric": 2}}
        caution = self._committed_findings(80.0, mode_2)
        self.assertEqual(["warning"], [f["severity"] for f in caution])
        self.assertIn("vm.overcommit_memory=2", caution[0]["evidence"])
        self.assertEqual(["critical"], [f["severity"] for f in self._committed_findings(95.0, mode_2)])

    def test_committed_memory_does_not_invent_an_overcommit_mode(self):
        findings = self._committed_findings(80.0, {})
        self.assertIn("vm.overcommit_memory=unknown", findings[0]["evidence"])

    def test_overcommit_grounding_scopes_ratio_to_mode_two(self):
        criterion = get_grounding("vmOvercommit")["criterion"]
        self.assertIn("overcommit_ratio=99", criterion)
        self.assertIn("only mode 1", criterion)

    def test_bandwidth_checks_describe_documented_units(self):
        node = {"hostname": "leaf-1", "metrics": {"memory": {}, "sys_info": {
            "cpu_memory_bandwidth": "low", "disk_bandwidth": "low",
        }}}
        by_id = {
            f["checker_id"]: f
            for f in _findings_for({"nodes": [node]}, "_check_missing_checkers")
        }
        self.assertIn("4 Gb/s per CPU", by_id["cpuMemoryBandwidth"]["description"])
        self.assertIn("128 ops/s", by_id["diskBandwidth"]["description"])
        self.assertNotIn("MB/s", by_id["diskBandwidth"]["description"])
        self.assertIn("4 Gb/s per CPU", get_grounding("cpuMemoryBandwidth")["criterion"])
        self.assertIn("128", get_grounding("diskBandwidth")["criterion"])

    def test_uncollected_host_signals_raise_no_findings(self):
        node = {"hostname": "leaf-1", "metrics": {"memory": {}, "sys_info": {
            "cpu_memory_bandwidth": None, "disk_bandwidth": None,
            "partitions_start": None, "installed_permissions": None, "cgroup_memory": "unknown",
        }}}
        ids = {f["checker_id"] for f in _findings_for({"nodes": [node]}, "_check_missing_checkers")}
        self.assertFalse(ids & {
            "cpuMemoryBandwidth", "diskBandwidth", "partitionsConsistency",
            "installedPermissions", "cgroupDisabled",
        })

    def _secure_file_priv_findings(self, variables):
        node = {"hostname": "agg-1", "show_variables_all": variables, "metrics": {}}
        return [
            f for f in _findings_for({"nodes": [node]}, "_check_security_checklist")
            if f["checker_id"] == "sdbHCSecureFilePriv"
        ]

    def test_restricted_local_file_access_takes_precedence_over_secure_file_priv(self):
        for alias in ("ON", "1", "on"):
            with self.subTest(alias=alias):
                self.assertEqual([], self._secure_file_priv_findings({
                    "local_file_system_access_restricted": alias,
                    "secure_file_priv": "",
                    "datadir": "/var/lib/memsql/data",
                }))

    def test_secure_file_priv_is_evaluated_when_restriction_is_off(self):
        for alias in ("OFF", "0"):
            with self.subTest(alias=alias):
                findings = self._secure_file_priv_findings({
                    "local_file_system_access_restricted": alias,
                    "secure_file_priv": "/var/lib/memsql/data",
                    "datadir": "/var/lib/memsql/data",
                })
                self.assertEqual(["secure_file_priv points at a data path on agg-1"], [f["title"] for f in findings])

    def test_null_secure_file_priv_is_reported_as_unrestricted(self):
        findings = self._secure_file_priv_findings({
            "secure_file_priv": "NULL", "datadir": "/var/lib/memsql/data",
        })
        self.assertEqual(["secure_file_priv is unrestricted on agg-1"], [f["title"] for f in findings])

    def test_secure_file_priv_grounding_states_local_file_access_precedence(self):
        g = get_grounding("sdbHCSecureFilePriv")
        self.assertIn("local_file_system_access_restricted", g["criterion"])
        self.assertIn("NULL", g["criterion"])

    def test_volume_encryption_and_reachability_are_not_inferred(self):
        node = {
            "hostname": "agg-1",
            "show_variables_all": {"bind_address": str(IPv4Address(INADDR_ANY))},
            "metrics": {},
            "encrypted_block_devices": {"encrypted": False, "evidence": "NAME TYPE\nsda disk"},
        }
        ids = {f["checker_id"] for f in _findings_for({"nodes": [node]}, "_check_security_checklist")}
        self.assertIn("sdbHCBindAddress", ids)
        self.assertNotIn("sdbHCNetworkAccess", ids)
        self.assertNotIn("sdbHCEncryptedBlockDevice", ids)
        self.assertIn("not assessed", get_grounding("sdbHCNetworkAccess")["criterion"])
        self.assertIn("not assessed", get_grounding("sdbHCEncryptedBlockDevice")["criterion"])

    def _version_findings(self, *versions):
        report = {"cluster_overview": {"nodes_detail": [
            {"version": v, "ip_addr": f"10.0.0.{i}"} for i, v in enumerate(versions)
        ]}}
        return _findings_for(report, "_check_versions_license_and_max_memory")

    def test_mixed_versions_are_observed_without_inferring_an_upgrade(self):
        findings = [f for f in self._version_findings("8.9.3", "8.9.4") if f["checker_id"] == "memsqlVersions"]
        self.assertEqual(1, len(findings))
        text = _finding_text(findings).lower()
        self.assertIn("same version", text)
        self.assertNotIn("rolling upgrade", text)
        self.assertNotIn("in-progress", text)
        g = get_grounding("memsqlVersions")
        self.assertIn("same version of SingleStore across all hosts and nodes", g["criterion"])
        self.assertIn("sdb-report-commands/check", g["source"])

    def test_non_ga_detection_matches_release_tokens_only(self):
        def flagged(version):
            return [f for f in self._version_findings(version) if f["checker_id"] == "versionHashes"]

        for version in ("8.9.0-rc1", "8.5.10-rc1", "9.0.1rc2", "9.0.0-beta", "8.5.2-preview", "9.1.0 RC2"):
            with self.subTest(version=version):
                self.assertEqual(1, len(flagged(version)))
        # Build hashes are hex, so they cannot contain an r, t, p or v token.
        for version in ("8.9.3", "9.0.51", "8.9.3-0f3b2c1a", "8.9.3-arcade"):
            with self.subTest(version=version):
                self.assertEqual([], flagged(version))

    def test_version_grounding_keeps_ga_status_apart_from_eol_and_upgrade_eligibility(self):
        g = get_grounding("versionHashes")
        self.assertIn("General Availability", g["criterion"])
        self.assertIn("not vendor EOL or upgrade eligibility", g["criterion"])
        self.assertIn("sdb-report-commands/check", g["source"])

    def test_fallback_mixed_version_rule_does_not_assume_an_upgrade(self):
        report = {
            "nodes": [], "config_health": {"os_checks": []},
            "cluster_overview": {"nodes_detail": [{"version": "8.9.3"}, {"version": "8.9.4"}]},
        }
        with mock.patch("superchecker.run_superchecker", side_effect=RuntimeError("boom")):
            recs = generate_recommendations(report)
        mixed = [r for r in recs if r["title"] == "Mixed node versions detected"]
        self.assertEqual(1, len(mixed))
        text = f"{mixed[0]['description']} {mixed[0]['remediation']}".lower()
        self.assertNotIn("in-progress upgrade", text)
        self.assertNotIn("1 hour", text)
        self.assertNotIn("/v9.0/", mixed[0]["doc_link"])

    def test_host_check_sources_use_current_doc_urls(self):
        self.assertEqual(
            "https://docs.singlestore.com/db/v10/reference/configuration-reference/"
            "cluster-configuration/system-requirements-and-recommendations/",
            get_grounding("transparentHugepage")["source"],
        )
        self.assertEqual(
            "https://docs.singlestore.com/db/v10/reference/singlestore-tools-reference/"
            "sdb-report-commands/check/",
            get_grounding("memsqlVersions")["source"],
        )

    def test_nofile_links_avoid_the_retired_v9_system_requirements_page(self):
        node = {"hostname": "leaf-1", "config": {"process_limits": {"open_files_soft": 1024}}}
        report = {"nodes": [node], "cluster_overview": {}}
        health = build_config_health(report["nodes"])
        nofile = [c for c in health["os_checks"] if c["name"] == "Open Files Limit (nofile)"]
        self.assertEqual(get_grounding("maxOpenFiles")["source"], nofile[0]["doc_link"])
        report["config_health"] = health
        with mock.patch("superchecker.run_superchecker", side_effect=RuntimeError("boom")):
            recs = generate_recommendations(report)
        rule = [r for r in recs if r["title"] == "Open files limit (nofile) too low"]
        self.assertEqual(get_grounding("maxOpenFiles")["source"], rule[0]["doc_link"])
        self.assertIn("nofile 1024000", rule[0]["remediation"])
        self.assertNotIn("1000000", rule[0]["remediation"])
        self.assertIn("1024000", get_grounding("maxOpenFiles")["criterion"])

    def test_thp_grounding_separates_recommendation_from_toolbox_criterion(self):
        criterion = get_grounding("transparentHugepage")["criterion"]
        self.assertIn("[never] or [madvise]", criterion)
        self.assertIn("recommends disabling THP", criterion)


if __name__ == "__main__":
    unittest.main()
