"""Copy-on-read corrections for saved replication TLS and audit-retention advice."""

import copy
import unittest

from finding_presentation import project_saved_findings
from grounding import get_grounding


TLS_TITLE = "Replication TLS-only not enabled"
TLS_DESCRIPTION = "Intra-cluster replication should require SSL/TLS (node_replication_ssl_only=ON)."
TLS_REMEDIATION = "SET GLOBAL node_replication_ssl_only=ON;"
TLS_CRITERION = "node_replication_ssl_only should be ON."

AUDIT_TITLE = "Audit log retention period is zero"
AUDIT_DESCRIPTION = "auditlog_retention_period=0 retains no audit history."
AUDIT_REMEDIATION = "Set auditlog_retention_period to meet organizational retention policy."
AUDIT_CRITERION = "auditlog_retention_period should meet retention policy (not zero)."


def _legacy_finding(checker_id, title, description, remediation, criterion, finding_id, severity, evidence, risk):
    return {
        "id": finding_id,
        "checker_id": checker_id,
        "severity": severity,
        "category": "Security",
        "title": title,
        "description": description,
        "evidence": evidence,
        "remediation": remediation,
        "risk_score": risk,
        "confidence": 0.85,
        "nodes": ["agg-1"],
        "grounding": {
            "basis": "toolbox-default",
            "source": "https://docs.singlestore.com/db/v9.1/reference/singlestore-tools-reference/sdb-report-commands/check/",
            "criterion": criterion,
        },
        "triage": {
            "impact": "outage-risk",
            "effort": "low",
            "blast_radius": "node",
            "quick_win": False,
            "priority": 1 if severity == "critical" else 2,
            "recommended_action": remediation,
        },
    }


def _legacy_payload():
    return {
        "report_name": "legacy-advice",
        "health_score": 61,
        "health_grade": "D",
        "cluster_risk_score": 39,
        "recommendations": [
            _legacy_finding(
                "sdbHCReplicationTlsOnly",
                TLS_TITLE,
                TLS_DESCRIPTION,
                TLS_REMEDIATION,
                TLS_CRITERION,
                1,
                "critical",
                "node_replication_ssl_only=OFF",
                91,
            ),
            _legacy_finding(
                "sdbHCAuditlogRetentionPeriod",
                AUDIT_TITLE,
                AUDIT_DESCRIPTION,
                AUDIT_REMEDIATION,
                AUDIT_CRITERION,
                2,
                "warning",
                "auditlog_retention_period=0",
                55,
            ),
            {
                "id": 3,
                "checker_id": "diskUsage",
                "severity": "info",
                "title": "Disk usage high",
                "description": "Data disk is above the documented free-space floor.",
                "evidence": "/data 81%",
                "remediation": "Free disk space on /data.",
                "risk_score": 20,
                "grounding": {"basis": "documented", "criterion": "Keep free space above 30%."},
                "triage": {"priority": 3, "recommended_action": "Free disk space on /data."},
            },
        ],
        "incident_clusters": [
            {
                "cluster_id": "INC-001",
                "root_cause_checker_id": "sdbHCReplicationTlsOnly",
                "root_cause_title": TLS_TITLE,
                "summary": TLS_DESCRIPTION,
                "member_ids": [1, 2],
                "max_risk_score": 91,
            }
        ],
    }


def _text(finding):
    grounding = finding.get("grounding") if isinstance(finding.get("grounding"), dict) else {}
    triage = finding.get("triage") if isinstance(finding.get("triage"), dict) else {}
    return "\n".join([
        str(finding.get("title") or ""),
        str(finding.get("description") or ""),
        str(finding.get("remediation") or ""),
        str(grounding.get("criterion") or ""),
        str(triage.get("recommended_action") or ""),
    ])


