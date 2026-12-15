"""Exercise forward collection and local-only reconciliation with synthetic responses."""

import json
import sys
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from analysis import event_catalog
from analysis.events import digest
from collectors.nabi_collector import policy_news, policy_news_history
from collectors.nabi_collector.storage import CollectionStorage
from jobs import operations_runner
from jobs import operations_collection as collection
from jobs.operations_runner import Runner


@pytest.fixture
def forward(tmp_path, monkeypatch):
    class Clock(datetime):
        current = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)

        @classmethod
        def now(cls, zone):
            return cls.current.astimezone(zone)

    clock = Clock
    now = clock.current
    slot = now.strftime("%Y%m%d-%H%M")
    approval = tmp_path / "approval.json"
    source = {
        "schema_version": 1, "source": "policy-news", "forward_only": True,
        "evidence_ref": "synthetic:approval", "provider_conditions_ref": "synthetic:provider",
        "effective_from": (now - timedelta(days=1)).isoformat(),
        "expires_at": (now + timedelta(days=1)).isoformat(), "daily_calls": 2,
        "other_account_calls_reserved": 0, "quota_timezone": "UTC",
    }

    def configure(**changes):
        event_catalog.atomic_json(approval, {**source, **changes})

    configure()
    config = SimpleNamespace(collection_approval=approval, collections=tmp_path / "data", state_root=tmp_path / "state")
    receipt = config.state_root / "collection-receipts" / f"{slot}.json"
    storage = CollectionStorage(config.collections, "policy-news", f"policy-news-forward-{slot}")
    calls = []
    case = SimpleNamespace(clock=clock, configure=configure, storage=storage, receipt=receipt, calls=calls, license_code="1",
                           extra_xml="",
                           state_root=config.state_root,
                           source_empty=False)

    def receive(_, day, audit):
        calls.append(day)
        items = "" if case.source_empty else (
            "<NewsItem><NewsItemId>fixture</NewsItemId><Title>Synthetic title</Title>"
            "<OriginalUrl>https://www.korea.kr/article</OriginalUrl>"
            f"<ApproveDate>{day.isoformat()}</ApproveDate><KoglType>{case.license_code}</KoglType>"
            f"{case.extra_xml}</NewsItem>"
        )
        body = (
            "<response><header><resultCode>00</resultCode></header><body>"
            f"<totalCount>{int(bool(items))}</totalCount>{items}</body></response>"
        ).encode()
        audit.http_status = 200
        audit.response_sha256 = sha256(body).hexdigest()
        return body

    def invoke(runner, job, started):
        runner._record(started, attempt=True)
        with monkeypatch.context() as transport:
            transport.setattr(sys, "argv", ["jobs.operations_collection", *job.command[4:]])
            transport.setattr(collection, "_download", receive)
            try:
                collection.main()
            except SystemExit as result:
                return result.code, "child_exit", None
        return 0, "child_exit", None

    def run():
        with Runner(config.state_root, "collect", "real", clock=lambda: clock.current, emit=lambda _: None) as runner:
            code = collection.collect(config, runner)
            return code, json.loads((runner.root / "collect/latest.json").read_bytes())

    case.run = run
    monkeypatch.setenv("NABI_POLICY_NEWS_END_POINT", "https://example.invalid")
    monkeypatch.setenv("NABI_POLICY_NEWS_SERVICE_KEY", "synthetic-token")
    monkeypatch.setattr(collection, "datetime", clock)
    monkeypatch.setattr(Runner, "_invoke", invoke)
    return case


