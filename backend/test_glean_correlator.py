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
