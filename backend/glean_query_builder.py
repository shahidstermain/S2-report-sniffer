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
_QUERY_FIELDS = ("query", "q", "text", "prompt", "keywords")
_BLOCKED_FIELDS = frozenset({"before", "url", "command", "token", "authorization", "args"})
_ALLOWED_APPS = frozenset({"zendesk", "slack"})
_APP_RECENCY_DAYS: dict[str, int] = {"zendesk": 90, "slack": 30}
_MAX_NUM_RESULTS = 8
_USER_GOAL = "Find relevant Zendesk cases and Slack threads for anonymized cluster issue fingerprints"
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


def _collect_sensitive(report: dict[str, Any]) -> set[str]:
    """Hostnames, database names, report names, SQL, paths, and samples."""
    found: set[str] = set()
    _add_secret(found, report.get("report_name"))
    _add_secret(found, report.get("filename"))
    _add_secret(found, report.get("source_path"))
    for node in report.get("nodes") or []:
        if isinstance(node, dict):
            for key in ("hostname", "host", "name", "ip", "path"):
                _add_secret(found, node.get(key))
        else:
            _add_secret(found, node)
    for key in ("databases", "database_disk_usage"):
        for row in report.get(key) or []:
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

    return {"version": version, "checker_ids": checker_ids, "patterns": patterns}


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


def _keyword_text(fingerprint: dict[str, Any], case_id: str | None) -> str:
    parts: list[str] = []
    version = str(fingerprint.get("version") or "").strip()
    if version and "app:" not in version and "updated:" not in version:
        parts.append(version)
    for pattern in fingerprint.get("patterns") or []:
        if not isinstance(pattern, dict):
            continue
        title = str(pattern.get("title") or "").strip()
        if title and "app:" not in title and "updated:" not in title:
            parts.append(title)
    if case_id and "app:" not in case_id and "updated:" not in case_id:
        parts.append(case_id)
    if not parts:
        for checker in (fingerprint.get("checker_ids") or [])[:5]:
            text = str(checker or "").strip()
            if text and "app:" not in text and "updated:" not in text:
                parts.append(text)
    return " ".join(parts)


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
