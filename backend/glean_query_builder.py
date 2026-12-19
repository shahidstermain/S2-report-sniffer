"""Anonymized fingerprints and schema-driven arguments for local Glean MCP.

The outbound query is built only from fields the live ``search`` inputSchema
declares. No inline operators (such as ``app:`` or ``updated:``) are invented.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
from typing import Any

_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
_CHECKER_RE = re.compile(r"[^A-Za-z0-9_.-]")
_CASE_ID_RE = re.compile(r"^[0-9]{1,10}$")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5}|/\d{1,2})?\b")
_IPV6_RE = re.compile(
    r"(?:\[[0-9a-fA-F:]{2,}\](?::\d{1,5})?"
    r"|(?<![A-Za-z0-9_])(?:[0-9a-fA-F]{1,4}:){3,7}[0-9a-fA-F]{1,4}(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_])(?:[0-9a-fA-F]{1,4}:){1,6}:[0-9a-fA-F:]{0,20}(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_])::(?:[0-9a-fA-F]{1,4}(?::[0-9a-fA-F]{1,4})*)?(?![A-Za-z0-9_]))"
)
_UNIX_PATH_RE = re.compile(r"(?:^|(?<=[\s(\"'=]))/(?:[A-Za-z0-9._-]+/)*[A-Za-z0-9._-]+")
_FQDN_RE = re.compile(r"\b(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,24}(?::\d{1,5})?\b")
_NODE_HOST_RE = re.compile(
    r"\b(?:ip-\d+-\d+-\d+-\d+"
    r"|[a-zA-Z][a-zA-Z0-9]*(?:-[a-zA-Z0-9]+)*-\d{2,}"
    r"|(?:leaf|node|host|agg|ma|ca|db|prod|stg|staging|dev)-[a-zA-Z0-9-]*\d+)\b",
    re.IGNORECASE,
)
_QUERY_FIELDS = ("query", "q", "text", "prompt", "keywords")
_BLOCKED_FIELDS = frozenset({"before", "url", "command", "token", "authorization", "args"})
_ALLOWED_APPS = frozenset({"zendesk", "slack"})
_APP_RECENCY_DAYS: dict[str, int] = {"zendesk": 90, "slack": 30}
_MAX_NUM_RESULTS = 8
_USER_GOAL = (
    "Find Zendesk cases and Slack threads that match these SingleStore Cluster Report "
    "findings. Prefer the same failure mode, version, and symptoms. Skip unrelated tickets."
)
_SEVERITY_RANK = {"critical": 0, "warning": 1, "info": 2}
_MAX_FINDINGS = 5
_SENSITIVE_STRING_KEYS = frozenset(
    {
        "sample",
        "sql",
        "query",
        "query_text",
        "path",
        "filepath",
        "filename",
        "source_path",
        "evidence",
        "message",
    }
)


class CaseIdError(ValueError):
    """Raised when a case id is not 1-10 digits after an optional leading #."""


def normalize_case_id(value: object) -> str | None:
    """Strip one leading ``#`` and require 1-10 digits. Empty means no case id."""
    if value is None:
        return None
    text = str(value).strip()
    if text == "":
        return None
    if text.startswith("#"):
        text = text[1:]
    if not text.isascii() or _CASE_ID_RE.fullmatch(text) is None:
        raise CaseIdError("Case id must be 1 to 10 digits")
    return text


def _add_secret(found: set[str], value: object) -> None:
    if isinstance(value, str):
        text = value.strip()
        if len(text) >= 4:
            found.add(text)


def _iter_rows(value: object) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, dict) and isinstance(value.get("rows"), list):
        return value["rows"]
    return []


