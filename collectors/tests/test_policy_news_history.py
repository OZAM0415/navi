import hashlib
import json
from datetime import date, timedelta
from io import BytesIO
from urllib.error import HTTPError

import pytest

from nabi_collector.config import PolicyNewsSettings
from nabi_collector.policy_news import PolicyNewsError
from nabi_collector.policy_news_history import Probe, approval, inspect_response

END = date(2026, 12, 4)
SETTINGS = PolicyNewsSettings("fixture", "unusable")
HTTP_SETTINGS = PolicyNewsSettings("https://apis.data.go.kr/1371000/policyNewsService2", "synthetic-test-secret")


def response(first, last, *, declared=None):
    days = [first + timedelta(days=offset) for offset in range((last - first).days + 1)]
    items = "".join(
        f"<NewsItem><NewsItemId>{day:%Y%m%d}</NewsItemId><Title>T</Title>"
        f"<KoglType>1</KoglType><ApproveDate>{day:%m/%d/%Y} 10:12:13</ApproveDate>"
        "<OriginalUrl>https://www.korea.kr/show</OriginalUrl><Content>excluded</Content></NewsItem>"
        for day in days
    )
    return (
        "<response><header><resultCode>00</resultCode></header>"
        f"<body><totalCount>{len(days) if declared is None else declared}</totalCount>{items}</body></response>"
    ).encode()


def test_preserves_source_date_and_distinguishes_offset():
    assert approval("12/04/2026 12:01:55") == (END, "second", False)
    assert approval("2026-12-04T00:12+09:00") == (END, "minute", True)
    assert approval("2026-12-04") == (END, "day", False)
    with pytest.raises(PolicyNewsError):
        approval("2026-12-99")


def test_mismatched_day_and_explicit_empty_response():
    summary, _, issue = inspect_response(response(END, END), END - timedelta(days=1), END - timedelta(days=1))
    assert summary["out_of_range_count"] == 1 and issue == "response_date_or_identity_unverified"
    zero = b"<response><header><resultCode>00</resultCode></header><body><totalCount>0</totalCount></body></response>"
    summary, eligible, issue = inspect_response(zero, END, END)
    assert summary["status"] == "source_reported_zero" and not eligible and issue is None


def test_window_budget_repeat_and_idempotence_without_network(tmp_path, monkeypatch):
    requested = []

    def simulated(_, first, last, *, audit):
        requested.append((first, last))
        return response(first, last)

    monkeypatch.setattr("nabi_collector.policy_news_history._download", simulated)
    Probe(tmp_path, END, SETTINGS).run(1, None, 0)
    with pytest.raises(PolicyNewsError, match="account_quota_not_confirmed"):
        Probe(tmp_path, END, SETTINGS).run(2, 20, 0)
    Probe(tmp_path, END, SETTINGS).run(2, 1000, 1)
    Probe(tmp_path, END, SETTINGS).run(2, 1000, 1)
    assert len(requested) == 32
    files = list((tmp_path / "bronze").rglob("*.jsonl"))
    assert len(files) == 28
    assert all("excluded" not in path.read_text() for path in files)


def test_incomplete_response_is_counted_and_blocks_more_calls(tmp_path, monkeypatch):
    requested = []

    def mismatch(_, first, last, *, audit):
        requested.append((first, last))
        return response(first, last, declared=2)

    monkeypatch.setattr("nabi_collector.policy_news_history._download", mismatch)
    with pytest.raises(PolicyNewsError, match="incomplete_response"):
        Probe(tmp_path, END, SETTINGS).run(1, None, 0)
    with pytest.raises(PolicyNewsError, match="unresolved_previous_attempt"):
        Probe(tmp_path, END, SETTINGS).run(1, None, 0)
    assert len(requested) == 1
    log = (tmp_path / "calls.jsonl").read_text()
    assert '"declared_count": 2' in log and '"returned_count": 1' in log


def test_transport_and_publish_diagnostics_omit_payload(tmp_path, monkeypatch):
    body = response(END - timedelta(days=1), END).replace(b"<KoglType>1</KoglType>", b"<KoglType>4</KoglType>", 1)

    class Reply(BytesIO):
        status = 200

    class Opener:
        def open(self, request, timeout):
            return Reply(body)

    monkeypatch.setattr("nabi_collector.policy_news.build_opener", lambda *args: Opener())
    probe = Probe(tmp_path, END, HTTP_SETTINGS)
    result = probe.query(1, "first", END - timedelta(days=1), END)
    assert (result["start"], result["end"]) == ("2026-12-03", "2026-12-04")
    assert result["http_status"] == 200 and result["response_sha256"] == hashlib.sha256(body).hexdigest()
    assert (result["declared_count"], result["returned_count"]) == (2, 2)
    assert (result["rights_filtered_count"], result["deduplicated_count"]) == (1, 1)
    assert (result["bronze_published_count"], result["bronze_collection_count"], result["bronze_status"]) == (1, 1, "published")
    assert probe.query(1, "range", END - timedelta(days=1), END)["bronze_published_count"] == 0
    ledger = probe.path.read_text()
    assert "synthetic-test-secret" not in ledger and "excluded" not in ledger and "www.korea.kr" not in ledger


def test_http_failure_preserves_unknown_counts_and_legacy_stop(tmp_path, monkeypatch):
    class Opener:
        def open(self, request, timeout):
            raise HTTPError(request.full_url, 429, "upstream-raw-private-message", {}, None)

    monkeypatch.setattr("nabi_collector.policy_news.build_opener", lambda *args: Opener())
    with pytest.raises(PolicyNewsError, match="http_429"):
        Probe(tmp_path, END, HTTP_SETTINGS).query(1, "first", END, END)
    path = tmp_path / "calls.jsonl"
    lines = path.read_bytes()
    report = json.loads(lines.splitlines()[-1])
    assert report["error"] == "http_429" and report["http_status"] == 429 and report["bronze_published_count"] == 0
    assert all(report[name] is None for name in ("declared_count", "returned_count", "response_sha256", "deduplicated_count"))
    assert b"upstream-raw-private-message" not in lines and b"synthetic-test-secret" not in lines
    legacy = b'\n'.join((lines.splitlines()[0], b'{"event":"result","end_day":"2026-12-04","label":"first","error":"incomplete_response"}')) + b'\n'
    path.write_bytes(legacy)
    with pytest.raises(PolicyNewsError, match="unresolved_previous_attempt"):
        Probe(tmp_path, END, HTTP_SETTINGS)
    assert path.read_bytes() == legacy


def test_duplicate_response_reports_unique_count_without_publishing(tmp_path, monkeypatch):
    payload = response(END - timedelta(days=1), END).replace(b"<NewsItemId>20261203", b"<NewsItemId>20261204")
    monkeypatch.setattr("nabi_collector.policy_news_history._download", lambda *args, **kwargs: payload)
    with pytest.raises(PolicyNewsError, match="response_date_or_identity_unverified"):
        Probe(tmp_path, END, SETTINGS).query(1, "first", END - timedelta(days=1), END)
    row = json.loads((tmp_path / "calls.jsonl").read_text().splitlines()[-1])
    assert (row["returned_count"], row["rights_filtered_count"], row["deduplicated_count"]) == (2, 2, 1)
    assert row["bronze_published_count"] == 0 and not (tmp_path / "bronze").exists()
