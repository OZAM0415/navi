from datetime import date, timedelta

import pytest

from nabi_collector.config import PolicyNewsSettings
from nabi_collector.policy_news import PolicyNewsError
from nabi_collector.policy_news_history import Probe, approval, inspect_response

END = date(2026, 12, 4)
SETTINGS = PolicyNewsSettings("fixture", "unusable")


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

    def simulated(_, first, last):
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

    def mismatch(_, first, last):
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
