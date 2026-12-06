import json

import pytest

from collectors.nabi_collector import runner
from collectors.nabi_collector.collection_runs import Window
from collectors.nabi_collector.policy_news import IncompleteResponse, audited_records
from collectors.nabi_collector.sources import MockCollector
from collectors.nabi_collector.storage import CollectionStorage
from jobs.batch.collection_coverage import measure, publish

WINDOW = Window("mock", "mock", "fixture", "published_at", "2025-01-15T00:00:00Z", "2025-01-16T00:00:00Z", "backfill")
EVIDENCE = "fixture/request-1"


def xml(declared, returned):
    restricted = "<NewsItem><KoglType>4</KoglType></NewsItem>"
    return (f"<response><header><resultCode>00</resultCode></header><body><totalCount>{declared}</totalCount>"
            + restricted * returned + "</body></response>").encode()


@pytest.mark.parametrize(("declared", "returned", "expected", "observed"), [
    (12, 10, "partial", None), (12, 12, "filtered_empty", 0), (0, 0, "source_empty", 0),
])
def test_response_states(tmp_path, declared, returned, expected, observed):
    def receive(audit):
        return audited_records(xml(declared, returned), audit)

    def collect():
        return runner.run_collection(MockCollector(), tmp_path, "example", window=WINDOW,
                                     receive=receive, completeness_ref=EVIDENCE)

    if expected == "partial":
        with pytest.raises(IncompleteResponse):
            collect()
    else:
        assert collect().status == "empty"
        assert collect().status == "already_completed"
    result = measure(tmp_path, WINDOW)
    assert (result["status"], result["observed_count"]) == (expected, observed)
    assert len(result["attempt_refs"]) == 1
    assert not list((tmp_path / "bronze").rglob("*.jsonl"))


def test_success_and_idempotent_coverage(tmp_path):
    data = tmp_path / "data"
    for status in ("published", "already_completed"):
        result = runner.run_collection(MockCollector(), data, "example", window=WINDOW, completeness_ref=EVIDENCE)
        assert result.status == status
    report = measure(data, WINDOW)
    assert (report["status"], report["observed_count"], len(report["attempt_refs"])) == ("complete", 2, 1)
    output = publish(tmp_path / "coverage", report)
    assert publish(tmp_path / "coverage", report) == output
    assert json.loads(output.read_bytes())["observed_count"] == 2


def test_distinguishes_failed_not_collected_and_unknown(tmp_path):
    def fail(_):
        raise OSError("fixture failure")

    assert measure(tmp_path, WINDOW)["status"] == "not_collected"
    with pytest.raises(OSError):
        runner.run_collection(MockCollector(), tmp_path, "attempted", window=WINDOW, receive=fail)
    result = measure(tmp_path, WINDOW)
    assert (result["status"], result["observed_count"]) == ("failed", None)
    isolated = tmp_path / "unknown"
    runner.run_collection(MockCollector(), isolated, "unverified", window=WINDOW)
    unknown = measure(isolated, WINDOW)
    assert (unknown["status"], unknown["observed_count"]) == ("unknown", None)


def test_resumes_after_bronze_publish_and_reuses_original_attempt(tmp_path, monkeypatch):
    with monkeypatch.context() as fault:
        def fail_completion(*_):
            raise RuntimeError("injected after Bronze publication")
        fault.setattr(CollectionStorage, "write_completion", fail_completion)
        with pytest.raises(RuntimeError, match="injected"):
            runner.run_collection(MockCollector(), tmp_path, "example", window=WINDOW, completeness_ref=EVIDENCE)
    pending = measure(tmp_path, WINDOW)
    assert pending["status"] == "unknown"
    files = list((tmp_path / "bronze").rglob("*.jsonl"))
    assert len(files) == 1
    before = files[0].read_bytes()

    def no_fetch(_):
        pytest.fail("recovery must read the original Bronze and response evidence")

    result = runner.run_collection(MockCollector(), tmp_path, "example", window=WINDOW, receive=no_fetch)
    assert result.status == "recovered"
    final = measure(tmp_path, WINDOW)
    assert (final["status"], final["observed_count"], final["attempt_refs"]) == (
        "complete", 2, pending["attempt_refs"],
    )
    assert files[0].read_bytes() == before


def test_retries_use_confirmed_counts_without_summing(tmp_path):
    calls = []

    def transient(audit):
        calls.append(audit)
        if len(calls) == 1:
            raise OSError("temporary")
        audit.declared_count = audit.returned_count = 2
        return MockCollector().collect()

    with pytest.raises(OSError):
        runner.run_collection(MockCollector(), tmp_path, "example", window=WINDOW, receive=transient)
    runner.run_collection(MockCollector(), tmp_path, "example", window=WINDOW,
                          receive=transient, completeness_ref=EVIDENCE)
    final = measure(tmp_path, WINDOW)
    assert (final["status"], final["observed_count"], len(final["attempt_refs"])) == ("complete", 2, 2)


def test_legacy_completion_cannot_prove_coverage(tmp_path):
    runner.run_collection(MockCollector(), tmp_path, "legacy")
    runner.run_collection(MockCollector(), tmp_path, "legacy", window=WINDOW, completeness_ref=EVIDENCE)
    assert measure(tmp_path, WINDOW)["status"] == "unknown"


def test_out_of_scope_clock_cannot_prove_coverage(tmp_path):
    window = Window("mock", "mock", "fixture", "collected_at", WINDOW.window_start, WINDOW.window_end, "backfill")
    runner.run_collection(MockCollector(), tmp_path, "late-collection", window=window, completeness_ref=EVIDENCE)
    result = measure(tmp_path, window)
    assert (result["status"], result["observed_count"]) == ("partial", None)