class ProjectSavedFindingsTests(unittest.TestCase):
    def test_legacy_tls_and_audit_findings_are_corrected_without_mutating_input(self):
        payload = _legacy_payload()
        original = copy.deepcopy(payload)
        projected = project_saved_findings(payload)

        self.assertIsNot(projected, payload)
        self.assertEqual(original, payload)
        self.assertEqual(61, projected["health_score"])
        self.assertEqual("D", projected["health_grade"])
        self.assertEqual(39, projected["cluster_risk_score"])

        by_id = {row["id"]: row for row in projected["recommendations"]}
        tls = by_id[1]
        audit = by_id[2]
        other = by_id[3]

        self.assertEqual("sdbHCReplicationTlsOnly", tls["checker_id"])
        self.assertEqual("critical", tls["severity"])
        self.assertEqual("node_replication_ssl_only=OFF", tls["evidence"])
        self.assertEqual(91, tls["risk_score"])
        self.assertTrue(tls["historical_advice"])
        self.assertEqual("toolbox-default", tls["grounding"]["basis"])
        tls_text = _text(tls)
        self.assertIn("node_replication_ssl_only=OFF", tls_text)
        self.assertIn("intra-cluster", tls_text)
        self.assertIn("cross-cluster", tls_text)
        self.assertIn("node startup", tls_text)
        self.assertNotIn("SET GLOBAL node_replication_ssl_only=ON;", tls_text)
        self.assertNotIn(TLS_TITLE, tls_text)
        self.assertNotIn("should be ON", tls["grounding"]["criterion"])

        self.assertEqual("sdbHCAuditlogRetentionPeriod", audit["checker_id"])
        self.assertEqual("warning", audit["severity"])
        self.assertEqual("auditlog_retention_period=0", audit["evidence"])
        self.assertEqual(55, audit["risk_score"])
        self.assertTrue(audit["historical_advice"])
        audit_text = _text(audit)
        self.assertIn("no time-based expiry", audit_text)
        self.assertIn("size cap", audit_text)
        self.assertNotIn("retains no audit history", audit_text)
        self.assertNotIn("not zero", audit["grounding"]["criterion"])
        self.assertNotIn(AUDIT_REMEDIATION, audit_text)

        self.assertEqual(other, payload["recommendations"][2])
        self.assertNotIn("historical_advice", other)

        cluster = projected["incident_clusters"][0]
        self.assertEqual("INC-001", cluster["cluster_id"])
        self.assertEqual(91, cluster["max_risk_score"])
        self.assertNotEqual(TLS_TITLE, cluster["root_cause_title"])
        self.assertNotEqual(TLS_DESCRIPTION, cluster["summary"])
        self.assertIn("node startup", cluster["root_cause_title"] + " " + cluster["summary"])
        self.assertNotIn("historical_advice", cluster)

        self.assertEqual(
            get_grounding("sdbHCReplicationTlsOnly")["criterion"],
            tls["grounding"]["criterion"],
        )
        self.assertEqual(
            get_grounding("sdbHCAuditlogRetentionPeriod")["criterion"],
            audit["grounding"]["criterion"],
        )

    def test_host_suffixed_legacy_title_still_matches(self):
        payload = {
            "recommendations": [
                _legacy_finding(
                    "sdbHCReplicationTlsOnly",
                    "Replication TLS-only not enabled on agg-1",
                    TLS_DESCRIPTION,
                    TLS_REMEDIATION,
                    TLS_CRITERION,
                    8,
                    "critical",
                    "node_replication_ssl_only=OFF",
                    91,
                )
            ]
        }
        projected = project_saved_findings(payload)
        finding = projected["recommendations"][0]
        self.assertTrue(finding["historical_advice"])
        self.assertNotIn("SET GLOBAL node_replication_ssl_only=ON;", finding["remediation"])
        self.assertEqual(["agg-1"], finding["nodes"])

    def test_criterion_alone_matches_when_wording_was_partially_edited(self):
        payload = {
            "recommendations": [
                _legacy_finding(
                    "sdbHCAuditlogRetentionPeriod",
                    "Custom audit title",
                    "Custom description that is not the legacy sentence.",
                    "Custom remediation.",
                    AUDIT_CRITERION,
                    4,
                    "warning",
                    "auditlog_retention_period=0",
                    55,
                )
            ]
        }
        projected = project_saved_findings(payload)
        finding = projected["recommendations"][0]
        self.assertTrue(finding["historical_advice"])
        self.assertIn("no time-based expiry", finding["description"])
        self.assertEqual("auditlog_retention_period=0", finding["evidence"])

    def test_same_checker_id_with_corrected_wording_is_left_unchanged(self):
        finding = {
            "id": 9,
            "checker_id": "sdbHCReplicationTlsOnly",
            "severity": "info",
            "evidence": "node_replication_ssl_only=OFF",
            "risk_score": 40,
            "title": "Replication TLS scope is configured at startup",
            "description": (
                "With TLS configured, node_replication_ssl_only=OFF permits TLS on both "
                "intra-cluster and cross-cluster replication links. ON limits TLS to "
                "cross-cluster replication and takes effect at node startup."
            ),
            "remediation": "Configured scope is not proof that replication traffic is encrypted.",
            "grounding": {
                "basis": "documented",
                "source": "https://docs.singlestore.com/db/v10/reference/configuration-reference/engine-variables/list-of-engine-variables/",
                "criterion": "OFF permits both scopes; ON applies at node startup.",
            },
            "triage": {"priority": 3, "recommended_action": "No runtime change."},
        }
        payload = {
            "health_score": 80,
            "health_grade": "B",
            "cluster_risk_score": 20,
            "recommendations": [finding],
        }
        projected = project_saved_findings(payload)
        self.assertEqual(finding, projected["recommendations"][0])
        self.assertNotIn("historical_advice", projected["recommendations"][0])
        self.assertEqual(80, projected["health_score"])
        self.assertEqual("B", projected["health_grade"])
        self.assertEqual(20, projected["cluster_risk_score"])

    def test_same_legacy_wording_on_a_different_checker_is_not_rewritten(self):
        finding = _legacy_finding(
            "customChecker",
            TLS_TITLE,
            TLS_DESCRIPTION,
            TLS_REMEDIATION,
            TLS_CRITERION,
            11,
            "warning",
            "kept",
            10,
        )
        projected = project_saved_findings({"recommendations": [finding]})
        self.assertEqual(finding, projected["recommendations"][0])
        self.assertNotIn("historical_advice", projected["recommendations"][0])


