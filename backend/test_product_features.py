import json
from pathlib import Path
from unittest.mock import patch

from parsers import parse_sparse_report_file
import product_features
from product_features import (
    AutoUpdateSettingsStore,
    anonymize_report,
    build_capabilities,
    build_markdown_export,
    build_portable_html,
    compare_reports,
    TelemetryStore,
)


def sample_payload():
    return {
        "id": "report-1",
        "report_name": "customer-prod.zip",
        "cluster_overview": {"version": "8.7.12", "total_nodes": 2},
        "nodes": [
            {
                "hostname": "db-prod-01.example.com",
                "version": "8.7.12",
                "show_variables": {"bind_address": "10.2.3.4", "password": "secret-value"},
            }
        ],
        "databases": [{"DATABASE_NAME": "customer_orders"}],
        "queries": [{"QUERY_TEXT": "select * from customer_orders where token='abc123'"}],
        "logs": [{"hostname": "db-prod-01.example.com", "message": "connect 10.2.3.4 password=hunter2"}],
        "recommendations": [
            {
                "checker_id": "diskUsage",
                "severity": "critical",
                "risk_score": 90,
                "confidence": 0.9,
                "title": "Disk usage high",
                "description": "Disk on db-prod-01.example.com is high",
                "remediation": "Free disk space",
                "evidence": "10.2.3.4 / customer_orders",
            }
        ],
        "storage": [{"DATABASE_NAME": "customer_orders", "SIZE_MB": 100}],
        "config_health": {"issues": 1},
        "log_count": 1,
    }


def test_build_capabilities_is_version_aware_and_marks_partial_data():
    payload = sample_payload()
    payload["queries"] = []
    capabilities = build_capabilities(payload)
    assert capabilities["engine_version"] == "8.7.12"
    assert capabilities["version_support"] == "supported"
    assert capabilities["mode"] == "bundle"
    assert capabilities["features"]["overview"]["available"] is True
    assert capabilities["features"]["queries"]["available"] is False
    assert "query" in capabilities["features"]["queries"]["reason"].lower()


def test_anonymize_report_redacts_spooled_tracelog_rows():
    """Timeline rows take the flat fast path and must match a full-walk redaction."""
    payload = {
        "nodes": [
            {"hostname": "leaf-1.prod.example.com", "role": "LEAF"},
            {"hostname": "db-1", "role": "MA"},
        ],
        "databases": [{"database_name": "db_orders"}],
        "logs": [],
    }
    rows = [
        {
            "timestamp": "2026-11-10 12:00:01.000001",
            "severity": "INFO",
            "role": "LEAF",
            "node_port": "3307",
            "hostname": "leaf-1.prod.example.com",
            "source": "leaf-3307-memsql.log",
            "message": "Connection from 10.1.2.3:3306 to leaf-1.prod.example.com replica of db_orders caught up",
        },
        {
            "timestamp": "2026-11-10 12:00:02.000002",
            "severity": "ERROR",
            "role": "MA",
            "node_port": "3306",
            "hostname": "db-1",
            "source": "master-3306-abc_memsql.log",
            "message": "User admin@corp.example failed password=hunter2 host=other.prod.example.com url https://db-1.prod.example.com/path email ops@corp.example",
        },
        {
            "timestamp": "2026-11-10T08:01:00+08:00",
            "severity": "WARN",
            "role": "CA",
            "node_port": "3306",
            "hostname": "10.9.8.7",
            "source": "https://user:secret@files.example.com/a.log",
            "message": "see s3://bucket/key and arn:aws:iam::123456789012:role/app",
        },
        {
            "nested": {"hostname": "only-in-extra.example.com"},
            "message": "host=only-in-extra.example.com",
        },
    ]
    captured = []
    cleaned, _manifest = anonymize_report(
        payload, log_rows=lambda: iter(rows), write_timeline=captured.extend
    )

    assert cleaned["nodes"][0]["hostname"] == "NODE_1"
    assert cleaned["databases"][0]["database_name"] == "DATABASE_1"
    assert captured[0]["hostname"] == "NODE_1"
    assert captured[0]["source"] == "SOURCE_1.log"
    assert captured[0]["message"] == (
        "Connection from IP_1:3306 to NODE_1 replica of DATABASE_1 caught up"
    )
    assert captured[0]["timestamp"] == "2026-11-10 12:00:01.000001"
    assert "hunter2" not in captured[1]["message"]
    assert "corp.example" not in captured[1]["message"]
    assert captured[1]["message"].startswith("User [REDACTED]")
    assert captured[2]["hostname"] == "IP_2"
    assert captured[2]["source"].startswith("https://[REDACTED]@")
    assert "only-in-extra.example.com" not in json.dumps(captured[3])


