"""Collector coverage for a parsed Cluster Report.

A collector is ``available`` when it produced rows, ``captured_empty`` when it
ran and returned an empty result set, ``absent`` when its output is not in the
report, ``unreadable`` when output exists but could not be decoded,
``partial`` when a per-node collector was evaluated on only some nodes, and
``unsupported`` when the output uses a format the parser does not read.
Only ``available`` and ``captured_empty`` are evidence that a check could run.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

AVAILABLE = "available"
CAPTURED_EMPTY = "captured_empty"
ABSENT = "absent"
UNREADABLE = "unreadable"
PARTIAL = "partial"
UNSUPPORTED = "unsupported"
COLLECTOR_STATUSES = (AVAILABLE, CAPTURED_EMPTY, ABSENT, UNREADABLE, PARTIAL, UNSUPPORTED)
EVALUATED_STATUSES = frozenset({AVAILABLE, CAPTURED_EMPTY})

# Captured once per cluster; the best observation on any node counts.
CLUSTER_COLLECTORS = ("mv_nodes", "cluster_status", "processlist", "backup_history", "availability_groups")
# Captured on every node; coverage is only complete when every node was evaluated.
NODE_COLLECTORS = ("show_variables", "tracelogs", "free", "df")

# Best first: a usable observation outranks a failed one, which outranks no output.
_STATUS_RANK = (AVAILABLE, CAPTURED_EMPTY, PARTIAL, UNREADABLE, UNSUPPORTED, ABSENT)


def best_status(*statuses: str) -> str:
    """The most informative of several observations of one collector."""
    present = [s for s in statuses if s in _STATUS_RANK]
    if not present:
        return ABSENT
    return min(present, key=_STATUS_RANK.index)


def _cluster_status(statuses: list[str]) -> str:
    return best_status(*statuses)


def _node_status(statuses: list[str]) -> str:
    if not statuses:
        return ABSENT
    evaluated = [s for s in statuses if s in EVALUATED_STATUSES]
    if len(evaluated) == len(statuses):
        return AVAILABLE if AVAILABLE in evaluated else CAPTURED_EMPTY
    if evaluated:
        return PARTIAL
    return best_status(*statuses)


def build_collector_coverage(node_statuses: list[dict]) -> dict:
    """Combine per-node collector observations into one status per collector."""
    rows = [row for row in node_statuses if isinstance(row, dict)]
    coverage: dict = {}
    for scope, names, combine in (
        ("cluster", CLUSTER_COLLECTORS, _cluster_status),
        ("node", NODE_COLLECTORS, _node_status),
    ):
        for name in names:
            statuses = [row.get(name, ABSENT) for row in rows]
            coverage[name] = {
                "status": combine(statuses),
                "scope": scope,
                "nodes": dict(sorted(Counter(statuses).items())),
            }
    return coverage


UNASSESSED = "unassessed"
ASSESSED = "assessed"
LEGACY_UNKNOWN = "legacy_unknown"
ASSESSMENT_STATUSES = (UNASSESSED, PARTIAL, ASSESSED, LEGACY_UNKNOWN)
# Statuses only a fresh analysis can record; anything else on a saved report is legacy.
RECORDED_ASSESSMENT_STATUSES = frozenset({UNASSESSED, PARTIAL, ASSESSED})

# A full assessment needs these; the same set as server._health_coverage's critical collectors.
REQUIRED_COLLECTORS = ("mv_nodes", "cluster_status", "show_variables", "processlist", "tracelogs")
SCORE_BEARING_SEVERITIES = frozenset({"critical", "warning"})


def has_score_bearing_findings(recommendations: list[dict]) -> bool:
    """Whether any finding lowers the Finding Severity Index (info findings do not)."""
    return any(
        isinstance(rec, dict) and rec.get("severity") in SCORE_BEARING_SEVERITIES
        for rec in recommendations or []
    )


def assess_coverage(coverage: dict, recommendations: list[dict]) -> str:
    """How much of the score-bearing check set had evidence in this report.

    ``assessed`` needs every required collector available or captured empty.
    ``partial`` means some collector was evaluated, or a score-bearing finding
    shows that some check ran, but coverage is incomplete. ``unassessed``
    means neither.
    """
    statuses = {
        name: entry.get("status")
        for name, entry in (coverage if isinstance(coverage, dict) else {}).items()
        if isinstance(entry, dict)
    }
    if all(statuses.get(name) in EVALUATED_STATUSES for name in REQUIRED_COLLECTORS):
        return ASSESSED
    evaluated = EVALUATED_STATUSES | {PARTIAL}
    if any(status in evaluated for status in statuses.values()):
        return PARTIAL
    if has_score_bearing_findings(recommendations):
        return PARTIAL
    return UNASSESSED


def report_assessment_status(report: dict) -> str:
    """Saved assessment status; reports analyzed before it existed are ``legacy_unknown``."""
    status = report.get("assessment_status")
    return status if status in RECORDED_ASSESSMENT_STATUSES else LEGACY_UNKNOWN


SEVERITY_INDEX_BASIS = (
    "The Finding Severity Index is a Sniffer heuristic derived from finding severities, "
    "not an official SingleStore health verdict."
)
LIMITED_TO_OBSERVED = "limited to observed findings"

MAX_PARSE_WARNINGS = 20
MAX_PARSE_WARNING_CHARS = 300
_ABSOLUTE_PATH = re.compile(r"(?<![\w.])(?:/[^\s/\\'\"]+){2,}/?|\b[A-Za-z]:\\[^\s'\"]+")
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]+")

_CAPABILITY_FEATURES = (
    "overview", "charts", "nodes", "storage", "queries", "logs", "log-search", "config", "recommendations",
)


def _bounded(text: Any, limit: int) -> str:
    value = " ".join(_CONTROL_CHARS.sub(" ", str(text)).split())
    return value if len(value) <= limit else value[: limit - 3].rstrip() + "..."


def sanitize_parse_warnings(warnings: Any) -> list[str]:
    """Parse warnings safe to show: no host paths or control characters, bounded in count and length."""
    if not isinstance(warnings, list):
        return []
    cleaned: list[str] = []
    for warning in warnings:
        if not isinstance(warning, str):
            continue
        text = _bounded(_ABSOLUTE_PATH.sub("<path>", _CONTROL_CHARS.sub(" ", warning)), MAX_PARSE_WARNING_CHARS)
        if text and text not in cleaned:
            cleaned.append(text)
        if len(cleaned) >= MAX_PARSE_WARNINGS:
            break
    return cleaned


def sanitize_capabilities(capabilities: Any) -> dict | None:
    """Saved capabilities limited to the known fields; ``None`` when none were recorded."""
    if not isinstance(capabilities, dict) or not capabilities:
        return None
    features = capabilities.get("features")
    features = features if isinstance(features, dict) else {}

    def optional(key: str, limit: int) -> str | None:
        value = capabilities.get(key)
        return _bounded(value, limit) if value not in (None, "") else None

    return {
        "mode": optional("mode", 32),
        "partial": bool(capabilities.get("partial")),
        "engine_version": optional("engine_version", 64),
        "version_support": optional("version_support", 64),
        "features": {
            name: {
                "available": bool(features[name].get("available")),
                "reason": _bounded(features[name].get("reason") or "", 160),
            }
            for name in _CAPABILITY_FEATURES
            if isinstance(features.get(name), dict)
        },
    }


def _saved_collectors(report: dict) -> dict:
    coverage = report.get("collector_coverage")
    if not isinstance(coverage, dict):
        return {}
    collectors = {}
    for name in CLUSTER_COLLECTORS + NODE_COLLECTORS:
        entry = coverage.get(name)
        if not isinstance(entry, dict):
            continue
        nodes = entry.get("nodes") if isinstance(entry.get("nodes"), dict) else {}
        collectors[name] = {
            "status": collector_status(report, name) or ABSENT,
            "scope": "cluster" if name in CLUSTER_COLLECTORS else "node",
            "nodes": {
                status: int(count)
                for status, count in nodes.items()
                if status in COLLECTOR_STATUSES and isinstance(count, int)
            },
        }
    return collectors


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _collection_scope(report: dict) -> str:
    mode = report.get("input_mode")
    if mode == "sparse":
        return "sparse"
    node_dirs = _int(report.get("node_count"))
    if mode is None or node_dirs == 0:
        return "unknown"
    overview = report.get("cluster_overview") if isinstance(report.get("cluster_overview"), dict) else {}
    # One node directory while the topology lists more nodes: a single host was collected.
    if node_dirs == 1 and _int(overview.get("total_nodes")) > 1:
        return "one_host"
    return "ordinary"


def _score_scope(status: str, health_score: Any, missing: list[str] | None) -> tuple[str, str]:
    if status == LEGACY_UNKNOWN:
        return "historical", (
            "Saved by an earlier analysis that did not record collector coverage; "
            "shown as stored and not recomputed. " + SEVERITY_INDEX_BASIS
        )
    if health_score is None:
        if status == UNASSESSED:
            reason = "no collector needed for score-bearing checks was evaluated."
        else:
            reason = "coverage is incomplete and no score-bearing findings were observed."
        return "not_scored", f"Not scored: {reason} " + SEVERITY_INDEX_BASIS
    if status == PARTIAL:
        detail = f" ({', '.join(missing)})" if missing else ""
        return "observed_findings", (
            f"Score {LIMITED_TO_OBSERVED}: required collectors were missing or incomplete{detail}. "
            + SEVERITY_INDEX_BASIS
        )
    return "full", SEVERITY_INDEX_BASIS


def coverage_summary(report: dict, *, health_score: Any, kubernetes: bool | None) -> dict:
    """Coverage block for Overview and Issues; unrecorded facts stay ``None``."""
    status = report_assessment_status(report)
    collectors = _saved_collectors(report) if status != LEGACY_UNKNOWN else {}
    missing = (
        [name for name in REQUIRED_COLLECTORS if collectors.get(name, {}).get("status") not in EVALUATED_STATUSES]
        if status != LEGACY_UNKNOWN
        else None
    )
    privacy = report.get("privacy") if isinstance(report.get("privacy"), dict) else {}
    anonymized = privacy.get("anonymized")
    score_scope, score_note = _score_scope(status, health_score, missing)
    return {
        "assessment_status": status,
        "collectors": collectors,
        "required_collectors": list(REQUIRED_COLLECTORS),
        "missing_required_collectors": missing,
        "scope": {
            "collection": _collection_scope(report),
            "masked": anonymized if isinstance(anonymized, bool) else None,
            "kubernetes": kubernetes,
        },
        "score_scope": score_scope,
        "score_note": score_note,
    }


def score_label(value: Any, assessment_status: str, *, missing: str = "unknown", limited: bool = True) -> str:
    """Export text for a score: never ``None`` or a fabricated 0."""
    if value is None or value == "":
        return "not scored" if assessment_status in (UNASSESSED, PARTIAL) else missing
    if limited and assessment_status == PARTIAL:
        return f"{value} ({LIMITED_TO_OBSERVED})"
    return str(value)


def collector_status(report: dict, name: str) -> str | None:
    """Saved status of one collector, or ``None`` when coverage was not recorded."""
    coverage = report.get("collector_coverage")
    if not isinstance(coverage, dict):
        return None
    entry = coverage.get(name)
    if not isinstance(entry, dict):
        return None
    status = entry.get("status")
    return status if status in COLLECTOR_STATUSES else None
