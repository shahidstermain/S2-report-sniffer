"""Collector coverage for a parsed Cluster Report.

A collector is ``available`` when it produced rows, ``captured_empty`` when it
ran and returned an empty result set, ``absent`` when its output is not in the
report, ``unreadable`` when output exists but could not be decoded,
``partial`` when a per-node collector was evaluated on only some nodes, and
``unsupported`` when the output uses a format the parser does not read.
Only ``available`` and ``captured_empty`` are evidence that a check could run.
"""

from __future__ import annotations

from collections import Counter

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