def test_anonymize_report_masks_sensitive_values_consistently():
    payload = sample_payload()
    cleaned, manifest = anonymize_report(payload)
    blob = json.dumps(cleaned)
    assert "db-prod-01.example.com" not in blob
    assert "10.2.3.4" not in blob
    assert "customer_orders" not in blob
    assert "hunter2" not in blob
    assert "secret-value" not in blob
    assert cleaned["nodes"][0]["hostname"] == cleaned["logs"][0]["hostname"]
    assert cleaned["nodes"][0]["hostname"].startswith("NODE_")
    assert manifest["enabled"] is True
    assert manifest["replacements"] >= 4


def test_anonymize_report_masks_table_schema_without_other_database_keys():
    """information_schema.TABLES uses TABLE_SCHEMA; must alias even alone."""
    payload = {
        "nodes": [{
            "hostname": "leaf-1.acme.internal",
            "information_schema_tables": [{
                "TABLE_SCHEMA": "acme_billing",
                "TABLE_NAME": "invoices",
                "TABLE_TYPE": "BASE TABLE",
                "STORAGE_TYPE": "COLUMNSTORE",
            }],
        }],
    }
    cleaned, _manifest = anonymize_report(payload)
    blob = json.dumps(cleaned)
    assert "acme_billing" not in blob
    assert cleaned["nodes"][0]["information_schema_tables"][0]["TABLE_SCHEMA"].startswith(
        "DATABASE_"
    )


def test_anonymize_report_masks_sensitive_dictionary_keys():
    payload = {
        "nodes": [{"hostname": "prod-db-01"}],
        "per_node": {
            "prod-db-01": {"connections_by_ip": {"10.2.3.4": 7}},
        },
        "config_health": {
            "variable_consistency": {
                "maximum_memory": {
                    "values": {"prod-db-01": "1024"},
                }
            }
        },
    }

    cleaned, _manifest = anonymize_report(payload)
    blob = json.dumps(cleaned)

    assert "prod-db-01" not in blob
    assert "10.2.3.4" not in blob
    assert "NODE_1" in cleaned["per_node"]
    assert "IP_1" in cleaned["per_node"]["NODE_1"]["connections_by_ip"]
    assert (
        cleaned["config_health"]["variable_consistency"]["maximum_memory"]["values"]
        == {"NODE_1": "1024"}
    )


def test_anonymize_report_masks_compound_credential_field_names():
    payload = {
        "config_health": {
            "admin_password": "admin-secret",
            "aws_secret_access_key": "aws-secret",
            "oauth_client_secret": "oauth-secret",
            "database_credentials": "database-secret",
            "jwt_signing_key": "jwt-secret",
            "refreshToken": "refresh-secret",
        }
    }
    cleaned, manifest = anonymize_report(payload)
    assert set(cleaned["config_health"].values()) == {"[REDACTED]"}
    assert manifest["replacements"] == 6


def test_anonymize_report_masks_host_assignments_in_unstructured_text():
    payload = {
        "logs": [
            {
                "hostname": "SPARSE_INPUT",
                "message": "connection failed host=db-prod-01.example.com",
            }
        ]
    }

    cleaned, _manifest = anonymize_report(payload)

    assert "db-prod-01.example.com" not in cleaned["logs"][0]["message"]
    assert "host=NODE_" in cleaned["logs"][0]["message"]


def test_anonymize_report_keeps_parser_deployment_labels():
    deployment = {
        "deployment_method": "Helios Cloud Portal",
        "deployment_confidence": "high",
        "deployment_signals": ["collector:kube-metadata", "hostname:helios"],
        "memory_ceiling_assessment": {
            "status": "not_assessed",
            "deployment_method": "Helios Cloud Portal",
            "reason": "host free is not the pod or container memory limit",
        },
        "swap_assessment": {
            "status": "not_assessed",
            "deployment_method": "Helios Cloud Portal",
            "reason": "the System Requirements state Kubernetes does not support swap",
        },
    }
    payload = {
        **deployment,
        "nodes": [{"hostname": "helios-leaf-1", "role": "LEAF"}],
        "logs": [{"hostname": "helios-leaf-1", "message": "Helios Cloud Portal node helios-leaf-1 up"}],
    }

    cleaned, _manifest = anonymize_report(payload)

    for key, value in deployment.items():
        assert cleaned[key] == value
    assert cleaned["nodes"][0]["hostname"].startswith("NODE_")
    assert "helios-leaf-1" not in json.dumps(cleaned)
    assert "Helios Cloud Portal node NODE_" in cleaned["logs"][0]["message"]


