"""Copy-on-read corrections for saved replication TLS and audit-retention advice.

Fresh analyses no longer emit these findings. Reports saved before that change
still contain the old wording. ``project_saved_findings`` returns a copy with
that wording replaced. It does not mutate the payload it is given.
"""

from __future__ import annotations

import copy
from typing import Any

_TLS_ID = "sdbHCReplicationTlsOnly"
_AUDIT_ID = "sdbHCAuditlogRetentionPeriod"

_TLS_LEGACY_TITLE = "Replication TLS-only not enabled"
_TLS_LEGACY_DESCRIPTION = (
    "Intra-cluster replication should require SSL/TLS (node_replication_ssl_only=ON)."
)
_TLS_LEGACY_REMEDIATION = "SET GLOBAL node_replication_ssl_only=ON;"
_TLS_LEGACY_CRITERION = "node_replication_ssl_only should be ON."

_AUDIT_LEGACY_TITLE = "Audit log retention period is zero"
_AUDIT_LEGACY_DESCRIPTION = "auditlog_retention_period=0 retains no audit history."
_AUDIT_LEGACY_REMEDIATION = (
    "Set auditlog_retention_period to meet organizational retention policy."
)
_AUDIT_LEGACY_CRITERION = (
    "auditlog_retention_period should meet retention policy (not zero)."
)

_TLS_TITLE = "Replication TLS scope applies at node startup"
_TLS_TEXT = (
    "With TLS configured, node_replication_ssl_only=OFF permits TLS on both "
    "intra-cluster and cross-cluster replication links. ON limits TLS to "
    "cross-cluster replication and takes effect at node startup. Configured "
    "scope is not proof that replication traffic is encrypted."
)
_TLS_REMEDIATION = (
    "Do not change node_replication_ssl_only at runtime. With TLS configured, "
    "OFF permits TLS on both intra-cluster and cross-cluster replication links. "
    "ON limits TLS to cross-cluster replication and takes effect at node startup. "
    "Configured scope is not proof that replication traffic is encrypted."
)

_AUDIT_TITLE = "Audit log retention has no time-based expiry"
_AUDIT_TEXT = (
    "auditlog_retention_period=0 means there is no time-based expiry. "
    "A size cap can still apply."
)
_AUDIT_REMEDIATION = (
    "auditlog_retention_period=0 means there is no time-based expiry. "
    "A size cap can still apply. Do not set a retention period without a "
    "stated policy and evidence."
)

REPLICATION_TLS_CRITERION = _TLS_TEXT
AUDIT_RETENTION_CRITERION = _AUDIT_TEXT

_REPLACEMENTS = (
    {
        "checker_id": _TLS_ID,
        "title": _TLS_LEGACY_TITLE,
        "description": _TLS_LEGACY_DESCRIPTION,
        "remediation": _TLS_LEGACY_REMEDIATION,
        "criterion": _TLS_LEGACY_CRITERION,
        "corrected_title": _TLS_TITLE,
        "corrected_description": _TLS_TEXT,
        "corrected_remediation": _TLS_REMEDIATION,
        "corrected_criterion": REPLICATION_TLS_CRITERION,
    },
    {
        "checker_id": _AUDIT_ID,
        "title": _AUDIT_LEGACY_TITLE,
        "description": _AUDIT_LEGACY_DESCRIPTION,
        "remediation": _AUDIT_LEGACY_REMEDIATION,
        "criterion": _AUDIT_LEGACY_CRITERION,
        "corrected_title": _AUDIT_TITLE,
        "corrected_description": _AUDIT_TEXT,
        "corrected_remediation": _AUDIT_REMEDIATION,
        "corrected_criterion": AUDIT_RETENTION_CRITERION,
    },
)


def project_saved_findings(payload: dict) -> dict:
    """Return a copy of ``payload`` with known legacy advice replaced.

    Matching requires the stable checker ID plus the legacy title, description,
    remediation, grounding criterion, or triage action. A corrected finding that
    reuses the checker ID is left as it is. Scores are not changed.
    """
    if not isinstance(payload, dict):
        return {}
    projected = dict(payload)
    recommendations = payload.get("recommendations")
    if isinstance(recommendations, list):
        projected["recommendations"] = [
            _project_finding(item) for item in recommendations
        ]
    clusters = payload.get("incident_clusters")
    if isinstance(clusters, list):
        projected["incident_clusters"] = [_project_cluster(item) for item in clusters]
    triage = payload.get("triage")
    if isinstance(triage, dict):
        projected["triage"] = _project_triage(triage)
    return projected


def _project_triage(triage: dict) -> dict:
    projected = dict(triage)
    clusters = triage.get("incident_clusters")
    if isinstance(clusters, list):
        projected["incident_clusters"] = [_project_cluster(item) for item in clusters]
    return projected


def _project_finding(finding: Any) -> Any:
    if not isinstance(finding, dict):
        return finding
    spec = _matching_spec(finding)
    copied = copy.deepcopy(finding)
    if spec is None:
        return copied
    copied["title"] = spec["corrected_title"]
    copied["description"] = spec["corrected_description"]
    copied["remediation"] = spec["corrected_remediation"]
    grounding = copied.get("grounding")
    if not isinstance(grounding, dict):
        grounding = {}
    else:
        grounding = dict(grounding)
    grounding["criterion"] = spec["corrected_criterion"]
    copied["grounding"] = grounding
    triage = copied.get("triage")
    if not isinstance(triage, dict):
        triage = {}
    else:
        triage = dict(triage)
    triage["recommended_action"] = spec["corrected_remediation"]
    copied["triage"] = triage
    copied["historical_advice"] = True
    return copied


def _project_cluster(cluster: Any) -> Any:
    if not isinstance(cluster, dict):
        return cluster
    copied = copy.deepcopy(cluster)
    spec = _spec_for(str(copied.get("root_cause_checker_id") or ""))
    if spec is None:
        return copied
    if _title_matches(copied.get("root_cause_title"), spec["title"]):
        copied["root_cause_title"] = spec["corrected_title"]
    if _title_matches(copied.get("title"), spec["title"]):
        copied["title"] = spec["corrected_title"]
    if _exact(copied.get("summary"), spec["description"]):
        copied["summary"] = spec["corrected_description"]
    if _exact(copied.get("symptom_summary"), spec["description"]):
        copied["symptom_summary"] = spec["corrected_description"]
    return copied


def _matching_spec(finding: dict) -> dict | None:
    spec = _spec_for(str(finding.get("checker_id") or ""))
    if spec is None:
        return None
    grounding = (
        finding.get("grounding") if isinstance(finding.get("grounding"), dict) else {}
    )
    triage = finding.get("triage") if isinstance(finding.get("triage"), dict) else {}
    if (
        _title_matches(finding.get("title"), spec["title"])
        or _exact(finding.get("description"), spec["description"])
        or _exact(finding.get("remediation"), spec["remediation"])
        or _exact(grounding.get("criterion"), spec["criterion"])
        or _exact(triage.get("recommended_action"), spec["remediation"])
    ):
        return spec
    return None


def _spec_for(checker_id: str) -> dict | None:
    for spec in _REPLACEMENTS:
        if spec["checker_id"] == checker_id:
            return spec
    return None


def _exact(value: Any, expected: str) -> bool:
    return isinstance(value, str) and value.strip() == expected


def _title_matches(value: Any, legacy_title: str) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    if text == legacy_title:
        return True
    prefix = f"{legacy_title} on "
    return text.startswith(prefix) and bool(text[len(prefix) :].strip())