def _collect_sensitive(report: dict[str, Any]) -> set[str]:
    """Hostnames, database names, report names, SQL, paths, and samples."""
    found: set[str] = set()
    _add_secret(found, report.get("report_name"))
    _add_secret(found, report.get("filename"))
    _add_secret(found, report.get("source_path"))
    overview = report.get("cluster_overview") if isinstance(report.get("cluster_overview"), dict) else {}
    for node in [*_iter_rows(report.get("nodes")), *_iter_rows(overview.get("nodes_detail"))]:
        if isinstance(node, dict):
            for key in ("hostname", "host", "host_ip", "name", "node_name", "node_id", "ip", "path"):
                _add_secret(found, node.get(key))
        else:
            _add_secret(found, node)
    for key in ("databases", "database_disk_usage"):
        for row in _iter_rows(report.get(key)):
            if isinstance(row, dict):
                for field in ("name", "database", "database_name", "db"):
                    _add_secret(found, row.get(field))
            else:
                _add_secret(found, row)

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in _SENSITIVE_STRING_KEYS and isinstance(value, str):
                    _add_secret(found, value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(report)
    return found


def _scrub(text: str, sensitive: set[str]) -> str:
    cleaned = text
    for secret in sorted(sensitive, key=len, reverse=True):
        if secret and secret in cleaned:
            cleaned = cleaned.replace(secret, " ")
    for pattern in (_UNIX_PATH_RE, _IPV6_RE, _IPV4_RE, _FQDN_RE, _NODE_HOST_RE):
        cleaned = pattern.sub(" ", cleaned)
    return " ".join(cleaned.split())


def _engine_version(report: dict[str, Any]) -> str:
    overview = report.get("cluster_overview") if isinstance(report.get("cluster_overview"), dict) else {}
    raw = overview.get("version") or report.get("version") or ""
    if not raw:
        for node in report.get("nodes") or []:
            if isinstance(node, dict) and node.get("version"):
                raw = str(node.get("version"))
                break
    match = _VERSION_RE.search(str(raw))
    if match is None:
        return ""
    return ".".join(match.groups())


def build_fingerprint(report: dict[str, Any], *, mode: str | None = None) -> dict[str, Any]:
    """Version, checker ids, and pattern category/title. ``mode`` is ignored.

    A raw-mode request still produces this anonymized fingerprint. Hostnames,
    database names, report names, SQL, paths, and samples are not copied.
    """
    del mode
    sensitive = _collect_sensitive(report if isinstance(report, dict) else {})
    source = report if isinstance(report, dict) else {}
    version = _scrub(_engine_version(source), sensitive)
    if _VERSION_RE.fullmatch(version) is None:
        version = ""

    checker_ids: list[str] = []
    seen_ids: set[str] = set()
    for row in source.get("recommendations") or []:
        if not isinstance(row, dict):
            continue
        checker = _CHECKER_RE.sub("", str(row.get("checker_id") or ""))[:80]
        if not checker or checker in seen_ids or checker in sensitive:
            continue
        seen_ids.add(checker)
        checker_ids.append(checker)
    checker_ids.sort()

    findings: list[dict[str, str]] = []
    seen_findings: set[str] = set()
    ranked: list[tuple[int, str, str]] = []
    for row in source.get("recommendations") or []:
        if not isinstance(row, dict):
            continue
        severity = str(row.get("severity") or "info").strip().lower()
        title = _scrub(str(row.get("title") or ""), sensitive)
        if len(title) < 12 or title in seen_findings or title in sensitive:
            continue
        seen_findings.add(title)
        ranked.append((_SEVERITY_RANK.get(severity, 3), title, severity if severity in _SEVERITY_RANK else "info"))
    ranked.sort(key=lambda item: (item[0], item[1]))
    for _, title, severity in ranked[:_MAX_FINDINGS]:
        findings.append({"title": title[:160], "severity": severity})
    for row in source.get("detected_log_patterns") or []:
        if len(findings) >= _MAX_FINDINGS or not isinstance(row, dict):
            continue
        title = _scrub(str(row.get("title") or ""), sensitive)
        if len(title) < 12 or title in seen_findings or title in sensitive:
            continue
        seen_findings.add(title)
        findings.append({"title": title[:160], "severity": "observed"})

    patterns: list[dict[str, str]] = []
    seen_patterns: set[tuple[str, str]] = set()
    for row in source.get("detected_log_patterns") or []:
        if not isinstance(row, dict):
            continue
        category = _scrub(str(row.get("category") or ""), sensitive)[:80]
        title = _scrub(str(row.get("title") or ""), sensitive)[:160]
        if not category and not title:
            continue
        key = (category, title)
        if key in seen_patterns:
            continue
        seen_patterns.add(key)
        patterns.append({"category": category, "title": title})

    return {
        "version": version,
        "checker_ids": checker_ids,
        "patterns": patterns,
        "findings": findings,
    }


def fingerprint_hash(fingerprint: dict[str, Any]) -> str:
    payload = json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _is_string_schema(spec: object) -> bool:
    if not isinstance(spec, dict):
        return False
    kind = spec.get("type")
    if kind == "string":
        return True
    return isinstance(kind, list) and "string" in kind


def _is_int_schema(spec: object) -> bool:
    if not isinstance(spec, dict):
        return False
    kind = spec.get("type")
    if kind in ("integer", "number"):
        return True
    return isinstance(kind, list) and any(item in ("integer", "number") for item in kind)


def _is_bool_schema(spec: object) -> bool:
    if not isinstance(spec, dict):
        return False
    kind = spec.get("type")
    if kind == "boolean":
        return True
    return isinstance(kind, list) and "boolean" in kind


def _safe_phrase(value: object) -> str:
    text = str(value or "").strip()
    if not text or "app:" in text or "updated:" in text:
        return ""
    return text


def _keyword_text(fingerprint: dict[str, Any], case_id: str | None) -> str:
    """Version plus the report's top finding phrases, not a dump of every signal."""
    parts: list[str] = []
    version = _safe_phrase(fingerprint.get("version"))
    if version:
        parts.append(version)
    for finding in (fingerprint.get("findings") or [])[:3]:
        if isinstance(finding, dict):
            title = _safe_phrase(finding.get("title"))
            if title and title not in parts:
                parts.append(title)
    for pattern in (fingerprint.get("patterns") or [])[:3]:
        if isinstance(pattern, dict):
            title = _safe_phrase(pattern.get("title"))
            if title and title not in parts and len(parts) < 6:
                parts.append(title)
    case = _safe_phrase(case_id)
    if case:
        parts.append(case)
    if not parts:
        for checker in (fingerprint.get("checker_ids") or [])[:5]:
            text = _safe_phrase(checker)
            if text:
                parts.append(text)
    return " ".join(parts)[:500]


def _map_structured(properties: dict[str, Any], fingerprint: dict[str, Any], case_id: str | None) -> dict[str, Any]:
    """Fill declared filter fields with fingerprint values. Never invent operators."""
    mapped: dict[str, Any] = {}
    version = str(fingerprint.get("version") or "")
    if "version" in properties and _is_string_schema(properties.get("version")) and version:
        mapped["version"] = version
    if "case_id" in properties and _is_string_schema(properties.get("case_id")) and case_id:
        mapped["case_id"] = case_id
    titles = [
        str(pattern.get("title"))
        for pattern in fingerprint.get("patterns") or []
        if isinstance(pattern, dict) and pattern.get("title")
    ]
    titles_schema = properties.get("titles")
    if titles and isinstance(titles_schema, dict):
        mapped["titles"] = titles
    for blocked in _BLOCKED_FIELDS:
        mapped.pop(blocked, None)
    return mapped


def build_tool_arguments(
    input_schema: dict[str, Any] | None,
    fingerprint: dict[str, Any],
    case_id: str | None,
    *,
    app: str | None = None,
    num_results: int = _MAX_NUM_RESULTS,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Map the fingerprint onto the live search inputSchema and nothing else."""
    schema = input_schema if isinstance(input_schema, dict) else {}
    properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    arguments: dict[str, Any] = {}
    keywords = _keyword_text(fingerprint, case_id)
    if keywords:
        for name in _QUERY_FIELDS:
            if name in properties and name not in _BLOCKED_FIELDS and _is_string_schema(properties.get(name)):
                arguments[name] = keywords
                break
    if "_user_goal" in properties and _is_string_schema(properties.get("_user_goal")):
        arguments["_user_goal"] = _USER_GOAL
    normalized_app = (app or "").strip().lower()
    if normalized_app in _ALLOWED_APPS:
        if "app" in properties and _is_string_schema(properties.get("app")):
            arguments["app"] = normalized_app
        moment = now or datetime.now(timezone.utc)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        days = _APP_RECENCY_DAYS[normalized_app]
        cutoff = (moment - timedelta(days=days)).strftime("%Y-%m-%d")
        if "after" in properties and _is_string_schema(properties.get("after")):
            arguments["after"] = cutoff
        elif "updated" in properties and _is_string_schema(properties.get("updated")):
            arguments["updated"] = "past_month" if days <= 30 else cutoff
    if "num_results" in properties and _is_int_schema(properties.get("num_results")):
        capped = max(1, min(int(num_results), _MAX_NUM_RESULTS))
        arguments["num_results"] = capped
    if "sort_by_recency" in properties and _is_bool_schema(properties.get("sort_by_recency")):
        arguments["sort_by_recency"] = True
    for name, value in _map_structured(properties, fingerprint, case_id).items():
        if name not in arguments and name not in _QUERY_FIELDS:
            arguments[name] = value
    filters_schema = properties.get("filters")
    if isinstance(filters_schema, dict):
        filter_props = filters_schema.get("properties") if isinstance(filters_schema.get("properties"), dict) else {}
        nested = _map_structured(filter_props, fingerprint, case_id)
        if nested:
            arguments["filters"] = nested
    return {key: value for key, value in arguments.items() if key not in _BLOCKED_FIELDS}
