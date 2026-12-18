"""Correlation windows and defensive parsing. No network and no disk."""

import json
from datetime import datetime, timezone

from glean_correlator import correlate, parse_mcp_output

NOW = datetime(2026, 12, 19, tzinfo=timezone.utc)


def _item(**overrides):
    base = {
        "title": "Outage",
        "url": "https://example.com/t/1",
        "snippet": "open P0",
        "timestamp": "2026-12-10T00:00:00Z",
        "source_type": "zendesk",
        "priority": "P0",
        "status": "open",
    }
    base.update(overrides)
    return base


def test_open_p0_within_14_days_flags():
    result = correlate([_item()], now=NOW)
    assert result["critical_flags"]
    assert result["critical_flags"][0]["priority"] == "P0"
    assert result["zendesk"][0]["title"] == "Outage"


def test_solved_p0_does_not_flag():
    result = correlate([_item(status="solved", snippet="solved P0")], now=NOW)
    assert result["critical_flags"] == []


def test_workaround_phrase_flags():
    result = correlate([_item(priority="", status="", snippet="Apply this workaround")], now=NOW)
    assert result["workaround_flags"]
    assert result["critical_flags"] == []


def test_free_text_priority_and_status_do_not_raise_a_critical_flag():
    item = _item(priority="", status="", snippet="P0 open outage, please open a ticket")
    result = correlate([item], now=NOW)
    assert result["critical_flags"] == []
    assert result["zendesk"][0]["title"] == "Outage"


def test_plain_text_is_reported_as_unparsed():
    parsed = parse_mcp_output({"content": [{"type": "text", "text": "Nothing structured here."}]})
    assert parsed["parsed"] is False
    assert parsed["items"] == []
    assert parsed["raw_text"] == "Nothing structured here."


def test_duplicate_urls_collapse():
    result = correlate([_item(), _item(title="Duplicate")], now=NOW)
    assert len(result["zendesk"]) == 1
    assert result["zendesk"][0]["title"] == "Outage"


def test_opaque_text_falls_back_without_raising():
    parsed = parse_mcp_output("this is opaque text :::")
    assert parsed["items"] == []
    assert "opaque text" in parsed["raw_text"]
    result = correlate(parsed["items"], raw_text=parsed["raw_text"], now=NOW)
    assert result["zendesk"] == []
    assert result["slack"] == []
    assert "opaque text" in result["raw_text"]


def test_json_and_toon_fixtures_parse():
    item = _item()
    json_payload = {"content": [{"type": "text", "text": json.dumps({"results": [item]})}]}
    parsed_json = parse_mcp_output(json_payload)
    assert parsed_json["items"][0]["title"] == "Outage"
    assert parsed_json["items"][0]["source_type"] == "zendesk"

    toon = (
        "items[1]{title,url,snippet,timestamp,source_type}:\n"
        "  Outage,https://example.com/t/2,queue stall,2026-12-11T00:00:00Z,slack\n"
    )
    parsed_toon = parse_mcp_output({"content": [{"type": "text", "text": toon}]})
    assert len(parsed_toon["items"]) == 1
    assert parsed_toon["items"][0]["url"] == "https://example.com/t/2"
    assert parsed_toon["items"][0]["source_type"] == "slack"
    assert parsed_toon["items"][0]["timestamp"] == "2026-12-11T00:00:00Z"


def test_markdown_reply_parses_zendesk_slack_and_rejects_malformed_links():
    md = (
        "# Search Results (4 items, more available)\n\n"
        "---\n\n"
        "## 1. Leaf OOM on 8.9.1\n"
        "**Status:** open • **Priority:** P1 • **Created:** 2026-12-10T00:00:00Z • **Updated:** 2026-12-15T12:00:00Z\n"
        "**Link:** https://support.example.com/tickets/101\n"
        "- app: zendesk\n"
        "- type: ticket\n"
        "> Apply the memory limit workaround until upgrade.\n"
        "> Confirmed on two leaf nodes.\n\n"
        "---\n\n"
        "## 2. Slack triage thread\n"
        "**Created:** 2026-12-12T08:30:00Z\n"
        "**Link:** https://chat.example.com/archives/thread/202\n"
        "- app: slack\n"
        "> Seeing similar OOM pattern in staging.\n\n"
        "---\n\n"
        "## 3. Unsafe link item\n"
        "**Status:** solved • **Created:** 2026-12-14T00:00:00Z\n"
        "**Link:** https://user:secret@support.example.com/tickets/303\n"
        "- app: zendesk\n"
        "> Link with userinfo must be dropped.\n\n"
        "---\n\n"
        "## 4. Non-zendesk jira item\n"
        "**Status:** open • **Priority:** P0 • **Created:** 2026-12-15T00:00:00Z\n"
        "**Link:** https://issues.example.com/browse/ENG-99\n"
        "- app: jira\n"
        "> Should not appear in zendesk or slack groups.\n"
    )
    parsed = parse_mcp_output({"content": [{"type": "text", "text": md}]})
    assert parsed["parsed"] is True
    assert len(parsed["items"]) == 4

    unsafe = next(item for item in parsed["items"] if item["title"] == "Unsafe link item")
    assert unsafe["url"] == ""

    result = correlate(parsed["items"], raw_text=parsed["raw_text"], now=NOW)
    assert len(result["zendesk"]) == 2
    assert len(result["slack"]) == 1
    assert result["zendesk"][0]["title"] == "Leaf OOM on 8.9.1"
    assert result["zendesk"][0]["url"] == "https://support.example.com/tickets/101"
    assert "workaround" in result["zendesk"][0]["snippet"]
    assert result["slack"][0]["url"] == "https://chat.example.com/archives/thread/202"
    assert len(result["critical_flags"]) == 1
    assert result["critical_flags"][0]["priority"] == "P1"
    assert len(result["workaround_flags"]) == 1


def test_markdown_rejects_non_https_links():
    md = (
        "## 1. Plain http\n"
        "**Link:** http://support.example.com/tickets/1\n"
        "- app: zendesk\n\n"
        "## 2. Javascript scheme\n"
        "**Link:** javascript:alert(1)\n"
        "- app: slack\n"
    )
    parsed = parse_mcp_output({"content": [{"type": "text", "text": md}]})
    assert parsed["parsed"] is True
    assert all(item["url"] == "" for item in parsed["items"])


def test_multi_block_content_combines_zendesk_and_slack():
    zd = "## 1. Ticket A\n**Link:** https://support.example.com/t/1\n- app: zendesk\n"
    sl = "## 1. Thread B\n**Link:** https://chat.example.com/t/2\n- app: slack\n"
    parsed = parse_mcp_output(
        {"content": [{"type": "text", "text": zd}, {"type": "text", "text": sl}]}
    )
    assert parsed["parsed"] is True
    result = correlate(parsed["items"], raw_text=parsed["raw_text"], now=NOW)
    assert len(result["zendesk"]) == 1
    assert len(result["slack"]) == 1