def _memory_finding(finding_id, checker_id, severity, evidence, nodes, risk):
    return {
        "id": finding_id,
        "checker_id": checker_id,
        "severity": severity,
        "category": "Memory",
        "title": f"{checker_id} saved title",
        "description": "Saved description.",
        "evidence": evidence,
        "remediation": "Saved remediation.",
        "risk_score": risk,
        "nodes": nodes,
    }


def _legacy_host_memory_payload():
    """Saved before memory provenance: engine fields copied from host `free`."""
    return {
        "health_score": 58,
        "health_grade": "D",
        "cluster_risk_score": 42,
        "deployment_method": "Kubernetes Operator",
        "cluster_overview": {
            "topology_source": "node_directories",
            "total_memory_mb": 32000, "used_memory_mb": 28800, "memory_used_pct": 90.0,
            "nodes_detail": [
                {"ip_addr": "leaf-1", "max_memory_mb": 16000, "memory_used_mb": 15200},
                {"ip_addr": "leaf-2", "max_memory_mb": 16000, "memory_used_mb": 13600},
            ],
        },
        "memory_utilization": {
            "per_node": {
                "leaf-1": {"engine_used_mb": 15200.0, "engine_max_mb": 16000.0, "engine_used_pct": 95.0,
                           "os_used_mb": 15200.0, "os_total_mb": 16000.0, "os_used_pct": 95.0},
                "leaf-2": {"engine_used_mb": 13600.0, "engine_max_mb": 16000.0, "engine_used_pct": 85.0,
                           "os_used_mb": 13600.0, "os_total_mb": 16000.0, "os_used_pct": 85.0},
            },
            "cluster_summary": {"avg_engine_used_pct": 90.0, "nodes_over_90pct": 1, "nodes_over_80pct": 2},
        },
        "recommendations": [
            _memory_finding(1, "memoryUtilizationCritical", "critical",
                            "Nodes: leaf-1: 95.0% (highest=95.0% on leaf-1)", ["leaf-1"], 88),
            _memory_finding(2, "memoryUtilizationWarning", "warning",
                            "highest=95.0% on leaf-1 avg=87.5%", ["leaf-1"], 60),
            _memory_finding(3, "usedClusterCapacity", "warning",
                            "used=27.3 GB total_allocated=31.2 GB (87.5%)", [], 55),
            _memory_finding(4, "maxMemorySettings", "warning",
                            "maximum_memory=14.6 GB RAM=15.6 GB ratio=93.8% ceiling=12.5 GB "
                            "formula=max(0.80 × RAM, RAM − 10 GB) recommended<=12GB",
                            ["leaf-1"], 50),
            _memory_finding(5, "swapUsage", "warning", "swap_used_pct=8.2%", ["leaf-1"], 40),
        ],
    }