def interrupt_completion(monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("synthetic interruption before Collector completion")

    monkeypatch.setattr(CollectionStorage, "write_completion", fail)


@pytest.mark.parametrize("legacy", [True, False])
def test_forward_reuses_old_and_extended_payload_without_fetch(forward, monkeypatch, legacy):
    forward.extra_xml = "<SubTitle1>가</SubTitle1><SubTitle3>나 &amp; 다</SubTitle3>"

    def legacy_records(items):
        for record in policy_news._eligible_records(items):
            yield replace(record, payload={k: v for k, v in record.payload.items() if not k.startswith("SubTitle")})

    with monkeypatch.context() as writer:
        if legacy:
            writer.setattr(policy_news_history, "_eligible_records", legacy_records)
        assert forward.run()[0] == 0
    bronze = next(forward.storage.bronze_dir.glob("*/*.jsonl"))
    row = json.loads(bronze.read_bytes())
    payload = json.loads(row["payload"])
    slots = {k: v for k, v in payload.items() if k.startswith("SubTitle")}
    assert slots == ({} if legacy else {"SubTitle1": "가", "SubTitle2": None, "SubTitle3": "나 & 다"})
    saved = {p: p.read_bytes() for p in (bronze, forward.receipt, forward.storage.completion_path)}
    assert forward.run()[1]["reason"] == "verified_completion"
    assert len(forward.calls) == 1
    assert all(p.read_bytes() == data for p, data in saved.items())


def test_forward_budget_applies_to_another_slot(forward):
    forward.configure(daily_calls=1)
    assert forward.run()[0] == 0
    forward.clock.current += timedelta(minutes=30)
    code, row = forward.run()
    assert code == 78 and row["reason"] == "collection_budget_reached"
    assert len(forward.calls) == 1


def test_interrupted_after_response_before_bronze_does_not_repeat_request(forward, monkeypatch):
    def stop_before_publish(*args, **kwargs):
        raise OSError("synthetic interruption")

    with monkeypatch.context() as stop:
        stop.setattr(CollectionStorage, "publish_records", stop_before_publish)
        assert forward.run()[0] == 1
    evidence = json.loads(forward.receipt.read_bytes())
    assert evidence["eligible_count"] == 1 and evidence["response_ref"]
    assert forward.run()[0] == 78
    assert forward.storage.recover_completion() is None and forward.storage.read_completion() is None
    assert len(forward.calls) == 1


def test_failed_subtitle_is_not_stored_as_empty(forward, tmp_path, capsys):
    forward.extra_xml = (
        "<DataContents>omit-body</DataContents><ModifyId>omit-editor</ModifyId>"
        "<SubTitle1><![CDATA[<img src='omit-image'><script>omit-script]]></SubTitle1>"
    )
    assert forward.run()[0] == 1
    assert json.loads(forward.receipt.read_bytes())["reason"] == "invalid_subtitle"
    assert forward.storage.recover_completion() is None and forward.storage.read_completion() is None
    captured = capsys.readouterr()
    for marker in ("omit-", "synthetic-token"):
        assert marker not in captured.out + captured.err
        assert all(marker.encode() not in f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())


def test_collection_recovers_completion_after_expiry_and_repeated_interruption(forward, monkeypatch):
    forward.extra_xml = "<SubTitle1><b>복구</b></SubTitle1>"
    publish_records = CollectionStorage.publish_records
    expires = forward.clock.current + timedelta(seconds=1)
    forward.configure(expires_at=expires.isoformat())

    def publish_then_expire(*args, **kwargs):
        result = publish_records(*args, **kwargs)
        forward.clock.current = expires
        return result

    with monkeypatch.context() as faults:
        faults.setattr(CollectionStorage, "publish_records", publish_then_expire)
        code, row = forward.run()
    assert code == 1 and row["status"] == "failed"
    assert forward.storage.read_completion() is None
    assert forward.storage.recover_completion() is not None
    bronze = next(forward.storage.bronze_dir.glob("*/*.jsonl"))
    original = bronze.read_bytes()
    assert json.loads(json.loads(original)["payload"])["SubTitle1"] == "복구"
    code, row = forward.run()
    assert code == 78 and row["reason"] == "collection_approval_unavailable"
    assert forward.storage.read_completion() is None

    forward.configure()
    with monkeypatch.context() as faults:
        interrupt_completion(faults)
        for _ in range(2):
            code, row = forward.run()
            assert code == 78 and row["status"] == "blocked" and row["reason"] == "collection_completion_unavailable"
            assert forward.storage.read_completion() is None
    code, row = forward.run()
    assert code == 0 and row["reason"] == "recovered_artifact" and row["attempt"] == 1
    assert forward.storage.read_completion().record_count == 1
    assert forward.run()[1]["reason"] == "verified_completion"
    assert len(forward.calls) == 1 and bronze.read_bytes() == original


@pytest.mark.parametrize("corruption, reason", [
    ("slot", "collection_evidence_invalid"),
    ("collection_id", "collection_evidence_invalid"),
    ("request", "collection_evidence_invalid"),
    ("attempt", "collection_evidence_invalid"),
    ("response", "collection_response_unverified"),
    ("response_digest", "collection_response_unverified"),
    ("response_count", "collection_response_unverified"),
    ("legacy", "collection_bronze_unverified"),
    ("bronze_bytes", "collection_bronze_unverified"),
    ("replaced_with_new_digest", "collection_bronze_unverified"),
    ("replaced_with_equal_count", "collection_bronze_unverified"),
])
def test_collection_blocks_recovery_without_exact_request_response_and_bronze_evidence(
    forward, monkeypatch, corruption, reason,
):
    with monkeypatch.context() as faults:
        interrupt_completion(faults)
        assert forward.run()[0] == 1
    evidence = json.loads(forward.receipt.read_bytes())
    bronze = next(forward.storage.bronze_dir.glob("*/*.jsonl"))
    if corruption == "slot":
        evidence["slot"] = "20001201-1530"
    elif corruption == "collection_id":
        evidence["collection_id"] = "policy-news-forward-20001201-1530"
    elif corruption == "request":
        evidence.pop("approval_id")
    elif corruption == "attempt":
        evidence["attempt_id"] = "f" * 32
    elif corruption == "response":
        evidence["response_sha256"] = None
    elif corruption == "response_digest":
        evidence["response_sha256"] = "f" * 64
    elif corruption == "response_count":
        evidence["declared_count"] = 2
    elif corruption == "legacy":
        evidence.pop("bronze_sha256", None)
    elif corruption == "bronze_bytes":
        bronze.write_bytes(bronze.read_bytes() + b"\n")
    else:
        bronze.write_bytes(bronze.read_bytes().replace(b"Synthetic title", b"Altered content"))
        if corruption == "replaced_with_new_digest":
            evidence["bronze_sha256"] = sha256(bronze.read_bytes()).hexdigest()
    forward.receipt.write_text(json.dumps(evidence))

    code, row = forward.run()
    assert code == 78 and row["status"] == "blocked" and row["reason"] == reason
    assert forward.storage.read_completion() is None
    assert len(forward.calls) == 1


def test_collection_recovers_after_marker_rename_without_rewriting_it(forward, monkeypatch):
    write_completion = CollectionStorage.write_completion

    def write_then_interrupt(*args, **kwargs):
        write_completion(*args, **kwargs)
        raise OSError("synthetic interruption after Collector completion rename")

    with monkeypatch.context() as faults:
        faults.setattr(CollectionStorage, "write_completion", write_then_interrupt)
        assert forward.run()[0] == 1
    assert forward.storage.read_completion().record_count == 1
    marker = forward.storage.completion_path.read_bytes()
    interrupt_completion(monkeypatch)
    code, row = forward.run()
    assert code == 0 and row["reason"] == "recovered_artifact"
    assert forward.storage.completion_path.read_bytes() == marker
    assert len(forward.calls) == 1


def test_collection_pauses_on_corrupted_canonical_completion_without_rewriting_it(forward):
    assert forward.run()[0] == 0
    marker = forward.storage.completion_path
    marker.write_bytes(b"{")
    code, row = forward.run()
    assert code == 78 and row["reason"] == "collection_completion_unverified"
    assert marker.read_bytes() == b"{" and len(forward.calls) == 1


def test_collection_recovers_previous_slot_before_sending_new_slot(forward, monkeypatch):
    with monkeypatch.context() as faults:
        interrupt_completion(faults)
        assert forward.run()[0] == 1
    assert forward.storage.read_completion() is None
    forward.clock.current += timedelta(minutes=30)
    assert forward.run()[0] == 0
    assert forward.storage.read_completion().record_count == 1
    assert len(forward.calls) == 2


def test_collection_pauses_when_durable_attempt_and_input_reservation_disagree(forward, monkeypatch):
    with monkeypatch.context() as faults:
        interrupt_completion(faults)
        assert forward.run()[0] == 1
    reservation, = forward.state_root.glob("v1/real/collect/collect/inputs/*.json")
    record = json.loads(reservation.read_bytes())
    reservation.write_text(json.dumps({**record, "attempt_id": "f" * 32}))
    code, row = forward.run()
    assert code == 78 and row["reason"] == "collection_reservation_unverified"
    assert forward.storage.read_completion() is None
    assert len(forward.calls) == 1


@pytest.mark.parametrize("local_state", ["response", "reservation"])
def test_collection_does_not_reserve_new_attempt_when_slot_has_state_without_attempt_history(forward, local_state):
    job = forward.state_root / "v1" / "real" / "collect" / "collect"
    input_ref = digest(["policy-news", forward.receipt.stem])
    existing = forward.receipt if local_state == "response" else job / "inputs" / f"{input_ref}.json"
    existing.parent.mkdir(parents=True)
    existing.write_text("{}")

    code, row = forward.run()
    assert code == 78 and row["reason"] == "collection_reservation_unverified"
    assert not list((job / "attempts").glob("*.json"))
    assert existing.read_text() == "{}" and not forward.calls


def test_collection_checks_collection_approval_at_completion_rename_during_recovery(forward, monkeypatch):
    with monkeypatch.context() as faults:
        interrupt_completion(faults)
        assert forward.run()[0] == 1
    expires = forward.clock.current + timedelta(seconds=1)
    forward.configure(expires_at=expires.isoformat())
    sync = collection.fsync_directory

    def expire_during_verification(path):
        sync(path)
        if path == forward.storage.bronze_dir:
            forward.clock.current = expires

    with monkeypatch.context() as faults:
        faults.setattr(collection, "fsync_directory", expire_during_verification)
        code, row = forward.run()
        assert code == 78 and row["reason"] == "collection_approval_unavailable"
    assert forward.storage.read_completion() is None
    forward.configure()
    assert forward.run()[0] == 0
    assert forward.storage.read_completion().record_count == 1
    assert len(forward.calls) == 1


def interrupt_after_completion(monkeypatch):
    write_completion = CollectionStorage.write_completion

    def write_then_interrupt(*args, **kwargs):
        write_completion(*args, **kwargs)
        raise OSError("synthetic interruption after Collector completion rename")

    monkeypatch.setattr(CollectionStorage, "write_completion", write_then_interrupt)


def test_collection_rechecks_collection_approval_after_syncing_an_existing_marker(forward, monkeypatch):
    with monkeypatch.context() as faults:
        interrupt_after_completion(faults)
        assert forward.run()[0] == 1
    marker = forward.storage.completion_path.read_bytes()
    expires = forward.clock.current + timedelta(seconds=1)
    forward.configure(expires_at=expires.isoformat())
    sync = collection.fsync_directory

    def expire_while_syncing(path):
        sync(path)
        if path == forward.storage.bronze_dir:
            forward.clock.current = expires

    with monkeypatch.context() as faults:
        faults.setattr(collection, "fsync_directory", expire_while_syncing)
        code, row = forward.run()
    assert (code, row["status"], row["reason"]) == (78, "blocked", "collection_approval_unavailable")
    assert forward.storage.completion_path.read_bytes() == marker
    forward.configure()
    assert forward.run()[1]["reason"] == "recovered_artifact"
    assert len(forward.calls) == 1


def observe_ledger_stage(monkeypatch, observe):
    original_stage = event_catalog.stage_json

    @contextmanager
    def stage(path, value, **kwargs):
        with original_stage(path, value, **kwargs) as staged:
            if value.get("job") == "collect" and value.get("receipt") and value["exit_code"] == 0:
                observe()
            yield staged

    monkeypatch.setattr(event_catalog, "stage_json", stage)
    monkeypatch.setattr(operations_runner, "stage_json", stage, raising=False)


@pytest.mark.parametrize(("prior", "restored"), [
    ("initial", "recovered_artifact"),
    ("missing_marker", "recovered_artifact"),
    ("marker_interrupted", "recovered_artifact"),
    ("upper_completion_interrupted", "recovered_artifact"),
    ("upper_replication_interrupted", "recovered_artifact"),
    ("existing_success", "verified_completion"),
    ("empty", "recovered_artifact"),
])
def test_collection_rechecks_collection_approval_at_the_staged_success_commit(forward, monkeypatch, prior, restored):
    history = {}
    with monkeypatch.context() as faults:
        if prior == "missing_marker":
            interrupt_completion(faults)
            assert forward.run()[0] == 1
        elif prior == "marker_interrupted":
            interrupt_after_completion(faults)
            assert forward.run()[0] == 1
        elif prior == "upper_completion_interrupted":
            def interrupt_upper_completion():
                raise OSError("synthetic interruption before upper completion publication")

            observe_ledger_stage(faults, interrupt_upper_completion)
            with pytest.raises(OSError, match="before upper completion publication"):
                forward.run()
        elif prior == "upper_replication_interrupted":
            replace = operations_runner.os.replace

            def interrupt_replication(staged, destination):
                if (Path(destination).parent.name == "inputs"
                        and json.loads(Path(staged).read_bytes())["status"] == "succeeded"):
                    raise OSError("synthetic interruption after first upper completion rename")
                replace(staged, destination)

            faults.setattr(operations_runner.os, "replace", interrupt_replication)
            with pytest.raises(OSError, match="after first upper completion rename"):
                forward.run()
            attempt, = forward.state_root.glob("v1/real/collect/collect/attempts/*.json")
            history[attempt] = attempt.read_bytes()
            assert json.loads(history[attempt])["status"] == "succeeded"
        elif prior == "existing_success":
            assert forward.run()[0] == 0
        elif prior == "empty":
            forward.source_empty = True
    expires = forward.clock.current + timedelta(seconds=1)
    forward.configure(expires_at=expires.isoformat())
    last_success = forward.state_root / "v1/real/collect/collect/last-success.json"
    historical = last_success.read_bytes() if last_success.exists() else None

    def expire_at_commit():
        forward.clock.current = expires

    with monkeypatch.context() as faults:
        observe_ledger_stage(faults, expire_at_commit)
        code, row = forward.run()
    assert (code, row["status"], row["reason"]) == (78, "blocked", "collection_approval_unavailable")
    assert all(path.read_bytes() == record for path, record in history.items())
    assert (last_success.read_bytes() if last_success.exists() else None) == historical
    if prior != "empty":
        assert forward.storage.read_completion().record_count == 1
    forward.configure()
    assert forward.run()[1]["reason"] == restored
    assert len(forward.calls) == 1


def test_collection_holds_source_lock_until_success_is_durable(forward, monkeypatch):
    checked = []

    def attempt_second_writer():
        with pytest.raises(BlockingIOError):
            with forward.storage.lock_source():
                pass
        checked.append(True)

    observe_ledger_stage(monkeypatch, attempt_second_writer)
    assert forward.run()[1]["status"] == "succeeded"
    assert checked and len(forward.calls) == 1


@pytest.mark.parametrize("state", ["published", "source_empty", "filtered_empty"])
def test_collection_reuses_only_verified_receipt_for_its_own_slot(forward, state):
    forward.source_empty = state == "source_empty"
    if state == "filtered_empty":
        forward.license_code = "4"

    code, row = forward.run()
    assert code == 0 and row["receipt"] == {"status": state, "documents": int(state == "published")}
    assert forward.run()[1]["reason"] == "verified_completion"
    assert len(forward.calls) == 1
    evidence = json.loads(forward.receipt.read_bytes())
    if state == "published":
        assert forward.storage.read_completion().record_count == 1
        bronze = next(forward.storage.bronze_dir.glob("*/*.jsonl"))
        assert evidence["bronze_sha256"] == sha256(bronze.read_bytes()).hexdigest()
        evidence.pop("bronze_sha256")
    else:
        assert forward.storage.read_completion() is None
        evidence["returned_count"] = 2
    forward.receipt.write_text(json.dumps(evidence))
    assert forward.run()[0] == 78
    assert len(forward.calls) == 1
