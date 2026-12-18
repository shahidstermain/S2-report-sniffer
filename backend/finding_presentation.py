"""Copy-on-read corrections for saved findings whose advice or inputs were wrong.

Fresh analyses no longer emit these findings. Reports saved before those changes
still contain them. ``project_saved_findings`` returns a copy that replaces the
legacy replication TLS and audit-retention wording, and labels memory findings
scored against host RAM and host-check findings scored with criteria that no
longer apply. It does not mutate the payload it is given and never changes
scores.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from parsers import (
    SWAP_NOT_SUPPORTED_REASON,
    THP_TOOLBOX_ACCEPTED,
    is_pre_release_version,
    swap_is_assessed,
    thp_selected_value,
)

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

# Before memory provenance, host `free` RAM could land in engine memory fields,
# and on Kubernetes, Helios, and Docker maximum_memory was compared with host RAM.
_MEMORY_PRESSURE_THRESHOLDS = {
    "memoryUtilizationCritical": 90.0,
    "memoryUtilizationWarning": 80.0,
}
_CAPACITY_ID = "usedClusterCapacity"
_MAX_MEMORY_ID = "maxMemorySettings"
_LEGACY_OPERATOR_FORMULA = "formula=max(0.80 × RAM, RAM − 10 GB)"
HOST_MEMORY_NOTE = (
    "this saved finding scored host memory (`free`) as SingleStore engine "
    "memory. The stored score was not recomputed."
)
_CONTAINER_DEPLOYMENT_MARKERS = ("kubernetes", "operator", "helios", "docker")
CONTAINER_HOST_RAM_NOTE = (
    "this saved finding compared the setting with host memory (`free`), which "
    "is not the pod or container memory limit. The stored score was not recomputed."
)
_CORRECTED_NOTE = "corrected on read. The stored score was not recomputed."


def historical_advice_text(finding: dict) -> str:
    """The sentence shown after "Historical advice:" for a projected finding."""
    return str(finding.get("historical_note") or _CORRECTED_NOTE)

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
    reuses the checker ID is left as it is. Memory findings are labelled with
    ``historical_advice`` and ``historical_note`` only when the saved memory
    evidence shows host RAM was scored. Scores are not changed.
    """
    if not isinstance(payload, dict):
        return {}
    projected = dict(payload)
    recommendations = payload.get("recommendations")
    if isinstance(recommendations, list):
        host_memory = _HostMemoryEvidence(payload)
        saved_hosts = _SavedHosts(payload)
        projected["recommendations"] = [
            _label_host_check(host_memory.label(_project_finding(item)), saved_hosts)
            for item in recommendations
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


class _HostMemoryEvidence:
    """Which saved memory values came from host `free` instead of the engine."""

    def __init__(self, payload: dict) -> None:
        overview = _as_dict(payload.get("cluster_overview"))
        memory = _as_dict(payload.get("memory_utilization"))
        summary = _as_dict(memory.get("cluster_summary"))
        # Overviews built from node directories before ``memory_source``
        # existed copied host `free` into every engine field.
        self.minimal_overview = (
            "memory_source" not in overview
            and overview.get("topology_source") == "node_directories"
        )
        self.row_pcts: list[float] = []
        if "engine_memory_source" not in summary:
            for row in _as_dict(memory.get("per_node")).values():
                if isinstance(row, dict) and self._row_from_host(row):
                    pct = _number(row.get("engine_used_pct"))
                    if pct is not None:
                        self.row_pcts.append(pct)
        deployment = str(payload.get("deployment_method") or "").lower()
        # Saved `Linux (sdb-deploy)` may be the old no-evidence default, so only
        # positively detected container deployments are labelled.
        self.container = any(marker in deployment for marker in _CONTAINER_DEPLOYMENT_MARKERS)

    def _row_from_host(self, row: dict) -> bool:
        if "engine_memory_source" in row:
            return False
        used = _number(row.get("engine_used_mb"))
        maximum = _number(row.get("engine_max_mb"))
        if used is None or maximum is None:
            return False
        if self.minimal_overview:
            return True
        return used == _number(row.get("os_used_mb")) and maximum == _number(row.get("os_total_mb"))

    def label(self, finding: Any) -> Any:
        if not isinstance(finding, dict) or finding.get("historical_note"):
            return finding
        note = self._note_for(finding)
        if note is None:
            return finding
        finding["historical_advice"] = True
        finding["historical_note"] = note
        return finding

    def _note_for(self, finding: dict) -> str | None:
        checker_id = str(finding.get("checker_id") or "")
        evidence = str(finding.get("evidence") or "")
        threshold = _MEMORY_PRESSURE_THRESHOLDS.get(checker_id)
        if threshold is not None:
            if any(pct > threshold for pct in self.row_pcts):
                return HOST_MEMORY_NOTE
            return None
        if checker_id == _CAPACITY_ID:
            if self.minimal_overview and evidence.startswith("used="):
                return HOST_MEMORY_NOTE
            return None
        if checker_id == _MAX_MEMORY_ID and "RAM=" in evidence:
            if self.container or _LEGACY_OPERATOR_FORMULA in evidence:
                return CONTAINER_HOST_RAM_NOTE
        return None


_NOT_RECOMPUTED = "The stored score was not recomputed."
_THP_EVIDENCE = re.compile(r"^enabled=(?P<enabled>.*?) defrag=(?P<defrag>.*)$")


def _thp_within_toolbox_criterion(finding: dict, _saved: "_SavedHosts") -> bool:
    match = _THP_EVIDENCE.match(str(finding.get("evidence") or "").strip())
    if not match:
        return False
    values = (thp_selected_value(match["enabled"]), thp_selected_value(match["defrag"]))
    return all(v in THP_TOOLBOX_ACCEPTED for v in values) and "madvise" in values


def _min_free_fixed_floor(finding: dict, _saved: "_SavedHosts") -> bool:
    return "(Recommended: 153600+)" in str(finding.get("evidence") or "") or _exact(
        finding.get("remediation"), "sysctl -w vm.min_free_kbytes=153600"
    )


def _swap_disabled_without_free(finding: dict, saved: "_SavedHosts") -> bool:
    if not str(finding.get("evidence") or "").endswith("has 0 MB swap."):
        return False
    hosts = [h for h in finding.get("nodes") or [] if isinstance(h, str)]
    return bool(hosts) and all(saved.lacks_free_swap(h) for h in hosts)


_COMMITTED_EVIDENCE = re.compile(r"^commit=(?P<pct>[\d.]+)% vm\.overcommit_memory=2$")


def _committed_escalated_by_mode(finding: dict, _saved: "_SavedHosts") -> bool:
    match = _COMMITTED_EVIDENCE.match(str(finding.get("evidence") or "").strip())
    return (
        bool(match)
        and str(finding.get("severity") or "").lower() == "critical"
        and float(match["pct"]) <= 90
    )


def _versions_without_release_tag(evidence: Any) -> bool:
    """Saved evidence lists versions and none carries an rc/beta/preview tag."""
    versions = [v.strip() for v in str(evidence or "").split(",") if v.strip()]
    return bool(versions) and not any(is_pre_release_version(v) for v in versions)


class _SavedHosts:
    """Saved per-node evidence used to recognise findings built from absent data."""

    def __init__(self, payload: dict) -> None:
        self.deployment_method = payload.get("deployment_method")
        self.memory: dict[str, dict] = {}
        nodes = payload.get("nodes")
        for node in nodes if isinstance(nodes, list) else []:
            if isinstance(node, dict) and isinstance(node.get("hostname"), str):
                self.memory[node["hostname"]] = _as_dict(_as_dict(node.get("metrics")).get("memory"))

    def lacks_free_swap(self, host: str) -> bool:
        return host in self.memory and "swap_total_mb" not in self.memory[host]


# (checker ID, legacy-evidence predicate, note) for host checks whose criteria
# changed in D1c. The saved wording stays as stored; only a label is added.
_HOST_CHECK_RULES = (
    (
        "transparentHugepage",
        _thp_within_toolbox_criterion,
        "this saved finding flagged THP set to [madvise], which the Toolbox "
        f"transparentHugepage criterion accepts. {_NOT_RECOMPUTED}",
    ),
    (
        "minFreeKbytes",
        _min_free_fixed_floor,
        "this saved finding compared vm.min_free_kbytes with a fixed 153600 kB "
        "floor instead of the documented 1% of system RAM or 4 GB, whichever "
        f"is smaller. {_NOT_RECOMPUTED}",
    ),
    (
        "swapEnabled",
        lambda _f, saved: not swap_is_assessed(saved.deployment_method),
        f"this saved finding flagged swap on a Kubernetes deployment; {SWAP_NOT_SUPPORTED_REASON}, "
        f"so swap is not assessed there. {_NOT_RECOMPUTED}",
    ),
    (
        "swapEnabled",
        _swap_disabled_without_free,
        "this saved finding reported 0 MB swap for a node with no `free` output; "
        f"swap was not measured. {_NOT_RECOMPUTED}",
    ),
    (
        "maxNicePriority",
        lambda f, _saved: _exact(
            f.get("remediation"),
            "Set kernel.sched_rt_runtime_us to 950000 or configure cgroups properly.",
        ),
        "this saved finding measured kernel.sched_rt_runtime_us, which is not the "
        "nice limit; the documented setting is `memsql - nice -10` in "
        f"/etc/security/limits.conf. {_NOT_RECOMPUTED}",
    ),
    (
        "memoryCommitted",
        _committed_escalated_by_mode,
        "this saved finding was raised to critical because vm.overcommit_memory=2; "
        "the Toolbox memoryCommitted bands put 70-90% committed memory at caution. "
        f"{_NOT_RECOMPUTED}",
    ),
    (
        "sdbHCSecureFilePriv",
        lambda f, _saved: str(f.get("title") or "").startswith("secure_file_priv points at a data path")
        and str(f.get("evidence") or "").upper().startswith("SECURE_FILE_PRIV=NULL "),
        "this saved finding said secure_file_priv points at a data path, but NULL "
        f"means unrestricted (no directory is set). {_NOT_RECOMPUTED}",
    ),
    (
        "sdbHCEncryptedBlockDevice",
        lambda f, _saved: str(f.get("title") or "").startswith("Data devices do not appear encrypted"),
        "this saved finding inferred unencrypted volumes from missing LUKS markers; "
        "cloud-volume and self-encrypting drive encryption cannot be determined "
        f"from lsblk. {_NOT_RECOMPUTED}",
    ),
    (
        "sdbHCNetworkAccess",
        lambda f, _saved: str(f.get("title") or "").startswith("Network access appears unrestricted"),
        "this saved finding inferred network reachability from bind_address; "
        "reachability cannot be determined from a Cluster Report (bind_address "
        f"is covered by sdbHCBindAddress). {_NOT_RECOMPUTED}",
    ),
    (
        "memsqlVersions",
        lambda f, _saved: _exact(
            f.get("remediation"), "Complete rolling upgrade quickly and keep cluster versions aligned."
        ),
        "this saved finding assumed a rolling upgrade; mixed versions alone do not "
        "show that an upgrade is in progress. SingleStore recommends the same "
        f"version on all hosts and nodes. {_NOT_RECOMPUTED}",
    ),
    (
        "versionHashes",
        lambda f, _saved: _versions_without_release_tag(f.get("evidence")),
        "this saved finding matched rc, beta or preview inside a version string "
        f"that has no pre-release tag. {_NOT_RECOMPUTED}",
    ),
)


def _label_host_check(finding: Any, saved: _SavedHosts) -> Any:
    if not isinstance(finding, dict) or finding.get("historical_note"):
        return finding
    checker_id = str(finding.get("checker_id") or "")
    for rule_id, is_legacy, note in _HOST_CHECK_RULES:
        if rule_id == checker_id and is_legacy(finding, saved):
            finding["historical_advice"] = True
            finding["historical_note"] = note
            break
    return finding


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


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
