"""The regex prefilters in anonymize_report must never skip a redaction."""
import pytest

from product_features import _may_match, anonymize_report

SAMPLES = [
    "password=hunter2 retry",
    "api_key: abc123 token=xyz",
    '{"secret": "s3cr3t", "ok": 1}',
    'curl -u "pwd=abc" http://user:pw@db.example.com:3306/x',
    "contact ops@example.com now",
    "peer 10.1.2.3 and fe80::1 unreachable",
    "arn:aws:iam::123456789012:role/Admin denied",
    "/subscriptions/12345678-1234-1234-1234-123456789012/resourceGroups/rg/providers/x/y",
    "projects/my-project-123/locations/us-central1 quota",
    "host=leaf-1.internal master_host: agg-0 ready",
    "plain message with nothing sensitive at all",
    "pa\u017f\u017fword=hunter2",  # LATIN SMALL LETTER LONG S matches 's' under re.IGNORECASE
    "to\u212Aen=abc",  # KELVIN SIGN matches 'k'
    "Pass\u0130d=abc",  # not a secret key; must still be left alone
]


def _anonymize(message: str) -> str:
    row = {"timestamp": "2026-01-01 00:00:00.000", "severity": "INFO", "message": message,
           "hostname": "leaf-1.internal", "role": "LEAF", "source": "memsql.log"}
    seen = []
    anonymize_report({"cluster_overview": {}}, log_rows=lambda: iter([dict(row)]), write_timeline=lambda rows: seen.extend(rows))
    return seen[0]["message"]


@pytest.mark.parametrize(
    ("message", "must_not_contain"),
    [
        ("password=hunter2 retry", "hunter2"),
        ("api_key: abc123 token=xyz", "abc123"),
        ('{"secret": "s3cr3t", "ok": 1}', "s3cr3t"),
        ("contact ops@example.com now", "ops@example.com"),
        ("peer 10.1.2.3 unreachable", "10.1.2.3"),
        ("arn:aws:iam::123456789012:role/Admin denied", "123456789012"),
        ("pa\u017f\u017fword=hunter2", "hunter2"),
        ("to\u212Aen=abc", "abc"),
        ("host=leaf-1.internal ready", "leaf-1.internal"),
    ],
)
def test_prefilter_never_skips_a_redaction(message, must_not_contain):
    assert must_not_contain not in _anonymize(message)


def test_text_without_trigger_words_is_returned_unchanged():
    assert _anonymize("plain message with nothing sensitive at all") == "plain message with nothing sensitive at all"


def test_may_match_is_exact_for_ascii_and_conservative_for_unicode():
    assert _may_match("Hostname=A", ("host",)) is True
    assert _may_match("nothing here", ("host", "node")) is False
    assert _may_match("\u212Ay", ("key",)) is True  # non-ASCII: always run the full scan
