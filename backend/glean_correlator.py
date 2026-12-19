"""Parse Glean search output and correlate it in memory.

Nothing in this module is written to report.json, SQLite, or disk. The cache
is a process-local BoundedLRUCache that delete_report drops for one report.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from bounded_cache import BoundedLRUCache

logger = logging.getLogger(__name__)

SLACK_WINDOW = timedelta(days=30)
ZENDESK_WINDOW = timedelta(days=90)
CRITICAL_WINDOW = timedelta(days=14)
_CACHE_TTL_SECONDS = 15 * 60
_CACHE_ENTRIES = 32
_CACHE_BYTES = 2 * 1024 * 1024

_OPEN_STATES = frozenset({"open", "pending", "new", "hold", "active"})
_WORKAROUND_RE = re.compile(r"\bworkarounds?\b", re.IGNORECASE)
_TOON_HEADER_RE = re.compile(r"^(?:[A-Za-z0-9_]+)?\[\d+\]\{([^{}]+)\}:\s*$")
_MD_HEADING_RE = re.compile(r"^##\s+\d+\.\s+(.+?)\s*$", re.MULTILINE)
_MD_BOLD_FIELD_RE = re.compile(r"\*\*([A-Za-z][A-Za-z0-9 _-]{0,30}):\*\*\s*(.+)")
_MD_BULLET_META_RE = re.compile(r"^\s*-\s+([A-Za-z][A-Za-z0-9 _-]{0,30}):\s*(.+?)\s*$")
_MD_LINK_RE = re.compile(r"^\[[^\]]*\]\(([^)]+)\)$")
_SNIPPET_LIMIT = 500
_KV_KEYS = ("title", "url", "snippet", "timestamp", "source_type", "priority", "status")
_TERM_RE = re.compile(r"[a-z0-9]{3,}")
_STOP_TERMS = frozenset(
    {
        "this",
        "that",
        "with",
        "from",
        "have",
        "been",
        "were",
        "when",
        "your",
        "about",
        "above",
        "across",
        "active",
        "activity",
        "after",
        "alert",
        "alerts",
        "also",
        "before",
        "below",
        "between",
        "check",
        "checks",
        "cluster",
        "clusters",
        "count",
        "critical",
        "database",
        "databases",
        "detected",
        "during",
        "error",
        "errors",
        "failed",
        "failure",
        "found",
        "high",
        "host",
        "hosts",
        "info",
        "issue",
        "issues",
        "limit",
        "limits",
        "low",
        "memsql",
        "node",
        "nodes",
        "problem",
        "problems",
        "report",
        "reports",
        "server",
        "servers",
        "single",
        "singlestore",
        "state",
        "status",
        "store",
        "system",
        "total",
        "under",
        "usage",
        "warning",
        "warnings",
    }
)


@dataclass
class _CacheEntry:
    expires_at: float
    value: dict[str, Any]


def _forget_index(key: str, _value: _CacheEntry) -> None:
    report_id = key.split(":", 1)[0]
    with _index_lock:
        keys = _index.get(report_id)
        if not keys:
            return
        keys.discard(key)
        if not keys:
            _index.pop(report_id, None)


_cache: BoundedLRUCache[_CacheEntry] = BoundedLRUCache(
    max_entries=_CACHE_ENTRIES,
    max_bytes=_CACHE_BYTES,
    on_evict=_forget_index,
)
_index: dict[str, set[str]] = {}
_index_lock = threading.Lock()


def make_cache_key(report_id: str, case_id: str | None, digest: str) -> str:
    return f"{report_id}:{case_id or '-'}:{digest}"


def cache_get(key: str) -> dict[str, Any] | None:
    hit = _cache.get(key)
    if hit is None:
        return None
    if hit.expires_at <= time.time():
        _cache.pop(key, None)
        _forget_index(key, hit)
        return None
    return hit.value


def cache_put(report_id: str, key: str, value: dict[str, Any]) -> None:
    raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
    entry = _CacheEntry(time.time() + _CACHE_TTL_SECONDS, value)
    if not _cache.put(key, entry, max(len(raw), 1)):
        return
    with _index_lock:
        _index.setdefault(report_id, set()).add(key)


def invalidate_report_cache(report_id: str) -> None:
    with _index_lock:
        keys = _index.pop(report_id, set())
    for key in keys:
        _cache.pop(key, None)


def _raw_text(payload: object) -> str:
    if isinstance(payload, str):
        return payload
    content = None
    if isinstance(payload, dict):
        if isinstance(payload.get("content"), list):
            content = payload.get("content")
        elif isinstance(payload.get("result"), dict) and isinstance(payload["result"].get("content"), list):
            content = payload["result"].get("content")
        elif isinstance(payload.get("text"), str):
            return str(payload.get("text"))
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
            elif isinstance(block, str):
                parts.append(block)
        if parts:
            return "\n".join(parts)
    try:
        return json.dumps(payload, ensure_ascii=False)
    except TypeError:
        return ""


def _pick(raw: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _normalize_item(raw: dict[str, Any]) -> dict[str, str]:
    return {
        "title": _pick(raw, "title", "name"),
        "url": _pick(raw, "url", "link", "href"),
        "snippet": _pick(raw, "snippet", "text", "body", "summary", "description"),
        "timestamp": _pick(raw, "timestamp", "updated_at", "updated", "created_at", "date"),
        "source_type": _pick(raw, "source_type", "source", "datasource").lower(),
        "priority": _pick(raw, "priority"),
        "status": _pick(raw, "status", "state"),
    }


def _items_from_json(value: object) -> list[dict[str, str]]:
    rows = None
    if isinstance(value, list):
        rows = value
    elif isinstance(value, dict):
        for key in ("results", "items", "documents", "hits"):
            if isinstance(value.get(key), list):
                rows = value[key]
                break
    if not isinstance(rows, list):
        return []
    return [_normalize_item(row) for row in rows if isinstance(row, dict)]


def _split_row(row: str, width: int) -> list[str]:
    if row.count("|") + 1 == width:
        return [cell.strip() for cell in row.split("|")]
    return [cell.strip() for cell in row.split(",")]


def _items_from_toon(text: str) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        header = _TOON_HEADER_RE.match(lines[index].strip())
        if header is None:
            index += 1
            continue
        columns = [column.strip() for column in header.group(1).split(",") if column.strip()]
        index += 1
        while index < len(lines) and lines[index].strip() and _TOON_HEADER_RE.match(lines[index].strip()) is None:
            row = lines[index].strip()
            if row.startswith("- "):
                row = row[2:].strip()
            cells = _split_row(row, len(columns))
            if columns and len(cells) == len(columns):
                items.append(_normalize_item(dict(zip(columns, cells))))
            index += 1
    return items


def _safe_https_url(value: str) -> str:
    """Accept only https URLs with a hostname and no userinfo or whitespace."""
    candidate = value.strip()
    if not candidate:
        return ""
    md_match = _MD_LINK_RE.match(candidate)
    if md_match is not None:
        candidate = md_match.group(1).strip()
    if candidate.startswith("<") and candidate.endswith(">"):
        candidate = candidate[1:-1].strip()
    if any(ch.isspace() or ord(ch) < 32 for ch in candidate):
        return ""
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return ""
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        return ""
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return ""
    return candidate


def _parse_markdown_section(title: str, body: str) -> dict[str, str] | None:
    fields: dict[str, str] = {}
    quote_lines: list[str] = []
    for raw_line in body.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped == "---":
            continue
        if stripped.startswith(">"):
            quoted = stripped[1:].strip()
            if quoted:
                quote_lines.append(quoted)
            continue
        bullet = _MD_BULLET_META_RE.match(raw_line)
        if bullet is not None:
            key = bullet.group(1).strip().lower().replace(" ", "_")
            value = bullet.group(2).strip()
            if value and key not in fields:
                fields[key] = value
            continue
        if "**" in stripped:
            for segment in re.split(r"\s*[•|]\s*", stripped):
                bold = _MD_BOLD_FIELD_RE.search(segment.strip())
                if bold is None:
                    continue
                key = bold.group(1).strip().lower().replace(" ", "_")
                value = bold.group(2).strip()
                if value and key not in fields:
                    fields[key] = value
    clean_title = title.strip()
    url = _safe_https_url(fields.get("link") or fields.get("url") or "")
    if not clean_title and not url:
        return None
    snippet = " ".join(quote_lines)[:_SNIPPET_LIMIT]
    source_type = (fields.get("app") or fields.get("source") or fields.get("source_type") or "").strip().lower()
    timestamp = (
        fields.get("updated")
        or fields.get("updated_at")
        or fields.get("created")
        or fields.get("created_at")
        or fields.get("date")
        or ""
    ).strip()
    return {
        "title": clean_title,
        "url": url,
        "snippet": snippet,
        "timestamp": timestamp,
        "source_type": source_type,
        "priority": (fields.get("priority") or "").strip(),
        "status": (fields.get("status") or fields.get("state") or "").strip(),
    }


def _items_from_markdown(text: str) -> list[dict[str, str]]:
    matches = list(_MD_HEADING_RE.finditer(text))
    if not matches:
        return []
    items: list[dict[str, str]] = []
    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        item = _parse_markdown_section(match.group(1), text[start:end])
        if item is not None:
            items.append(item)
    return items


def _items_from_key_values(text: str) -> list[dict[str, str]]:
    blocks = re.split(r"\n\s*\n", text)
    items: list[dict[str, str]] = []
    for block in blocks:
        raw: dict[str, str] = {}
        for line in block.splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            name = key.strip().lower().replace(" ", "_")
            if name in _KV_KEYS:
                raw[name] = value.strip()
        if raw.get("title") or raw.get("url"):
            items.append(_normalize_item(raw))
    return items


def _extract_from_text(text: str) -> list[dict[str, str]]:
    stripped = text.strip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            decoded = json.loads(stripped)
        except json.JSONDecodeError:
            decoded = None
        if decoded is not None:
            parsed = _items_from_json(decoded)
            if parsed:
                return parsed
    toon = _items_from_toon(text)
    if toon:
        return toon
    markdown = _items_from_markdown(text)
    if markdown:
        return markdown
    if re.search(r"(?m)^(title|url|source_type)\s*:", text, re.IGNORECASE):
        return _items_from_key_values(text)
    return []


def _extract_items(payload: object, text: str) -> list[dict[str, str]]:
    if isinstance(payload, (dict, list)):
        direct = _items_from_json(payload)
        if direct:
            return direct
    if isinstance(payload, dict) and isinstance(payload.get("content"), list) and len(payload["content"]) > 1:
        combined: list[dict[str, str]] = []
        for block in payload["content"]:
            block_text = block.get("text") if isinstance(block, dict) else (block if isinstance(block, str) else "")
            if isinstance(block_text, str) and block_text.strip():
                combined.extend(_extract_from_text(block_text))
        if combined:
            return combined
    return _extract_from_text(text)


def parse_mcp_output(payload: object) -> dict[str, Any]:
    """Best-effort parse of text, TOON, or JSON. A format change returns raw text."""
    text = _raw_text(payload)
    try:
        items = _extract_items(payload, text)
    except (TypeError, ValueError, json.JSONDecodeError):
        logger.info("Glean MCP payload was left as raw text")
        return {"items": [], "raw_text": text, "parsed": False}
    parsed = bool(items)
    return {"items": items, "raw_text": text, "parsed": parsed}


def _parse_time(value: str) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _source(item: dict[str, str]) -> str:
    source = (item.get("source_type") or "").strip().lower()
    if "slack" in source:
        return "slack"
    if "zendesk" in source:
        return "zendesk"
    return source


def _blob(item: dict[str, str]) -> str:
    return " ".join(item.get(key) or "" for key in ("title", "snippet", "status", "priority"))


def _explicit_priority(item: dict[str, str]) -> str | None:
    """Only a priority field of P0 or P1 counts. Free text never sets priority."""
    explicit = (item.get("priority") or "").strip().upper()
    return explicit if explicit in {"P0", "P1"} else None


def _explicit_open(item: dict[str, str]) -> bool:
    """Only a status field in the open set counts. Snippet wording is ignored."""
    return (item.get("status") or "").strip().lower() in _OPEN_STATES


def _inside_source_window(source: str, when: datetime | None, now: datetime) -> bool:
    if when is None:
        return True
    age = now - when
    if age < timedelta(0):
        return False
    if source == "slack":
        return age <= SLACK_WINDOW
    if source == "zendesk":
        return age <= ZENDESK_WINDOW
    return age <= ZENDESK_WINDOW


def _is_critical(item: dict[str, str], when: datetime | None, now: datetime) -> bool:
    """Open P0 or P1 with an explicit priority and status, dated within the last 14 days."""
    if _explicit_priority(item) is None or not _explicit_open(item):
        return False
    if when is None:
        return False
    age = now - when
    return timedelta(0) <= age <= CRITICAL_WINDOW


def _symptom_terms(fingerprint: dict[str, Any] | None) -> list[str]:
    """Distinctive words from the report findings and pattern titles."""
    if not isinstance(fingerprint, dict):
        return []
    texts: list[str] = []
    for finding in fingerprint.get("findings") or []:
        if isinstance(finding, dict):
            texts.append(str(finding.get("title") or ""))
    for pattern in fingerprint.get("patterns") or []:
        if isinstance(pattern, dict):
            texts.append(str(pattern.get("title") or ""))
            texts.append(str(pattern.get("category") or ""))
    seen: set[str] = set()
    terms: list[str] = []
    for text in texts:
        for term in _TERM_RE.findall(text.lower()):
            if term in _STOP_TERMS or term in seen:
                continue
            seen.add(term)
            terms.append(term)
    return terms[:24]


def _match_score(item: dict[str, str], terms: list[str], case_id: str | None) -> int:
    if case_id:
        case_blob = f"{item.get('title') or ''} {item.get('snippet') or ''} {item.get('url') or ''}"
        if re.search(rf"(?<!\d){re.escape(case_id)}(?!\d)", case_blob):
            return 100
    blob = f"{item.get('title') or ''} {item.get('snippet') or ''}".lower()
    score = 0
    for term in terms:
        if re.search(rf"\b{re.escape(term)}\b", blob):
            score += 2 if len(term) >= 4 else 1
    return score


def _is_closely_related(score: int) -> bool:
    """A case-id hit, one distinctive symptom word, or two short symptom words."""
    return score >= 2


def correlate(
    items: list[dict[str, str]],
    *,
    raw_text: str = "",
    now: datetime | None = None,
    fingerprint: dict[str, Any] | None = None,
    case_id: str | None = None,
) -> dict[str, Any]:
    """Group items and flag open P0/P1 from the last 14 days. Duplicate URLs collapse.

    When ``fingerprint`` is set, only items that share the report's finding
    terms (or the case id) are kept.
    """
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    terms = _symptom_terms(fingerprint)
    filter_related = bool(terms or case_id)
    zendesk: list[dict[str, str]] = []
    slack: list[dict[str, str]] = []
    critical_flags: list[dict[str, str]] = []
    workaround_flags: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    considered = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        url = (item.get("url") or "").strip()
        if url:
            if url in seen_urls:
                continue
            seen_urls.add(url)
        source = _source(item)
        if source not in {"slack", "zendesk"}:
            continue
        when = _parse_time(item.get("timestamp") or "")
        if not _inside_source_window(source, when, moment):
            continue
        considered += 1
        score = _match_score(item, terms, case_id)
        if filter_related and not _is_closely_related(score):
            continue
        text = _blob(item)
        view = {
            "title": item.get("title") or "Untitled",
            "url": url,
            "snippet": item.get("snippet") or "",
            "timestamp": item.get("timestamp") or "",
            "source_type": source,
            "relevance": "high" if filter_related else "unscored",
        }
        if source == "slack":
            slack.append(view)
        elif source == "zendesk":
            zendesk.append(view)
        if _is_critical(item, when, moment):
            critical_flags.append(
                {
                    "kind": "active_priority",
                    "priority": _explicit_priority(item) or "",
                    "title": view["title"],
                    "url": url,
                    "timestamp": view["timestamp"],
                    "source_type": source,
                }
            )
        if _WORKAROUND_RE.search(text):
            workaround_flags.append(
                {
                    "kind": "workaround",
                    "title": view["title"],
                    "url": url,
                    "timestamp": view["timestamp"],
                    "source_type": source,
                }
            )
    report_findings = []
    if isinstance(fingerprint, dict):
        for finding in fingerprint.get("findings") or []:
            if isinstance(finding, dict) and finding.get("title"):
                report_findings.append(
                    {"title": str(finding["title"])[:160], "severity": str(finding.get("severity") or "")}
                )
    finding_labels = [row["title"] for row in report_findings[:3]]
    if finding_labels:
        lead = "Report findings: " + "; ".join(finding_labels) + ". "
        if zendesk or slack:
            summary = (
                f"{lead}{len(zendesk)} closely related Zendesk "
                f"{'item' if len(zendesk) == 1 else 'items'} and {len(slack)} Slack "
                f"{'item' if len(slack) == 1 else 'items'} matched those symptoms."
            )
        elif considered:
            summary = (
                f"{lead}Glean returned {considered} items, and none closely matched those symptoms."
            )
        else:
            summary = f"{lead}No Zendesk or Slack items were returned."
    elif critical_flags:
        summary = "Active P0 or P1 items from the last 14 days were returned."
    elif workaround_flags:
        summary = "A workaround is mentioned in the returned items."
    elif not zendesk and not slack:
        summary = "No Zendesk or Slack items were returned."
    else:
        summary = f"{len(zendesk)} Zendesk items and {len(slack)} Slack items were returned."
    return {
        "critical_flags": critical_flags,
        "workaround_flags": workaround_flags,
        "summary": summary,
        "report_findings": report_findings,
        "zendesk": zendesk,
        "slack": slack,
        "raw_text": raw_text,
    }
