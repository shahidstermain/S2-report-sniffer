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


if __name__ == "__main__":
    unittest.main()
