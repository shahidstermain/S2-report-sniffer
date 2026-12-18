"""Fingerprint and schema-driven argument tests. No query operators are invented."""

import json
from datetime import datetime, timezone

import pytest

from glean_query_builder import CaseIdError, build_fingerprint, build_tool_arguments, normalize_case_id

REPORT = {
    "report_name": "acme-prod-report",
    "version": "8.9.1-debug",
    "privacy": {"anonymized": False},
    "nodes": [{"hostname": "leaf-1.internal", "version": "8.9.1"}],
    "databases": [{"name": "salesdb"}],
    "recommendations": [
        {
            "checker_id": "oomKill",
            "title": "problem on leaf-1.internal",
            "evidence": "SELECT * FROM salesdb",
        }
    ],
    "detected_log_patterns": [
        {
            "category": "oom",
            "title": "OOM Kill Detected",
            "sample": "leaf-1.internal path /var/lib/memsql",
            "nodes": ["leaf-1.internal"],
        }
    ],
}


def test_fingerprint_excludes_hostname_database_and_report_name():
    fingerprint = build_fingerprint(REPORT, mode="raw")
    again = build_fingerprint(REPORT)
    assert fingerprint == again
    blob = json.dumps(fingerprint)
    assert "leaf-1.internal" not in blob
    assert "salesdb" not in blob
    assert "acme-prod-report" not in blob
    assert "SELECT" not in blob
    assert "/var/lib/memsql" not in blob
    assert fingerprint["version"] == "8.9.1"
    assert fingerprint["checker_ids"] == ["oomKill"]
    assert fingerprint["patterns"] == [{"category": "oom", "title": "OOM Kill Detected"}]


def test_case_id_normalizes_one_leading_hash_and_rejects_non_digits():
    assert normalize_case_id("#123456") == "123456"
    assert normalize_case_id("123456") == "123456"
    assert normalize_case_id("") is None
    with pytest.raises(CaseIdError):
        normalize_case_id("12ab")
    with pytest.raises(CaseIdError):
        normalize_case_id("12345678901")
    with pytest.raises(CaseIdError):
        normalize_case_id("##123456")


def test_arguments_come_from_input_schema_without_query_operators():
    schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "filters": {
                "type": "object",
                "properties": {
                    "updated": {"type": "string"},
                    "app": {"type": "string"},
                    "version": {"type": "string"},
                },
            },
        },
        "required": ["query"],
    }
    fingerprint = build_fingerprint(REPORT)
    arguments = build_tool_arguments(schema, fingerprint, "123456")
    blob = json.dumps(arguments)
    assert "app:" not in blob
    assert "updated:" not in blob
    assert "updated" not in arguments.get("filters", {})
    assert "app" not in arguments.get("filters", {})
    assert arguments["filters"]["version"] == "8.9.1"
    assert "8.9.1" in arguments["query"]
    assert "OOM Kill Detected" in arguments["query"]
    assert "123456" in arguments["query"]
    assert "leaf-1.internal" not in blob
    assert "salesdb" not in blob
    assert "acme-prod-report" not in blob


def test_live_schema_maps_user_goal_app_recency_and_caps_num_results():
    live_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "_user_goal": {"type": "string"},
            "app": {"type": "string"},
            "after": {"type": "string"},
            "updated": {"type": "string"},
            "num_results": {"type": "integer"},
            "sort_by_recency": {"type": "boolean"},
        },
        "required": ["query", "_user_goal"],
    }
    now = datetime(2026, 12, 19, tzinfo=timezone.utc)
    fingerprint = build_fingerprint(REPORT)

    zd_args = build_tool_arguments(live_schema, fingerprint, "123456", app="zendesk", num_results=50, now=now)
    assert zd_args["_user_goal"]
    assert zd_args["app"] == "zendesk"
    assert zd_args["after"] == "2026-09-20"
    assert "updated" not in zd_args
    assert zd_args["num_results"] == 8
    assert zd_args["sort_by_recency"] is True
    assert "app:" not in zd_args["query"]
    assert "updated:" not in zd_args["query"]

    sl_args = build_tool_arguments(live_schema, fingerprint, None, app="slack", num_results=5, now=now)
    assert sl_args["app"] == "slack"
    assert sl_args["after"] == "2026-11-19"
    assert sl_args["num_results"] == 5
    assert sl_args["sort_by_recency"] is True

    ignored = build_tool_arguments(live_schema, fingerprint, None, app="gdrive", now=now)
    assert "app" not in ignored
    assert "after" not in ignored

    updated_only_schema = {
        "type": "object",
        "properties": {"query": {"type": "string"}, "app": {"type": "string"}, "updated": {"type": "string"}},
    }
    fallback_args = build_tool_arguments(updated_only_schema, fingerprint, None, app="slack", now=now)
    assert fallback_args["app"] == "slack"
    assert fallback_args["updated"] == "past_month"


def test_checker_ids_supply_query_when_version_and_patterns_are_absent():
    schema = {"type": "object", "properties": {"query": {"type": "string"}, "_user_goal": {"type": "string"}}}
    fp = build_fingerprint({"recommendations": [{"checker_id": "vmOvercommit"}]})
    args = build_tool_arguments(schema, fp, None)
    assert args["query"] == "vmOvercommit"
    assert args["_user_goal"]