def test_anonymize_report_masks_quoted_peer_hosts_and_ipv6():
    payload = {
        "logs": [
            {
                "message": (
                    'host="customer-leaf-01" '
                    "SLAVE_HOST: customer-leaf-02 "
                    "peer_host='customer-leaf-03' "
                    "connect 2001:db8::42"
                )
            }
        ]
    }

    cleaned, _manifest = anonymize_report(payload)
    message = cleaned["logs"][0]["message"]

    assert "customer-leaf" not in message
    assert "2001:db8::42" not in message
    assert 'host="NODE_' in message
    assert "SLAVE_HOST: NODE_" in message
    assert "peer_host='NODE_" in message
    assert "IP_" in message


def test_anonymize_report_masks_json_and_space_containing_secrets():
    payload = {
        "logs": [
            {
                "message": (
                    '{"password":"S2RS_JSON_SENTINEL",'
                    '"token":"secret value with spaces"}'
                )
            }
        ]
    }

    cleaned, _manifest = anonymize_report(payload)
    message = cleaned["logs"][0]["message"]

    assert "S2RS_JSON_SENTINEL" not in message
    assert "secret value with spaces" not in message
    assert message.count("[REDACTED]") == 2


def test_anonymize_report_masks_escaped_secrets_inside_json_strings():
    payload = {
        "logs": [
            {
                "message": (
                    '{"password":"prefix\\\\\\"ESCAPED_QUOTE_SECRET"}'
                )
            }
        ]
    }

    cleaned, _manifest = anonymize_report(payload)
    message = cleaned["logs"][0]["message"]

    assert "ESCAPED_QUOTE_SECRET" not in message
    assert "[REDACTED]" in message


def test_anonymize_report_masks_secrets_in_prefixed_json_fragments():
    payload = {
        "logs": [
            {
                "message": (
                    'payload={"password":123456789,'
                    '"token":"prefix\\\\\\"ESCAPED_FRAGMENT_SECRET"}'
                )
            }
        ]
    }

    cleaned, _manifest = anonymize_report(payload)
    message = cleaned["logs"][0]["message"]

    assert "123456789" not in message
    assert "ESCAPED_FRAGMENT_SECRET" not in message
    assert message.count("[REDACTED]") == 2


def test_anonymize_report_masks_backslash_escaped_json_fragments():
    payload = {
        "logs": [
            {
                "message": (
                    'payload={\\"password\\":314159265,'
                    '\\"token\\":\\"API_ESCAPED_SECRET\\"}'
                )
            }
        ]
    }

    cleaned, _manifest = anonymize_report(payload)
    message = cleaned["logs"][0]["message"]

    assert "314159265" not in message
    assert "API_ESCAPED_SECRET" not in message
    assert message.count("[REDACTED]") == 2


def test_anonymize_report_masks_non_string_secret_values():
    payload = {
        "api_token": 987654321,
        "credentials": {"username": "admin", "password": 1234},
    }

    cleaned, _manifest = anonymize_report(payload)

    assert cleaned["api_token"] == "[REDACTED]"
    assert cleaned["credentials"] == "[REDACTED]"