class ProjectHostMemoryFindingsTests(unittest.TestCase):
    def test_legacy_host_memory_findings_are_labelled_without_rescoring(self):
        payload = _legacy_host_memory_payload()
        original = copy.deepcopy(payload)
        projected = project_saved_findings(payload)

        self.assertEqual(original, payload)
        self.assertEqual((58, "D", 42), (
            projected["health_score"], projected["health_grade"], projected["cluster_risk_score"]
        ))
        by_id = {row["id"]: row for row in projected["recommendations"]}
        for finding_id in (1, 2, 3, 4):
            saved = original["recommendations"][finding_id - 1]
            row = by_id[finding_id]
            self.assertTrue(row["historical_advice"], row["checker_id"])
            self.assertIn("host memory", row["historical_note"])
            for key in ("id", "checker_id", "severity", "evidence", "risk_score", "title", "nodes"):
                self.assertEqual(saved[key], row[key])
        self.assertIn("pod or container memory limit", by_id[4]["historical_note"])
        self.assertEqual(original["recommendations"][4], by_id[5])
        self.assertNotIn("historical_advice", by_id[5])

    def test_saved_helios_and_docker_ceiling_findings_are_labelled(self):
        for method in ("Helios Cloud Portal", "Docker Dev Image"):
            with self.subTest(method=method):
                payload = _legacy_host_memory_payload()
                payload["deployment_method"] = method
                payload["recommendations"][3]["evidence"] = (
                    "maximum_memory=14.6 GB RAM=15.6 GB ratio=93.8% ceiling=14.2 GB "
                    "formula=max(0.91 × RAM − 1 MB, RAM − 10 GB) recommended<=14GB"
                )
                by_id = {r["id"]: r for r in project_saved_findings(payload)["recommendations"]}
                self.assertTrue(by_id[4]["historical_advice"])
                self.assertIn("pod or container memory limit", by_id[4]["historical_note"])
                self.assertEqual(50, by_id[4]["risk_score"])

    def test_saved_default_linux_ceiling_finding_is_left_as_stored(self):
        payload = _legacy_host_memory_payload()
        payload["deployment_method"] = "Linux (sdb-deploy)"
        payload["recommendations"][3]["evidence"] = (
            "maximum_memory=14.6 GB RAM=15.6 GB ratio=93.8% ceiling=14.2 GB "
            "formula=max(0.91 × RAM − 1 MB, RAM − 10 GB) recommended<=14GB"
        )
        by_id = {r["id"]: r for r in project_saved_findings(payload)["recommendations"]}
        self.assertNotIn("historical_advice", by_id[4])

    def test_projection_is_idempotent(self):
        once = project_saved_findings(_legacy_host_memory_payload())
        self.assertEqual(once, project_saved_findings(once))

    def test_fresh_payload_with_memory_provenance_is_untouched(self):
        payload = _legacy_host_memory_payload()
        payload["deployment_method"] = "Linux (sdb-deploy)"
        payload["cluster_overview"] = {**payload["cluster_overview"], "memory_source": "MV_NODES"}
        payload["memory_utilization"]["cluster_summary"]["engine_memory_source"] = "MV_NODES"
        for row in payload["memory_utilization"]["per_node"].values():
            row["engine_memory_source"] = "MV_NODES"
        payload["recommendations"][3]["evidence"] = (
            "maximum_memory=14.6 GB RAM=15.6 GB ratio=93.8% ceiling=14.2 GB "
            "formula=max(0.91 × RAM − 1 MB, RAM − 10 GB) recommended<=14GB"
        )
        projected = project_saved_findings(payload)
        self.assertEqual(payload["recommendations"], projected["recommendations"])
        for row in projected["recommendations"]:
            self.assertNotIn("historical_advice", row)

    def test_legacy_engine_values_from_mv_nodes_are_not_labelled(self):
        payload = _legacy_host_memory_payload()
        payload["deployment_method"] = "Linux (sdb-deploy)"
        payload["cluster_overview"]["topology_source"] = "mv_nodes"
        payload["recommendations"][3]["evidence"] = (
            "maximum_memory=14.6 GB RAM=15.6 GB ratio=93.8% ceiling=14.2 GB "
            "formula=max(0.91 × RAM − 1 MB, RAM − 10 GB) recommended<=14GB"
        )
        for row in payload["memory_utilization"]["per_node"].values():
            row["os_total_mb"] = 64000.0
            row["os_used_mb"] = 20000.0
        projected = project_saved_findings(payload)
        self.assertEqual(payload["recommendations"], projected["recommendations"])

    def test_legacy_mv_nodes_report_labels_only_rows_that_fell_back_to_host_ram(self):
        payload = _legacy_host_memory_payload()
        payload["cluster_overview"]["topology_source"] = "mv_nodes"
        payload["memory_utilization"]["per_node"]["leaf-1"]["os_total_mb"] = 64000.0
        payload["memory_utilization"]["per_node"]["leaf-1"]["os_used_mb"] = 20000.0
        projected = project_saved_findings(payload)
        by_id = {row["id"]: row for row in projected["recommendations"]}
        self.assertNotIn("historical_advice", by_id[1])
        self.assertTrue(by_id[2]["historical_advice"])
        self.assertNotIn("historical_advice", by_id[3])


