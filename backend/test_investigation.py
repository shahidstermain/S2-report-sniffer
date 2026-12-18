"""Tests for cluster-centric investigation helpers and Glean packet builder."""

import copy
import unittest

from investigation import (
    EXTRA_CHECKER_MAPPINGS,
    build_ai_export_json,
    build_glean_packet,
    build_in_app_actions,
    build_investigation_bundle,
    dedupe_preserve_order,
    enrich_incident_clusters_with_logs,
    extract_known_doc_links,
    normalize_export_json_payload,
    resolve_cluster_theme,
    resolve_finding_log_search_terms,
    resolve_finding_type,
    resolve_incident_clusters,
    resolve_log_search_keywords,
)
from investigation_flows import estimate_blast_radius
from test_export_json_fixture import build_export_json_fixture


SAMPLE_PAYLOAD = {
    "cluster_overview": {"version": "9.0.24", "cluster_name": "prod-cluster"},
    "incident_clusters": [
        {
            "cluster_id": "INC-001",
            "root_cause_checker_id": "memoryUtilizationCritical",
            "root_cause_title": "Memory utilization critical on leaf-1",
            "summary": "3 findings related to memory on leaf-1",
            "member_ids": ["1", "2"],
            "member_count": 2,
            "tags": ["memory", "performance"],
            "nodes": ["leaf-1"],
            "dominant_severity": "critical",
            "max_risk_score": 88,
        }
    ],
    "recommendations": [
        {
            "id": "1",
            "checker_id": "memoryUtilizationCritical",
            "severity": "critical",
            "title": "Memory utilization critical on leaf-1",
            "description": "Node exceeded 90% memory utilization.",
            "evidence": "utilization_pct=92.1",
            "category": "Memory",
            "nodes": ["leaf-1"],
            "priority_tags": ["memory"],
        },
        {
            "id": "2",
            "checker_id": "swapUsage",
            "severity": "warning",
            "title": "Swap activity detected on leaf-1",
            "description": "Swap in use indicates memory pressure.",
            "evidence": "swap_used_pct=8.2%",
            "category": "Memory",
            "nodes": ["leaf-1"],
            "priority_tags": ["memory"],
        },
    ],
    "log_summary": {"severity_counts": {"ERROR": 2, "WARN": 50}, "total": 1000},
    "detected_log_patterns": [{
        "title": "OOM Kill Detected",
        "category": "oom",
        "count": 2,
        "severity": "critical",
        "sample": "Out of memory: Kill process 1234 (memsqld)",
        "nodes": ["leaf-1"],
        "first_seen": "2024-01-01 10:00:00",
        "last_seen": "2024-01-01 10:05:00",
    }],
    "logs": [
        {
            "timestamp": "2024-01-01 10:00:01",
            "hostname": "leaf-1.example.com",
            "severity": "ERROR",
            "message": "Out of memory: Kill process 1234 (memsqld)",
        },
        {
            "timestamp": "2024-01-01 10:00:02",
            "hostname": "leaf-2.example.com",
            "severity": "ERROR",
            "message": "Unrelated error on another node",
        },
    ],
    "memory_utilization": {
        "cluster_summary": {"status": "critical", "nodes_over_90_pct": 1},
    },
}