def test_anonymize_report_masks_fqdn_only_present_in_ip_addr():
    """MV_NODES Host is stored as nodes_detail.ip_addr; node dirs may be IP-named.

    Without treating ip_addr as a host key, the FQDN survives anonymize in the
    topology identity column and in findings that quote that address.
    IP literals in ip_addr must still become IP_* (not NODE_* / first-octet aliases).
    """
    payload = {
        "nodes": [{"hostname": "10.20.30.40", "role": "LEAF"}],
        "cluster_overview": {
            "nodes_detail": [
                {
                    "id": "1",
                    "ip_addr": "leaf01.prod.acme-internal.com",
                    "type": "LEAF",
                    "state": "online",
                },
                {
                    "id": "2",
                    "ip_addr": "10.20.30.41",
                    "type": "LEAF",
                    "state": "online",
                },
            ],
            "cluster_status": [
                {"Host": "10.20.30.40", "State": "online"},
            ],
        },
        "recommendations": [
            {
                "title": "Leaf pressure",
                "description": "Check leaf01.prod.acme-internal.com",
                "evidence": "Host leaf01.prod.acme-internal.com is not reachable",
            }
        ],
    }

    cleaned, _manifest = anonymize_report(payload)
    blob = json.dumps(cleaned)
    ip_addr = cleaned["cluster_overview"]["nodes_detail"][0]["ip_addr"]
    ip_literal = cleaned["cluster_overview"]["nodes_detail"][1]["ip_addr"]

    assert "acme-internal" not in blob
    assert "leaf01.prod.acme-internal.com" not in blob
    assert ip_addr.startswith("NODE_")
    assert ip_literal.startswith("IP_")
    assert cleaned["recommendations"][0]["description"] == f"Check {ip_addr}"
    assert cleaned["nodes"][0]["hostname"].startswith("IP_")


def test_anonymize_report_masks_case_and_fqdn_hostname_variants():
    payload = {
        "nodes": [{"hostname": "Customer-Leaf-01"}],
        "logs": [
            {
                "message": (
                    "customer-leaf-01 failed; "
                    "CUSTOMER-LEAF-01.EXAMPLE.COM failed"
                )
            }
        ],
    }

    cleaned, _manifest = anonymize_report(payload)
    message = cleaned["logs"][0]["message"]

    assert "customer-leaf-01" not in message.lower()
    assert message.count("NODE_1") == 2


def test_anonymize_report_masks_hosts_in_large_unstructured_text():
    hostname = "customer-prod-db.internal"
    payload = {
        "nodes": [{"hostname": hostname}],
        "logs": [{"message": f"{'x' * 100_001} {hostname}"}],
    }

    cleaned, _manifest = anonymize_report(payload)
    message = cleaned["logs"][0]["message"]

    assert hostname not in message
    assert message.endswith("NODE_1")


def test_anonymize_report_resolves_unicode_case_insensitive_host_matches():
    payload = {
        "nodes": [{"hostname": "I"}],
        "logs": [{"message": "ı"}],
    }

    cleaned, _manifest = anonymize_report(payload)

    assert cleaned["logs"][0]["message"] == "NODE_1"


def test_anonymize_report_reuses_structural_alias_for_dynamic_fqdn():
    payload = {
        "logs": [{"message": "host=leaf.customer-b.internal"}],
        "nodes": [{"hostname": "leaf.customer-a.internal"}],
    }

    cleaned, _manifest = anonymize_report(payload)

    assert cleaned["nodes"][0]["hostname"] == "NODE_1"
    assert cleaned["logs"][0]["message"] == "host=NODE_1"


def test_anonymize_report_compiles_dynamic_host_matcher_once():
    payload = {
        "logs": [
            {"message": f"host=customer-node-{index}.internal"}
            for index in range(50)
        ],
        "metadata": {
            f"host=customer-key-{index}.internal": "value"
            for index in range(50)
        },
    }
    compile_regex = product_features.re.compile

    with patch.object(
        product_features.re,
        "compile",
        wraps=compile_regex,
    ) as compile_mock:
        anonymize_report(payload)

    assert compile_mock.call_count == 1


def test_anonymize_report_masks_camel_case_replication_hosts():
    payload = {
        "replication_status": [
            {
                "MasterHost": "remote-master.customer.internal",
                "SlaveHost": "remote-dr-leaf.customer.internal",
            }
        ]
    }

    cleaned, _manifest = anonymize_report(payload)
    row = cleaned["replication_status"][0]

    assert row["MasterHost"].startswith("NODE_")
    assert row["SlaveHost"].startswith("NODE_")
    assert "customer.internal" not in json.dumps(cleaned)


def test_anonymize_report_masks_hosts_in_replication_uris_and_connections():
    payload = {
        "replication_status": [
            {
                "Master_URI": "remote-master.customer.internal:3306/main",
                "Replica_URI": "remote-replica.customer.internal:3306/main",
                "Slave_URI": "remote-slave.customer.internal:3306/main",
            }
        ],
        "pipeline": {
            "connection_string": (
                "kafka-broker/customer-topic;bucket=customer-backups"
            )
        },
    }

    cleaned, _manifest = anonymize_report(payload)
    blob = json.dumps(cleaned)

    assert "customer.internal" not in blob
    assert "kafka-broker" not in blob
    assert "customer-topic" not in blob
    assert "customer-backups" not in blob
    assert {
        cleaned["replication_status"][0]["Master_URI"],
        cleaned["replication_status"][0]["Replica_URI"],
        cleaned["replication_status"][0]["Slave_URI"],
        cleaned["pipeline"]["connection_string"],
    } == {
        "CONNECTION_1",
        "CONNECTION_2",
        "CONNECTION_3",
        "CONNECTION_4",
    }