def _host_finding(finding_id, checker_id, severity, title, description, evidence, remediation, risk=50):
    return {
        "id": finding_id,
        "checker_id": checker_id,
        "severity": severity,
        "category": "Environment",
        "title": title,
        "description": description,
        "evidence": evidence,
        "remediation": remediation,
        "risk_score": risk,
        "nodes": ["leaf-1"],
        "triage": {"priority": 2, "recommended_action": remediation},
    }


def _host_payload(*findings):
    return {
        "health_score": 72,
        "health_grade": "C",
        "cluster_risk_score": 28,
        "recommendations": list(findings),
    }


class ProjectHostCheckFindingsTests(unittest.TestCase):
    """D1c: saved host-check findings scored with criteria that changed."""

    def _assert_labelled_without_rescoring(self, payload, labelled_ids, phrase):
        original = copy.deepcopy(payload)
        projected = project_saved_findings(payload)
        self.assertEqual(original, payload)
        self.assertEqual((72, "C", 28), (
            projected["health_score"], projected["health_grade"], projected["cluster_risk_score"]
        ))
        by_id = {row["id"]: row for row in projected["recommendations"]}
        for saved in original["recommendations"]:
            row = by_id[saved["id"]]
            for key in ("id", "checker_id", "severity", "title", "description",
                        "evidence", "remediation", "risk_score", "nodes", "triage"):
                self.assertEqual(saved[key], row[key])
            if saved["id"] in labelled_ids:
                self.assertTrue(row["historical_advice"], saved["checker_id"])
                self.assertIn(phrase, row["historical_note"])
                self.assertIn("stored score was not recomputed", row["historical_note"])
            else:
                self.assertNotIn("historical_advice", row)
        self.assertEqual(projected, project_saved_findings(projected))
        return by_id

    def test_saved_thp_finding_on_madvise_is_labelled(self):
        payload = _host_payload(
            _host_finding(
                1, "transparentHugepage", "critical",
                "Transparent Huge Pages enabled on leaf-1",
                "THP causes memory latency jitter and is unsupported for production SingleStore tuning.",
                "enabled=always [madvise] never defrag=always defer defer+madvise [madvise] never",
                "Set enabled and defrag to [never] and persist via rc.local or tuned profile.",
                90,
            ),
            _host_finding(
                2, "transparentHugepage", "critical",
                "Transparent Huge Pages enabled on leaf-2",
                "THP causes memory latency jitter and is unsupported for production SingleStore tuning.",
                "enabled=[always] madvise never defrag=always defer defer+madvise madvise [never]",
                "Set enabled and defrag to [never] and persist via rc.local or tuned profile.",
                90,
            ),
        )
        self._assert_labelled_without_rescoring(payload, {1}, "[madvise]")

    def test_saved_min_free_kbytes_finding_on_fixed_floor_is_labelled(self):
        payload = _host_payload(
            _host_finding(
                1, "minFreeKbytes", "warning",
                "vm.min_free_kbytes is too low",
                "A low min_free_kbytes can cause memory allocation stalls.",
                "Node leaf-1 has 100000 (Recommended: 153600+)",
                "sysctl -w vm.min_free_kbytes=153600",
            ),
            _host_finding(
                2, "minFreeKbytes", "warning",
                "vm.min_free_kbytes is too low",
                "A low min_free_kbytes can cause memory allocation stalls.",
                "vm.min_free_kbytes=80000 recommended_min=83886 (1% of RAM=8192 MB, capped at 4 GB)",
                "sysctl -w vm.min_free_kbytes=83886",
            ),
        )
        self._assert_labelled_without_rescoring(payload, {1}, "1% of system RAM or 4 GB")

    def test_saved_swap_disabled_finding_without_free_output_is_labelled(self):
        def swap_disabled(finding_id, host):
            finding = _host_finding(
                finding_id, "swapEnabled", "warning",
                "Swap is disabled",
                "Having no swap space can lead to random OOM kills if memory is exhausted.",
                f"Node {host} has 0 MB swap.",
                "Configure at least 10% of physical RAM as swap space.",
            )
            finding["nodes"] = [host]
            return finding

        payload = _host_payload(swap_disabled(1, "leaf-1"), swap_disabled(2, "leaf-2"))
        payload["nodes"] = [
            {"hostname": "leaf-1", "metrics": {"memory": {}}},
            {"hostname": "leaf-2", "metrics": {"memory": {"total_mb": 65536, "swap_total_mb": 0}}},
        ]
        self._assert_labelled_without_rescoring(payload, {1}, "no `free` output")

    def test_saved_swap_finding_on_kubernetes_deployment_is_labelled(self):
        def zero_swap(finding_id):
            finding = _host_finding(
                finding_id, "swapEnabled", "warning",
                "Swap is disabled",
                "Having no swap space can lead to random OOM kills if memory is exhausted.",
                "Node leaf-1 has 0 MB swap.",
                "Configure at least 10% of physical RAM as swap space.",
            )
            return finding

        measured = {"hostname": "leaf-1", "metrics": {"memory": {"total_mb": 65536, "swap_total_mb": 0}}}
        for deployment in ("Kubernetes Operator", "Helios Cloud Portal"):
            with self.subTest(deployment=deployment):
                payload = _host_payload(zero_swap(1))
                payload["nodes"] = [measured]
                payload["deployment_method"] = deployment
                self._assert_labelled_without_rescoring(payload, {1}, "Kubernetes does not support swap")
        for deployment in ("Unknown", "Linux (sdb-deploy)", "Docker Dev Image"):
            with self.subTest(deployment=deployment):
                payload = _host_payload(zero_swap(1))
                payload["nodes"] = [measured]
                payload["deployment_method"] = deployment
                self._assert_labelled_without_rescoring(payload, set(), "")

    def test_saved_nice_finding_measured_from_rt_runtime_is_labelled(self):
        legacy = _host_finding(
            1, "maxNicePriority", "warning",
            "maxNicePriority is below recommended",
            "RT scheduler runtime might limit SingleStore background tasks.",
            "Node leaf-1: 900000",
            "Set kernel.sched_rt_runtime_us to 950000 or configure cgroups properly.",
        )
        current = _host_finding(
            2, "maxNicePriority", "warning",
            "memsql nice limit is above -10 on leaf-1",
            "A nice limit above -10 stops memsqld raising the priority of its threads.",
            "memsqld Max nice priority: nice_priority_soft=0 nice_priority_hard=0",
            "Add `memsql - nice -10` to /etc/security/limits.conf and restart memsqld.",
        )
        payload = _host_payload(legacy, current)
        self._assert_labelled_without_rescoring(payload, {1}, "memsql - nice -10")

    def test_saved_committed_memory_escalated_by_overcommit_mode_is_labelled(self):
        def committed(finding_id, severity, evidence):
            return _host_finding(
                finding_id, "memoryCommitted", severity,
                "Committed memory high on leaf-1 (80%)",
                "Elevated committed memory increases allocation-failure and OOM risk.",
                evidence,
                "Reduce memory commitments and set vm.overcommit policy to recommended values.",
            )

        payload = _host_payload(
            committed(1, "critical", "commit=80.0% vm.overcommit_memory=2"),
            committed(2, "critical", "commit=95.0% vm.overcommit_memory=2"),
            committed(3, "warning", "commit=80.0% vm.overcommit_memory=0"),
        )
        self._assert_labelled_without_rescoring(payload, {1}, "70-90%")

    def test_saved_secure_file_priv_null_finding_is_labelled(self):
        def data_path(finding_id, value):
            return _host_finding(
                finding_id, "sdbHCSecureFilePriv", "warning",
                "secure_file_priv points at a data path on agg-1",
                "secure_file_priv must not target SingleStore data directories.",
                f"secure_file_priv={value} datadir=/var/lib/memsql/data",
                "Point secure_file_priv at a dedicated non-data directory (or disable LOAD/SELECT INTO appropriately).",
            )

        payload = _host_payload(data_path(1, "NULL"), data_path(2, "/var/lib/memsql/data"))
        self._assert_labelled_without_rescoring(payload, {1}, "NULL means unrestricted")

    def test_saved_inferred_encryption_and_reachability_findings_are_labelled(self):
        encryption = _host_finding(
            1, "sdbHCEncryptedBlockDevice", "critical",
            "Data devices do not appear encrypted on agg-1",
            "SingleStore data should reside on encrypted block devices (LUKS/dm-crypt).",
            "NAME TYPE\nsda disk",
            "Encrypt data volumes with LUKS (or cloud volume encryption) and remount.",
        )
        reachability = _host_finding(
            2, "sdbHCNetworkAccess", "warning",
            "Network access appears unrestricted on agg-1",
            "Unrestricted bind_address indicates network access is not limited to necessary hosts.",
            "bind_address=0.0.0.0",
            "Restrict bind_address and host firewall rules to required client networks.",
        )
        bind = _host_finding(
            3, "sdbHCBindAddress", "warning",
            "bind_address is unrestricted on agg-1",
            "bind_address listens on all interfaces.",
            "bind_address=0.0.0.0",
            "Set bind_address to the required interface.",
        )
        payload = _host_payload(encryption, reachability, bind)
        self._assert_labelled_without_rescoring(payload, {1, 2}, "cannot be determined")

    def test_saved_version_findings_with_superseded_criteria_are_labelled(self):
        mixed = _host_finding(
            1, "memsqlVersions", "warning",
            "Mixed SingleStore versions across nodes",
            "Version skew can create behavior inconsistencies and upgrade risks.",
            "8.9.3: 2 nodes; 8.9.4: 1 nodes",
            "Complete rolling upgrade quickly and keep cluster versions aligned.",
        )
        substring = _host_finding(
            2, "versionHashes", "warning",
            "Non-GA SingleStore version detected",
            "Preview/RC versions may carry elevated operational risk.",
            "8.9.3-arcade",
            "Use GA builds for production clusters.",
        )
        real_rc = _host_finding(
            3, "versionHashes", "warning",
            "Non-GA SingleStore version detected",
            "Preview/RC versions may carry elevated operational risk.",
            "8.9.0-rc1",
            "Use GA builds for production clusters.",
        )
        by_id = self._assert_labelled_without_rescoring(
            _host_payload(mixed, substring, real_rc), {1, 2}, "this saved finding"
        )
        self.assertIn("in progress", by_id[1]["historical_note"])
        self.assertIn("pre-release tag", by_id[2]["historical_note"])

    def test_saved_version_finding_without_evidence_is_not_labelled(self):
        for evidence in ("", " , "):
            with self.subTest(evidence=evidence):
                empty = _host_finding(
                    1, "versionHashes", "warning",
                    "Non-GA SingleStore version detected",
                    "Preview/RC versions may carry elevated operational risk.",
                    evidence,
                    "Use GA builds for production clusters.",
                )
                self._assert_labelled_without_rescoring(_host_payload(empty), set(), "")


if __name__ == "__main__":
    unittest.main()