class TestInvestigationBundle(unittest.TestCase):
    def test_bundle_uses_recorded_deployment_without_guessing(self):
        for metadata, expected in (
            ({"deployment_method": "Kubernetes Operator"}, "Kubernetes Operator"),
            ({"deployment_type": "legacy", "deployment_method": "Docker"}, "legacy"),
            ({"deployment_type": "unknown", "cluster_overview": {"deployment_method": "Docker"}}, "Docker"),
            ({"deployment_method": "Unknown"}, "unknown"),
            ({}, "unknown"),
        ):
            with self.subTest(metadata=metadata):
                bundle = build_investigation_bundle("report", {**SAMPLE_PAYLOAD, **metadata}, cluster_id="INC-001")
                self.assertEqual(bundle.report_signals["deployment_type"], expected)

    def test_build_bundle_from_cluster(self):
        bundle = build_investigation_bundle(
            "00000000-0000-0000-0000-000000000001",
            SAMPLE_PAYLOAD,
            cluster_id="INC-001",
        )
        self.assertIsNotNone(bundle)
        assert bundle is not None
        self.assertEqual(bundle.cluster_id, "INC-001")
        self.assertEqual(bundle.theme, "memory")
        self.assertEqual(len(bundle.findings), 2)
        self.assertIn("leaf-1", bundle.affected_nodes)
        self.assertEqual(bundle.version, "9.0.24")
        self.assertGreater(bundle.log_context.get("summary", {}).get("excerpt_count", 0), 0)
        self.assertIn("cluster_log_excerpts", bundle.report_signals)

    def test_build_bundle_from_single_finding(self):
        bundle = build_investigation_bundle(
            "00000000-0000-0000-0000-000000000001",
            SAMPLE_PAYLOAD,
            finding_id="swapUsage",
        )
        self.assertIsNotNone(bundle)
        assert bundle is not None
        self.assertEqual(len(bundle.findings), 1)
        self.assertEqual(bundle.findings[0].id, "swapUsage")

    def test_resolve_cluster_theme_from_tags(self):
        self.assertEqual(resolve_cluster_theme(["memory", "performance"]), "memory")
        self.assertEqual(resolve_cluster_theme(["replication"]), "replication")

    def test_resolve_cluster_theme_prefers_root_cause_over_tags(self):
        self.assertEqual(
            resolve_cluster_theme(["availability"], "runawayQueries"),
            "query",
        )
        self.assertEqual(
            resolve_cluster_theme(["memory"], "replicationLagCritical"),
            "replication",
        )

    def test_extra_checker_mappings(self):
        self.assertIn("transparentHugepage", EXTRA_CHECKER_MAPPINGS)
        self.assertEqual(resolve_finding_type(checker_id="transparentHugepage"), "memory_pressure")
        self.assertEqual(resolve_finding_type(checker_id="pressureEvents_etimedout"), "partition_availability")