def test_anonymize_report_does_not_replace_short_hosts_inside_other_tokens():
    payload = {
        "nodes": [{"hostname": "ma"}],
        "config": {"maximum_memory": "1024"},
        "doc_link": "https://docs.example.com/maximum-memory",
    }

    cleaned, _manifest = anonymize_report(payload)

    assert cleaned["nodes"][0]["hostname"] == "NODE_1"
    assert cleaned["config"] == {"maximum_memory": "1024"}
    assert cleaned["doc_link"] == "https://docs.example.com/maximum-memory"


def test_anonymize_report_preserves_document_sources_but_aliases_file_sources():
    payload = {
        "grounding": {"source": "https://docs.example.com/replication"},
        "logs": [{"source": "customer-leaf-01.log"}],
    }

    cleaned, _manifest = anonymize_report(payload)

    assert cleaned["grounding"]["source"] == "https://docs.example.com/replication"
    assert cleaned["logs"][0]["source"] == "SOURCE_1.log"


def test_anonymize_report_sanitizes_credentials_and_ips_in_source_urls():
    payload = {
        "collector": {
            "source": (
                "https://user:S2RS_PASSWORD@10.23.45.67/private/report.json"
            )
        }
    }

    cleaned, _manifest = anonymize_report(payload)
    source = cleaned["collector"]["source"]

    assert "user:S2RS_PASSWORD" not in source
    assert "10.23.45.67" not in source
    assert "[REDACTED]@" in source
    assert "IP_" in source


def test_anonymize_report_masks_url_only_hosts_but_preserves_doc_hosts():
    payload = {
        "logs": [
            {
                "message": (
                    "fetch https://user:secret@customer-db.internal/private"
                )
            }
        ],
        "recommendations": [
            {"doc_link": "https://docs.singlestore.com/db/latest/"}
        ],
    }

    cleaned, _manifest = anonymize_report(payload)
    blob = cleaned["logs"][0]["message"]

    assert "user:secret" not in blob
    assert "customer-db.internal" not in blob
    assert "NODE_" in blob
    assert (
        cleaned["recommendations"][0]["doc_link"]
        == "https://docs.singlestore.com/db/latest/"
    )


def test_anonymize_report_masks_hostnames_used_as_dictionary_keys():
    payload = {
        "nodes": [{"hostname": "customer-leaf-01"}],
        "log_summary": {"per_node": {"customer-leaf-01": {"ERROR": 2}}},
        "memory_utilization": {
            "per_node": {"customer-leaf-01": {"memory_pct": 82}}
        },
    }

    cleaned, _manifest = anonymize_report(payload)

    alias = cleaned["nodes"][0]["hostname"]
    assert alias.startswith("NODE_")
    assert set(cleaned["log_summary"]["per_node"]) == {alias}
    assert set(cleaned["memory_utilization"]["per_node"]) == {alias}


def test_anonymize_report_masks_hostnames_present_only_as_per_node_keys():
    payload = {
        "memory_utilization": {
            "per_node": {"Only-Key-Host.example.com": {"memory_pct": 82}}
        }
    }

    cleaned, _manifest = anonymize_report(payload)
    host_keys = set(cleaned["memory_utilization"]["per_node"])

    assert host_keys == {"NODE_1"}


def test_anonymize_report_masks_database_names_used_as_partition_keys():
    payload = {
        "partitions": {
            "customer_orders_prod": [
                {"partition_id": 0, "host": "leaf-01"}
            ]
        }
    }

    cleaned, _manifest = anonymize_report(payload)

    assert set(cleaned["partitions"]) == {"DATABASE_1"}


def test_anonymize_report_removes_local_source_paths_recursively():
    payload = {
        "report_root": "/private/customer-report",
        "import_source_path": "/private/customer-report.zip",
        "extracted_path": "/private/extracted/customer-report",
        "nodes": [
            {
                "hostname": "db-prod-01",
                "_node_path": "/private/customer-report/db-prod-01-LEAF",
            }
        ],
    }

    cleaned, _manifest = anonymize_report(payload)

    assert "report_root" not in cleaned
    assert "import_source_path" not in cleaned
    assert "extracted_path" not in cleaned
    assert "_node_path" not in cleaned["nodes"][0]


def test_compare_reports_includes_configuration_and_metric_deltas():
    before = sample_payload()
    after = sample_payload()
    before["cluster_overview"]["total_nodes"] = 2
    after["cluster_overview"]["total_nodes"] = 3
    before["nodes"][0]["show_variables"]["maximum_memory"] = "100"
    after["nodes"][0]["show_variables"]["maximum_memory"] = "200"
    after["recommendations"].append({
        "checker_id": "replicationLag", "severity": "warning", "risk_score": 70,
        "title": "Replication lag", "confidence": 0.8,
    })
    result = compare_reports(before, after)
    assert result["summary"]["new_findings"] == 1
    assert result["metrics"]["total_nodes"]["before"] == 2
    assert result["metrics"]["total_nodes"]["after"] == 3
    assert any(row["key"] == "maximum_memory" for row in result["configuration_changes"])


def test_exports_are_customer_facing_and_escape_untrusted_content():
    payload = sample_payload()
    payload["recommendations"][0]["title"] = "Disk <script>alert(1)</script>"
    markdown = build_markdown_export(payload)
    html_doc = build_portable_html(payload)
    assert "## Recommended actions" in markdown
    assert "Free disk space" in markdown
    assert "<!doctype html>" in html_doc.lower()
    assert "<script>alert(1)</script>" not in html_doc
    assert "&lt;script&gt;" in html_doc
    assert "https://" not in html_doc


def test_sparse_log_file_creates_log_capability_without_fake_topology(tmp_path: Path):
    log_file = tmp_path / "memsql.log"
    log_file.write_text("2026-07-12 10:20:30.123 ERROR Out of memory on 10.2.3.4\n")
    result = parse_sparse_report_file(str(log_file))
    assert result["input_mode"] == "sparse"
    assert result["raw_node_count"] == 0
    assert result["logs"]
    assert result["capabilities"]["features"]["logs"]["available"] is True
    assert result["capabilities"]["features"]["storage"]["available"] is False


def test_telemetry_store_is_disabled_by_default_and_records_only_allowlisted_fields(tmp_path: Path):
    store = TelemetryStore(tmp_path)
    assert store.get_settings()["enabled"] is False
    assert store.record("parse_complete", {"duration_ms": 1200, "checker_ids": ["diskUsage"], "hostname": "secret"}) is False
    store.update_settings(enabled=True)
    assert store.record("parse_complete", {"duration_ms": 1200, "checker_ids": ["diskUsage"], "hostname": "secret"}) is True
    events = store.read_events()
    assert events[0]["duration_ms"] == 1200
    assert events[0]["checker_ids"] == ["diskUsage"]
    assert "hostname" not in events[0]
    assert store.get_settings()["external_delivery"] is False


def test_auto_update_settings_store_is_disabled_by_default_and_persists_opt_in(tmp_path: Path):
    store = AutoUpdateSettingsStore(tmp_path)
    assert store.get_settings() == {"enabled": False, "network_access": "github-releases"}
    assert store.update_settings(enabled=True)["enabled"] is True
    assert AutoUpdateSettingsStore(tmp_path).get_settings()["enabled"] is True


def test_auto_update_settings_store_ignores_non_object_json(tmp_path: Path):
    (tmp_path / "auto-update-settings.json").write_text("[]", encoding="utf-8")
    assert AutoUpdateSettingsStore(tmp_path).get_settings()["enabled"] is False
def test_anonymize_report_redacts_cloud_identifiers_and_email():
    payload = {
        "message": (
            "owner=user@example.internal "
            "arn=arn:aws:iam::123456789012:role/DatabaseSupport "
            "azure=/subscriptions/12345678-1234-4234-8234-123456789012/"
            "resourceGroups/prod/providers/Microsoft.Compute/virtualMachines/db1 "
            "gcp=projects/prod-project-123/locations/us-central1/clusters/db"
        )
    }
    cleaned, manifest = anonymize_report(payload)
    message = cleaned["message"]
    assert "user@example.internal" not in message
    assert "123456789012" not in message
    assert "/subscriptions/" not in message
    assert "projects/prod-project-123" not in message
    assert manifest["replacements"] >= 4