class TestIncidentClusterLogContext(unittest.TestCase):
    def test_enrich_incident_clusters_with_logs_scopes_to_cluster_nodes(self):
        enriched = enrich_incident_clusters_with_logs(
            SAMPLE_PAYLOAD["incident_clusters"],
            SAMPLE_PAYLOAD,
        )
        self.assertEqual(len(enriched), 1)
        log_ctx = enriched[0]["log_context"]
        self.assertGreater(log_ctx["summary"]["pattern_count"], 0)
        self.assertGreater(log_ctx["summary"]["excerpt_count"], 0)
        messages = " ".join(e["message"] for e in log_ctx["excerpts"])
        self.assertIn("Out of memory", messages)
        self.assertNotIn("Unrelated error", messages)

    def test_resolve_incident_clusters_enriches_when_missing(self):
        payload = dict(SAMPLE_PAYLOAD)
        payload["incident_clusters"] = [dict(SAMPLE_PAYLOAD["incident_clusters"][0])]
        resolved = resolve_incident_clusters(payload)
        self.assertIn("log_context", resolved[0])
        self.assertGreater(resolved[0]["log_context"]["summary"]["excerpt_count"], 0)

    def test_estimate_blast_radius_scopes_partitions_to_evidence_nodes(self):
        radius = estimate_blast_radius(
            "replicationLagCritical",
            ["leaf-1"],
            {
                "nodes": [{"hostname": "leaf-1"}, {"hostname": "leaf-2"}],
                "cluster_layout": {
                    "total_partitions": 16,
                    "by_host": {
                        "leaf-1": {"master": 4, "slave": 0, "total": 4},
                        "leaf-2": {"master": 12, "slave": 0, "total": 12},
                    },
                },
            },
        )
        self.assertEqual(radius["nodesAffected"], 1)
        self.assertEqual(radius["partitionsAffected"], 4)
        self.assertEqual(radius["scope"], "node-local")

    def test_estimate_blast_radius_omits_partitions_without_host_map(self):
        radius = estimate_blast_radius(
            "replicationLagCritical",
            ["leaf-1"],
            {"nodes": [{"hostname": "leaf-1"}], "cluster_layout": {"total_partitions": 16}},
        )
        self.assertIsNone(radius["partitionsAffected"])

    def test_build_glean_packet_includes_suspected_logs_and_prompt(self):
        packet = build_glean_packet(
            SAMPLE_PAYLOAD,
            report_id="00000000-0000-0000-0000-000000000001",
        )
        self.assertEqual(packet["filename"], "s2rs-incident-packet-00000000.md")
        self.assertIn("Suggested Glean prompt", packet["markdown"])
        self.assertIn("Suspected log lines", packet["markdown"])
        self.assertIn("Out of memory", packet["markdown"])
        self.assertIn("OOM Kill Detected", packet["markdown"])
        self.assertIn("Memory utilization critical", packet["markdown"])
        self.assertIn("attach", packet["prompt"].lower())
        self.assertIn("INC-001", packet["markdown"])
        self.assertIn("Triage overview", packet["markdown"])
        self.assertIn("Finding counts:", packet["markdown"])

    def test_build_glean_packet_includes_capacity_and_triage_context(self):
        payload = {
            **SAMPLE_PAYLOAD,
            "health_score": 72,
            "health_grade": "C",
            "memory_utilization": {
                "cluster_summary": {
                    "avg_engine_used_pct": 81.2,
                    "highest_utilization_pct": 94.5,
                    "highest_utilization_node": "leaf-1",
                    "nodes_over_90pct": 1,
                    "nodes_over_80pct": 2,
                },
                "per_node": {
                    "leaf-1": {"engine_used_pct": 94.5, "swap_used_pct": 12.0},
                    "leaf-2": {"engine_used_pct": 70.0, "swap_used_pct": 1.0},
                },
            },
            "replication_status": [
                {"LAG_SECONDS": 42.0, "Connected": "Yes"},
                {"LAG_SECONDS": 2.0, "Connected": "Yes"},
            ],
            "recommendations": [
                {
                    **SAMPLE_PAYLOAD["recommendations"][0],
                    "triage": {
                        "priority": 1,
                        "quick_win": False,
                        "recommended_action": "Raise max_memory on leaf-1",
                    },
                },
                {
                    **SAMPLE_PAYLOAD["recommendations"][1],
                    "triage": {"priority": 2, "quick_win": True},
                },
            ],
        }
        packet = build_glean_packet(payload, report_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
        md = packet["markdown"]
        self.assertIn("Health grade (Sniffer):** C", md)
        self.assertIn("Cluster capacity & replication snapshot", md)
        self.assertIn("avg vs maximum_memory=81.2%", md)
        self.assertIn("Swap pressure", md)
        self.assertIn("Lag: max=42.0s", md)
        self.assertIn("Most-affected nodes", md)
        self.assertIn("Act Now=1", packet["prompt"])
        self.assertIn("Raise max_memory", md)

class TestExportJsonPipeline(unittest.TestCase):
    def setUp(self):
        self.export_payload = build_export_json_fixture()
        self.report_id = "3f1beca7-7533-4850-b107-46185cd86848"

    def test_normalize_export_json_payload_lifts_incident_clusters(self):
        normalized = normalize_export_json_payload(self.export_payload)
        self.assertEqual(len(normalized["incident_clusters"]), 1)
        self.assertEqual(normalized["incident_clusters"][0]["cluster_id"], "INC-001")

    def test_resolve_cluster_theme_prefers_runaway_over_availability_tag(self):
        tags = self.export_payload["triage"]["incident_clusters"][0]["tags"]
        self.assertEqual(resolve_cluster_theme(tags, "runawayQueries"), "query")

    def test_extract_known_doc_links_returns_docs_singlestore_urls(self):
        links = extract_known_doc_links(self.export_payload)
        self.assertEqual(len(links), 22)
        self.assertTrue(all(url.startswith("https://docs.singlestore.com/") for url in links))

    def test_extract_known_doc_links_rejects_non_http_and_malformed_values(self):
        payload = {
            "recommendations": [
                {
                    "doc_link": "javascript:alert(1)",
                    "grounding": {"source": "ftp://example.com/doc"},
                },
                {
                    "doc_link": "https://docs.example.com/a",
                    "grounding": {"source": "http://docs.example.com/b"},
                },
                {"doc_link": 42, "grounding": None},
                "not-a-recommendation",
            ]
        }
        self.assertEqual(
            extract_known_doc_links(payload),
            {"https://docs.example.com/a", "http://docs.example.com/b"},
        )

    def test_build_glean_packet_from_export_json_includes_docs(self):
        packet = build_glean_packet(self.export_payload, report_id=self.report_id)
        self.assertTrue(packet["filename"].startswith("s2rs-incident-packet-"))
        self.assertIn("Known doc links", packet["markdown"])
        self.assertIn("https://docs.singlestore.com/", packet["markdown"])
        self.assertNotIn("javascript:", packet["markdown"])

    def test_build_in_app_actions_includes_log_search(self):
        bundle = build_investigation_bundle(
            "00000000-0000-0000-0000-000000000001",
            SAMPLE_PAYLOAD,
            cluster_id="INC-001",
        )
        assert bundle is not None
        actions = build_in_app_actions(bundle)
        types = {a["type"] for a in actions}
        self.assertIn("log_search", types)
        log_action = next(a for a in actions if a["type"] == "log_search")
        self.assertNotEqual(log_action["params"]["keyword"], "memoryUtilizationCritical")

    def test_resolve_log_search_keywords_never_uses_checker_id(self):
        payload = {
            **SAMPLE_PAYLOAD,
            "incident_clusters": [{
                **SAMPLE_PAYLOAD["incident_clusters"][0],
                "root_cause_checker_id": "runawayQueries",
                "root_cause_title": "Runaway queries detected (151)",
                "tags": ["query", "performance"],
            }],
            "recommendations": [{
                "id": "1",
                "checker_id": "runawayQueries",
                "severity": "critical",
                "title": "Runaway queries detected (151)",
                "description": "Queries running >5 minutes.",
                "evidence": "max_elapsed=412.0s user=admin db=analytics query=SELECT count(*) FROM orders_fact WHERE status='open'",
                "category": "Query",
                "nodes": ["leaf-1"],
                "priority_tags": ["query"],
            }],
            "detected_log_patterns": [],
            "logs": [],
        }
        bundle = build_investigation_bundle(
            "00000000-0000-0000-0000-000000000001",
            payload,
            cluster_id="INC-001",
        )
        assert bundle is not None
        keywords = resolve_log_search_keywords(bundle)
        self.assertTrue(keywords)
        self.assertNotIn("runawayQueries", keywords)
        self.assertIn("orders_fact", keywords)
        actions = build_in_app_actions(bundle)
        log_action = next(a for a in actions if a["type"] == "log_search")
        self.assertEqual(log_action["params"]["keyword"], "orders_fact")


class TestResolveFindingLogSearchTerms(unittest.TestCase):
    """Per-finding 'View in Logs' deep-link hint attached by /recommendations."""

    def test_prefers_memsql_phrase_for_tracelog_oom_sample(self):
        finding = {
            "checker_id": "tracelogOOM",
            "evidence": (
                "count=3 first=2024-01-01 last=2024-01-02 sample="
                "6551550134584 2022-03-01 11:54:26.584 ERROR: Nonfatal buffer manager memory allocation failure."
            ),
            "nodes": ["host1"],
        }
        terms = resolve_finding_log_search_terms(finding)
        self.assertEqual(
            terms["keyword"],
            "Nonfatal buffer manager memory allocation failure",
        )
        self.assertEqual(terms["node"], "host1")

    def test_dmesg_oom_uses_restart_phrase_not_kernel_line(self):
        finding = {
            "checker_id": "tracelogOOM",
            "evidence": "Jul 10 02:15:00 host1 kernel: Out of memory: Kill process 1234",
            "related_views": ["dmesg"],
            "nodes": ["host1"],
        }
        terms = resolve_finding_log_search_terms(finding)
        self.assertEqual(terms["keyword"], "starting up, version")
        self.assertEqual(terms["node"], "host1")

    def test_memory_utilization_uses_nonfatal_phrase(self):
        finding = {
            "checker_id": "memoryUtilizationCritical",
            "evidence": "nodes_over_90pct=2 max_engine_pct=92.1",
            "nodes": ["leaf-1"],
        }
        terms = resolve_finding_log_search_terms(finding)
        self.assertEqual(
            terms["keyword"],
            "Nonfatal buffer manager memory allocation failure",
        )

    def test_extracts_keyword_from_evidence_when_no_checker_mapping(self):
        finding = {
            "checker_id": "runawayQueries",
            "evidence": "max_elapsed=412.0s user=admin db=analytics query=SELECT count(*) FROM orders_fact WHERE status='open'",
            "nodes": ["leaf-1", "leaf-2"],
        }
        terms = resolve_finding_log_search_terms(finding)
        self.assertNotEqual(terms["keyword"], "runawayQueries")
        # Multi-node finding: no single-node filter should be applied.
        self.assertEqual(terms["node"], "")

    def test_returns_empty_keyword_for_config_only_checkers(self):
        finding = {"checker_id": "transparentHugepage", "evidence": "", "nodes": []}
        terms = resolve_finding_log_search_terms(finding)
        self.assertEqual(terms["keyword"], "")
        self.assertEqual(terms["node"], "")

    def test_pressure_events_fsync_behind_keyword(self):
        finding = {
            "checker_id": "pressureEvents_fsync_behind",
            "evidence": "hot_hours=2 worst_hour=2024-01-10T09:00:00 worst_count=5",
            "nodes": [],
        }
        terms = resolve_finding_log_search_terms(finding)
        self.assertEqual(terms["keyword"], "fsync is behind")


class TestInvestigationHelpers(unittest.TestCase):
    def test_dedupe_preserve_order(self):
        self.assertEqual(
            dedupe_preserve_order(["a", "b", "a", "c", "b"]),
            ["a", "b", "c"],
        )

    def test_resolve_finding_type_from_checker(self):
        self.assertEqual(
            resolve_finding_type(checker_id="memoryUtilizationCritical"),
            "memory_pressure",
        )
        self.assertIn("transparentHugepage", EXTRA_CHECKER_MAPPINGS)


class TestAiExportAndGleanEnhancements(unittest.TestCase):
    def test_build_glean_packet_includes_topology_and_workload(self):
        payload = {
            **SAMPLE_PAYLOAD,
            "cluster_overview": {
                "nodes_detail": [
                    {"id": "1", "ip_addr": "node-1", "type": "MA", "state": "online", "availability_group": ""},
                    {"id": "2", "ip_addr": "node-2", "type": "LEAF", "state": "offline", "availability_group": "1"},
                ],
                "processlist": [
                    {"ID": "100", "STATE": "executing", "TIME": 45, "USER": "app", "INFO": "SELECT * FROM large_table"},
                    {"ID": "101", "STATE": "Sleep", "TIME": 10, "USER": "root", "INFO": ""},
                ],
                "blocked_queries": [
                    {"ID": "100", "BLOCKING_ID": "99", "BLOCKING_TYPE": "lock wait", "QUERY_TEXT": "UPDATE t SET x=1"},
                ],
            },
        }
        packet = build_glean_packet(payload, report_id="test-report-12345678")
        md = packet["markdown"]
        self.assertIn("Cluster topology & node status", md)
        self.assertIn("Master Aggregator: 1", md)
        self.assertIn("Leaves: 1", md)
        self.assertIn("Offline / Degraded nodes", md)
        self.assertIn("Active workload & query contention", md)
        self.assertIn("Lock Contention (MV_BLOCKED_QUERIES)", md)
        self.assertIn("SELECT * FROM large_table", md)
        self.assertIn("suggested_prompt" if "suggested_prompt" in packet else "prompt", packet)

    def test_build_ai_export_json_structure(self):
        payload = {
            **SAMPLE_PAYLOAD,
            "cluster_overview": {
                "nodes_detail": [
                    {"id": "1", "ip_addr": "node-1", "type": "MA", "state": "online"},
                ],
                "processlist": [
                    {"ID": "101", "STATE": "executing", "TIME": 12, "USER": "app", "INFO": "SELECT 1"},
                ],
            },
        }
        ai_json = build_ai_export_json(payload, report_id="test-report-87654321")
        self.assertEqual(ai_json["$schema_version"], "1.0")
        self.assertEqual(ai_json["format"], "s2rs-ai-investigation-packet")
        self.assertEqual(ai_json["metadata"]["report_id"], "test-report-87654321")
        self.assertIn("suggested_prompt", ai_json)
        self.assertIn("cluster_topology", ai_json)
        self.assertEqual(ai_json["cluster_topology"]["master_aggregators"], 1)
        self.assertIn("active_workload_snapshot", ai_json)
        self.assertEqual(len(ai_json["active_workload_snapshot"]["executing_queries"]), 1)
        self.assertIn("top_findings", ai_json)
        self.assertIn("triage_action_items", ai_json)


# Glean packet for SAMPLE_PAYLOAD as built at 5ce944c, before saved-advice
# projection existed. A report with no TLS/audit findings must still match it.
PINNED_UNAFFECTED_PACKET_FILENAME = "s2rs-incident-packet-00000000.md"
PINNED_UNAFFECTED_PACKET_MARKDOWN = (
    '# S2 Report Sniffer — Incident Packet\n'
    '\n'
    '- **Report:** prod-cluster\n'
    '- **Report ID:** `00000000-0000-0000-0000-000000000001`\n'
    '- **Uploaded:** n/a\n'
    '- **Finding Severity Index (Sniffer):** ?\n'
    '- **Health grade (Sniffer):** ?\n'
    '- **Cluster risk:** ?\n'
    '- **Version:** 9.0.24\n'
    '- **Nodes:** 0\n'
    '- **Finding counts:** critical=1, warning=1, info=0\n'
    '- **Log timeframe:** ? → ?\n'
    '\n'
    '## Suggested Glean prompt\n'
    '\n'
    'I attached an S2 Report Sniffer incident packet for prod-cluster. Finding Severity Index (Sniffer, not cluster vitals): ?; 1 incident cluster(s); 2 top finding(s); 1 suspected log pattern(s). Triage: Act Now=0, Quick Wins=0, Act Soon=0, Backlog=2.\n'
    '\n'
    'Using only the attached packet — especially Cluster topology, Triage overview, Cluster capacity & replication snapshot, Active workload & query contention, Top findings (with grounding), Incident clusters, and Suspected log lines — explain what is going wrong, the most likely root-cause chain, what to rule out, and a prioritized remediation plan with exact SingleStore SQL and host commands. Cite packet sections; do not invent metrics that are not in the packet.\n'
    '\n'
    '## Triage overview\n'
    '\n'
    '- Act Now: 0\n'
    '- Quick Wins: 0\n'
    '- Act Soon: 0\n'
    '- Backlog: 2\n'
    '\n'
    '## Most-affected nodes\n'
    '\n'
    '| Node | Critical/warning findings |\n'
    '| --- | ---: |\n'
    '| `leaf-1` | 2 |\n'
    '\n'
    '## Top findings\n'
    '\n'
    '### [CRITICAL] Memory utilization critical on leaf-1\n'
    '- Checker: `memoryUtilizationCritical` (risk )\n'
    '- Summary: Node exceeded 90% memory utilization.\n'
    '- Evidence: utilization_pct=92.1\n'
    '\n'
    '### [WARNING] Swap activity detected on leaf-1\n'
    '- Checker: `swapUsage` (risk )\n'
    '- Summary: Swap in use indicates memory pressure.\n'
    '- Evidence: swap_used_pct=8.2%\n'
    '\n'
    '## Incident clusters\n'
    '\n'
    '### INC-001 — [INFO] Memory utilization critical on leaf-1\n'
    '- Root cause candidate: `memoryUtilizationCritical`\n'
    '- Summary: 3 findings related to memory on leaf-1\n'
    '- Tags: memory, performance\n'
    '- Members: `1`, `2`\n'
    '- Cluster log patterns:\n'
    '  - **OOM Kill Detected** (critical, count=2): Out of memory: Kill process 1234 (memsqld)\n'
    '- Suspected log lines (cluster):\n'
    '  `2024-01-01 10:00:01` `leaf-1.example.com` **ERROR**: Out of memory: Kill process 1234 (memsqld)\n'
    '  `?` `leaf-1` **CRITICAL**: utilization_pct=92.1\n'
    '\n'
    '## Suspected log patterns (report-wide)\n'
    '\n'
    '- **OOM Kill Detected** [critical] count=2 category=`oom` nodes=leaf-1 seen=2024-01-01 10:00:00 → 2024-01-01 10:05:00\n'
    '  - Sample: `Out of memory: Kill process 1234 (memsqld)`\n'
    '\n'
    '## Suspected log lines (aggregated)\n'
    '\n'
    '- `2024-01-01 10:00:01` `leaf-1.example.com` **ERROR**: Out of memory: Kill process 1234 (memsqld)\n'
    '- `?` `leaf-1` **CRITICAL**: utilization_pct=92.1\n'
    '\n'
    '## Node events\n'
    '\n'
    '_No node_events in this report._\n'
    '\n'
    '\n'
    '---\n'
    '_Generated locally by S2 Report Sniffer. Attach this file in Glean Chat; no data leaves the machine until you explicitly attach it._\n'
)
PINNED_UNAFFECTED_PACKET_PROMPT = (
    'I attached an S2 Report Sniffer incident packet for prod-cluster. Finding Severity Index (Sniffer, not cluster vitals): ?; 1 incident cluster(s); 2 top finding(s); 1 suspected log pattern(s). Triage: Act Now=0, Quick Wins=0, Act Soon=0, Backlog=2.\n'
    '\n'
    'Using only the attached packet — especially Cluster topology, Triage overview, Cluster capacity & replication snapshot, Active workload & query contention, Top findings (with grounding), Incident clusters, and Suspected log lines — explain what is going wrong, the most likely root-cause chain, what to rule out, and a prioritized remediation plan with exact SingleStore SQL and host commands. Cite packet sections; do not invent metrics that are not in the packet.'
)


def _legacy_host_memory_payload():
    host_free = {"total_mb": 16000, "used_mb": 15200, "used_pct": 95.0}
    return {
        "report_name": "legacy-host-memory",
        "health_score": 72,
        "recommendations": [{
            "id": 1,
            "checker_id": "memoryUtilizationCritical",
            "severity": "critical",
            "title": "Critical memory pressure heuristic (1 node >90% of maximum_memory)",
            "evidence": "Nodes: host-a: 95.0%",
            "risk_score": 88,
            "nodes": ["host-a"],
        }],
        "nodes": [{"hostname": "host-a", "role": "MA", "metrics": {"memory": host_free}, "free": host_free}],
        "cluster_overview": {
            "topology_source": "node_directories",
            "total_memory_mb": 16000, "used_memory_mb": 15200, "memory_used_pct": 95.0,
            "nodes_detail": [{"ip_addr": "host-a", "type": "MA", "max_memory_mb": 16000, "memory_used_mb": 15200}],
        },
        "memory_utilization": {
            "per_node": {"host-a": {
                "engine_used_mb": 15200.0, "engine_max_mb": 16000.0, "engine_used_pct": 95.0,
                "os_total_mb": 16000.0, "os_used_mb": 15200.0, "os_used_pct": 95.0,
            }},
            "cluster_summary": {
                "avg_engine_used_pct": 95.0, "highest_utilization_pct": 95.0,
                "highest_utilization_node": "host-a", "nodes_over_90pct": 1, "nodes_over_80pct": 1,
            },
        },
    }


class TestHostMemoryInExports(unittest.TestCase):
    def test_glean_packet_does_not_print_host_ram_as_maximum_memory(self):
        payload = _legacy_host_memory_payload()
        original = copy.deepcopy(payload)
        packet = build_glean_packet(payload, report_id="00000000-0000-0000-0000-000000000002")
        self.assertEqual(original, payload)
        self.assertEqual({"filename", "markdown", "prompt"}, set(packet))
        self.assertNotIn("Memory vs maximum_memory", packet["markdown"])
        self.assertIn("host memory", packet["markdown"])

    def test_ai_export_uses_resolved_memory(self):
        payload = _legacy_host_memory_payload()
        exported = build_ai_export_json(payload, report_id="00000000-0000-0000-0000-000000000002")
        memory = exported["capacity_and_vitals"]["memory_utilization"]
        self.assertIsNone(memory["per_node"]["host-a"]["engine_used_pct"])
        self.assertEqual(95.0, memory["per_node"]["host-a"]["os_used_pct"])
        self.assertIsNone(memory["cluster_summary"]["avg_engine_used_pct"])
        finding = exported["top_findings"][0]
        self.assertTrue(finding["historical_advice"])
        self.assertIn("host memory", finding["historical_note"])
        self.assertEqual(88, finding["risk_score"])


class TestSavedAdviceInGleanPacket(unittest.TestCase):
    def test_unaffected_glean_packet_output_is_unchanged(self):
        payload = copy.deepcopy(SAMPLE_PAYLOAD)
        packet = build_glean_packet(
            payload,
            report_id="00000000-0000-0000-0000-000000000001",
        )
        self.assertEqual(payload, SAMPLE_PAYLOAD)
        self.assertEqual({"filename", "markdown", "prompt"}, set(packet))
        self.assertEqual(PINNED_UNAFFECTED_PACKET_FILENAME, packet["filename"])
        self.assertEqual(PINNED_UNAFFECTED_PACKET_MARKDOWN, packet["markdown"])
        self.assertEqual(PINNED_UNAFFECTED_PACKET_PROMPT, packet["prompt"])

    def test_legacy_tls_and_audit_advice_is_corrected_in_the_glean_packet(self):
        payload = {
            "report_name": "legacy-advice",
            "health_score": 61,
            "health_grade": "D",
            "cluster_risk_score": 39,
            "recommendations": [
                {
                    "id": 1,
                    "checker_id": "sdbHCReplicationTlsOnly",
                    "severity": "critical",
                    "title": "Replication TLS-only not enabled",
                    "description": "Intra-cluster replication should require SSL/TLS (node_replication_ssl_only=ON).",
                    "evidence": "node_replication_ssl_only=OFF",
                    "remediation": "SET GLOBAL node_replication_ssl_only=ON;",
                    "risk_score": 91,
                    "nodes": ["agg-1"],
                    "grounding": {
                        "basis": "toolbox-default",
                        "criterion": "node_replication_ssl_only should be ON.",
                        "source": "https://docs.singlestore.com/db/v9.1/reference/singlestore-tools-reference/sdb-report-commands/check/",
                    },
                    "triage": {
                        "priority": 1,
                        "quick_win": False,
                        "recommended_action": "SET GLOBAL node_replication_ssl_only=ON;",
                    },
                },
                {
                    "id": 2,
                    "checker_id": "sdbHCAuditlogRetentionPeriod",
                    "severity": "warning",
                    "title": "Audit log retention period is zero",
                    "description": "auditlog_retention_period=0 retains no audit history.",
                    "evidence": "auditlog_retention_period=0",
                    "remediation": "Set auditlog_retention_period to meet organizational retention policy.",
                    "risk_score": 55,
                    "nodes": ["agg-1"],
                    "grounding": {
                        "basis": "toolbox-default",
                        "criterion": "auditlog_retention_period should meet retention policy (not zero).",
                    },
                    "triage": {
                        "priority": 2,
                        "quick_win": False,
                        "recommended_action": "Set auditlog_retention_period to meet organizational retention policy.",
                    },
                },
            ],
            "incident_clusters": [
                {
                    "cluster_id": "INC-009",
                    "root_cause_checker_id": "sdbHCReplicationTlsOnly",
                    "root_cause_title": "Replication TLS-only not enabled",
                    "summary": "Intra-cluster replication should require SSL/TLS (node_replication_ssl_only=ON).",
                    "severity": "critical",
                    "member_ids": [1],
                }
            ],
        }
        original = copy.deepcopy(payload)
        packet = build_glean_packet(payload, report_id="11111111-2222-3333-4444-555555555555")
        self.assertEqual(original, payload)
        self.assertEqual({"filename", "markdown", "prompt"}, set(packet))
        self.assertEqual("s2rs-incident-packet-11111111.md", packet["filename"])
        markdown = packet["markdown"]
        self.assertIn("Finding Severity Index (Sniffer):** 61", markdown)
        self.assertIn("Health grade (Sniffer):** D", markdown)
        self.assertIn("Cluster risk:** 39", markdown)
        self.assertIn("node_replication_ssl_only=OFF", markdown)
        self.assertIn("intra-cluster", markdown)
        self.assertIn("cross-cluster", markdown)
        self.assertIn("node startup", markdown)
        self.assertIn("no time-based expiry", markdown)
        self.assertIn("size cap", markdown)
        self.assertIn("auditlog_retention_period=0", markdown)
        self.assertIn("Historical advice", markdown)
        self.assertNotIn("SET GLOBAL node_replication_ssl_only=ON;", markdown)
        self.assertNotIn("retains no audit history", markdown)
        self.assertNotIn("Replication TLS-only not enabled", markdown)
        self.assertNotIn("should be ON", markdown)
        self.assertIn("61", packet["prompt"])


if __name__ == "__main__":
    unittest.main()
