"""Budget one explicitly approved forward-only policy-news request per slot."""

import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from datetime import UTC, date, datetime
from functools import partial
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

from ai.consumer import HandoffRejected, guarded_opener
from analysis.event_catalog import atomic_json
from analysis.events import digest, utc
from analysis.search_contract import HASH, checksum, fsync_directory
from analysis.source_rights import RightsStore, nonempty
from collectors.nabi_collector.config import policy_news_settings
from collectors.nabi_collector.policy_news import PolicyNewsError, ResponseAudit, _download
from collectors.nabi_collector.policy_news_history import SnapshotCollector, inspect_response
from collectors.nabi_collector.runner import run_collection
from collectors.nabi_collector.storage import CollectionStorage, Completion
from jobs.operations_pipeline import EXPECTED, read
from jobs.operations_runner import BeforeCommit, Job

SOURCE = "policy-news"
METADATA = ("source_record_id", "title", "canonical_url", "publisher", "license_code", "approve_date_raw", "ministry_code")
EMPTY_STATUSES = ("source_empty", "filtered_empty")
RESPONSE_COUNTS = ("declared_count", "returned_count", "eligible_count", "rights_filtered_count", "deduplicated_count")


class CollectionUnverified(ValueError):
    """A reserved slot lacks enough local evidence to declare it complete."""


class CollectionRightsUnavailable(PermissionError):
    """The current collection policy does not authorize the operation."""


def approved(path, at):
    approval = read(path)
    minutes = approval.get("slot_minutes", 30)
    cleared = approval.get("resume_after_attempts", [])
    if (type(approval.get("schema_version")) is not int or approval["schema_version"] != 1
            or approval.get("source") != SOURCE or approval.get("forward_only") is not True
            or not all(nonempty(approval.get(field)) for field in ("evidence_ref", "provider_conditions_ref"))
            or not datetime.fromisoformat(utc(approval["effective_from"])) <= at
                < datetime.fromisoformat(utc(approval["expires_at"]))
            or type(approval.get("daily_calls")) is not int or type(approval.get("other_account_calls_reserved")) is not int
            or not 0 <= approval["other_account_calls_reserved"] < 1000
            or not 1 <= approval["daily_calls"] <= 1000 - approval["other_account_calls_reserved"]
            or type(minutes) is not int or not 1 <= minutes <= 60 or 60 % minutes
            or not isinstance(cleared, list) or not all(nonempty(value) for value in cleared)):
        raise ValueError("Collection approval is absent, expired or invalid")
    # The provider's verified quota/date zone is supplied explicitly by the approved configuration.
    return approval, ZoneInfo(approval["quota_timezone"])


def require_rights(rights, at):
    if any(rights.decide("real", SOURCE, None, None, purpose, METADATA, at=at).status != "allowed"
           for purpose in ("collect", "persist_metadata")):
        raise CollectionRightsUnavailable("policy_news_collection_rights_unavailable")
    # The API response is fetched in whole-day batches. Pause on item exceptions for review.
    if any(rule["dataset"] == "real" and rule["source"] == SOURCE and "doc_id" in rule
           and datetime.fromisoformat(rule["effective_from"]) <= at for rule in rights.policies):
        raise CollectionRightsUnavailable("policy_news_collection_has_document_exceptions")


def permit(store, at):
    with store.locked(read_only=True, blocking=False):
        require_rights(store.load(), at)


@contextmanager
def rights_guard(store):
    with store.locked(read_only=True, blocking=False):
        rights = store.load()

        def check():
            require_rights(rights, datetime.now(UTC))

        check()
        yield check


def is_checksum(value: object) -> bool:
    return isinstance(value, str) and HASH.fullmatch(value) is not None


def checked_reservation(path: Path, input_ref: str) -> dict:
    required = {"dataset": "real", "lane": "collect", "job": "collect", "input_ref": input_ref, "attempt": 1}
    try:
        reserved = read(path)
        attempt_id = reserved["attempt_id"]
        if path.name != f"{input_ref}.json" or not re.fullmatch(r"[0-9a-f]{32}", attempt_id):
            raise ValueError("Invalid collection reservation identity")
        attempted = read(path.parent.parent / "attempts" / f"{attempt_id}.json")
        required["attempt_id"] = attempt_id
        if any(record.get(key) != value or type(record[key]) is not type(value)
               for record in (reserved, attempted) for key, value in required.items()):
            raise ValueError("Collection reservation does not match the recorded attempt")
    except (OSError, ValueError, TypeError, KeyError):
        raise CollectionUnverified("collection_reservation_unverified") from None
    return reserved


def request_ref(evidence: dict) -> str:
    fields = ("slot", "collection_id", "source_day", "approval_id", "input_ref", "attempt_id")
    return digest([SOURCE, *(evidence.get(field) for field in fields)])


def response_ref(evidence: dict) -> str:
    fields = ("request_ref", "http_status", "response_sha256", *RESPONSE_COUNTS)
    return digest([evidence.get(field) for field in fields])


def bronze_ref(evidence: dict) -> str:
    fields = ("response_ref", "ingest_date", "eligible_count", "bronze_sha256")
    return digest([evidence.get(field) for field in fields])


def collection_evidence(path: Path, slot: str, collection_id: str, reserved: dict) -> dict:
    try:
        evidence = read(path)
        source_day = date.fromisoformat(evidence["source_day"]).isoformat()
        approval_id = evidence["approval_id"]
    except (OSError, ValueError, TypeError, KeyError):
        raise CollectionUnverified("collection_evidence_invalid") from None
    if (evidence.get("slot") != slot or evidence.get("collection_id") != collection_id
            or evidence["source_day"] != source_day or not is_checksum(approval_id)
            or evidence.get("input_ref") != reserved["input_ref"] or evidence.get("attempt_id") != reserved["attempt_id"]
            or evidence.get("request_ref") != request_ref(evidence)):
        raise CollectionUnverified("collection_evidence_invalid")

    counts = [evidence.get(field) for field in RESPONSE_COUNTS]
    if (evidence.get("http_status") != 200 or not is_checksum(evidence.get("response_sha256"))
            or any(type(count) is not int for count in counts)
            or evidence.get("response_ref") != response_ref(evidence)):
        raise CollectionUnverified("collection_response_unverified")
    declared, returned, eligible, filtered, unique = counts
    if declared != returned or not 0 <= eligible <= returned or eligible != filtered or eligible != unique:
        raise CollectionUnverified("collection_response_unverified")
    status = evidence.get("status")
    if eligible == 0 and status != ("filtered_empty" if returned else "source_empty"):
        raise CollectionUnverified("collection_response_unverified")
    if eligible > 0 and status not in ("prepared", "bronze_ready", "failed"):
        raise CollectionUnverified("collection_response_unverified")
    return evidence


def checked_completion(storage: CollectionStorage) -> Completion | None:
    try:
        if storage.completion_path.is_symlink():
            raise ValueError("Expected a local completion record")
        return storage.read_completion()
    except (ValueError, TypeError):
        raise CollectionUnverified("collection_completion_unverified") from None
    except OSError:
        raise CollectionUnverified("collection_completion_unavailable") from None


def _verify_receipt(storage: CollectionStorage, evidence: dict, check: Callable[[], None]) -> dict:
    try:
        bronze = storage.recover_completion()
    except (OSError, ValueError, TypeError):
        raise CollectionUnverified("collection_bronze_unverified") from None
    completion = checked_completion(storage)
    if evidence["status"] in EMPTY_STATUSES:
        if bronze is not None or completion is not None:
            raise CollectionUnverified("collection_bronze_unverified")
        return {"status": evidence["status"], "documents": 0}

    if (bronze is None or not is_checksum(evidence.get("bronze_sha256"))
            or bronze.ingest_date.isoformat() != evidence.get("ingest_date")
            or bronze.record_count != evidence["eligible_count"]
            or evidence.get("bronze_ref") != bronze_ref(evidence)):
        raise CollectionUnverified("collection_bronze_unverified")
    path = storage.bronze_path(bronze.ingest_date)
    if path.is_symlink() or checksum(path) != evidence["bronze_sha256"]:
        raise CollectionUnverified("collection_bronze_unverified")
    fsync_directory(path.parent)
    fsync_directory(storage.bronze_dir)

    if completion is not None and completion != bronze:
        raise CollectionUnverified("collection_completion_unverified")
    try:
        if completion is None:
            storage.write_completion(bronze, check_before_commit=check)
        fsync_directory(storage.completion_path.parent)
        fsync_directory(storage.completion_path.parent.parent)
    except CollectionRightsUnavailable:
        raise
    except OSError:
        raise CollectionUnverified("collection_completion_unavailable") from None
    if checked_completion(storage) != bronze:
        raise CollectionUnverified("collection_completion_unverified")
    return {"status": "published", "documents": bronze.record_count}


@contextmanager
def collection_receipt(
    storage: CollectionStorage, evidence_path: Path, slot: str, store: RightsStore, reservation: Path,
    *, expected_attempt: str | None = None,
) -> Iterator[tuple[dict | None, BeforeCommit | None, str | None]]:
    with ExitStack() as locks:
        try:
            locks.enter_context(storage.lock_source())
            check = locks.enter_context(rights_guard(store))
            reserved = checked_reservation(reservation, digest([SOURCE, slot]))
            if expected_attempt is not None and reserved["attempt_id"] != expected_attempt:
                raise CollectionUnverified("collection_reservation_unverified")
            evidence = collection_evidence(evidence_path, slot, storage.collection_id, reserved)
            receipt = _verify_receipt(storage, evidence, check)
            check()
        except CollectionUnverified as error:
            reason = str(error)
        except CollectionRightsUnavailable:
            reason = "collection_recovery_rights_unavailable"
        except EXPECTED:
            reason = "collection_recovery_unavailable"
        else:
            def check_before_commit() -> str | None:
                try:
                    check()
                except CollectionRightsUnavailable:
                    return "collection_recovery_rights_unavailable"
                return None

            yield receipt, check_before_commit, None
            return
    yield None, None, reason


def collect(config, runner):
    now = runner.clock()
    if config.collection_approval is None:
        return runner.blocked("collect", digest(["collect", "disabled"]), "collection_disabled")["exit_code"]
    store = RightsStore(config.rights)
    try:
        approval, zone = approved(config.collection_approval, now)
    except EXPECTED:
        return runner.blocked("collect", digest(["collect", "approval"]), "collection_approval_unavailable")["exit_code"]
    try:
        permit(store, now)
    except EXPECTED:
        return runner.blocked("collect", digest(["collect", "rights"]), "collection_rights_unavailable")["exit_code"]
    minutes = approval.get("slot_minutes", 30)
    window = now.replace(minute=(now.minute // minutes) * minutes, second=0, microsecond=0)
    day = now.astimezone(zone).date()
    slot = window.strftime("%Y%m%d-%H%M")
    ref = digest([SOURCE, slot])
    receipt_root = config.state_root / "collection-receipts"
    evidence_path = receipt_root / f"{slot}.json"
    storage = CollectionStorage(config.collections, SOURCE, f"policy-news-forward-{slot}")
    job_dir = runner.root / "collect"
    try:
        attempts = [read(path) for path in (job_dir / "attempts").glob("*.json")]
        prior = [row for row in attempts if row["input_ref"] != ref and row["status"] != "succeeded"]
        calls = sum(datetime.fromisoformat(r["started_at"]).astimezone(zone).date() == day for r in attempts)
    except EXPECTED:
        return runner.blocked("collect", ref, "collection_reservation_unverified")["exit_code"]
    for entry in prior:
        if entry["attempt_id"] in approval.get("resume_after_attempts", []):
            continue
        matching = next((path for path in receipt_root.glob("*.json") if digest([SOURCE, path.stem]) == entry["input_ref"]), None)
        if matching:
            previous_store = CollectionStorage(config.collections, SOURCE, f"policy-news-forward-{matching.stem}")
            reservation = job_dir / "inputs" / f"{entry['input_ref']}.json"
            with collection_receipt(previous_store, matching, matching.stem, store, reservation,
                                    expected_attempt=entry["attempt_id"]) as (receipt, _, reason):
                if receipt is not None:
                    continue
                return runner.blocked("collect", ref, reason)["exit_code"]
        return runner.blocked("collect", ref, "previous_collection_unresolved")["exit_code"]
    attempted = any(row["input_ref"] == ref for row in attempts)
    reservation = job_dir / "inputs" / f"{ref}.json"
    if attempted:
        try:
            checked_reservation(reservation, ref)
        except CollectionUnverified as error:
            return runner.blocked("collect", ref, str(error))["exit_code"]
    elif os.path.lexists(reservation) or os.path.lexists(evidence_path):
        return runner.blocked("collect", ref, "collection_reservation_unverified")["exit_code"]
    elif calls >= approval["daily_calls"]:
        return runner.blocked("collect", ref, "collection_budget_reached")["exit_code"]
    command = (sys.executable, "-B", "-m", "jobs.operations_collection", str(config.collection_approval),
               str(config.rights), str(config.collections), slot, day.isoformat(), str(evidence_path),
               str(reservation))
    verification_reason = None

    @contextmanager
    def verify_locked(_):
        nonlocal verification_reason
        with collection_receipt(storage, evidence_path, slot, store, reservation) as (receipt, check, reason):
            verification_reason = reason
            yield receipt, check

    execution = runner.execute(Job("collect", ref, command, verify_locked=verify_locked, timeout=60, attempts=1,
                                   replay_interrupted=False))
    if verification_reason is not None:
        return runner.blocked("collect", ref, verification_reason)["exit_code"]
    return execution["exit_code"]


def one_slot(approval_path, rights, collection, slot, day, evidence_path, receive=None, *, attempt_id=None):
    now = datetime.now(UTC)
    approval, zone = approved(approval_path, now)
    if now.astimezone(zone).date() != day:
        raise ValueError("A new collection must target the current approved provider day")
    store = RightsStore(rights)
    permit(store, now)
    audit = ResponseAudit()
    collection_id = f"policy-news-forward-{slot}"
    storage = CollectionStorage(collection, SOURCE, collection_id)
    approval_id = digest(approval)
    evidence = {"approval_id": approval_id, "slot": slot, "source_day": day.isoformat(), "collection_id": collection_id,
                "input_ref": digest([SOURCE, slot]), "attempt_id": attempt_id, "status": "request_reserved"}
    evidence["request_ref"] = request_ref(evidence)
    evidence_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    reservation = os.open(evidence_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(reservation, "w", encoding="utf-8") as file:
        json.dump(evidence, file)
        file.flush()
        os.fsync(file.fileno())
    fsync_directory(evidence_path.parent)
    fsync_directory(evidence_path.parent.parent)
    guarded_rights = partial(rights_guard, store)
    if receive is None:
        receive = partial(_download, opener=guarded_opener(guarded_rights))
    try:
        if storage.read_completion() is not None or storage.recover_completion() is not None:
            raise PolicyNewsError("collection_slot_requires_reconciliation")
        try:
            body = receive(policy_news_settings(os.environ), day, audit=audit)
        except HandoffRejected as error:
            raise error.error from None
        summary, records, issue = inspect_response(body, day, day, audit)
        if issue:
            raise PolicyNewsError(issue)
        if audit.http_status != 200 or audit.response_sha256 != sha256(body).hexdigest():
            raise PolicyNewsError("collection_response_unverified")
        permit(store, datetime.now(UTC))
        evidence.update(**asdict(audit), eligible_count=len(records), status=(
            "prepared" if records else "filtered_empty" if summary["raw_count"] else "source_empty"
        ))
        evidence["response_ref"] = response_ref(evidence)
        atomic_json(evidence_path, evidence)
        fsync_directory(evidence_path.parent)
        if records:
            def prepare_publication(completion, bronze_sha256):
                if completion.record_count != evidence["eligible_count"]:
                    raise PolicyNewsError("collection_bronze_count_mismatch")
                evidence.update(status="bronze_ready", ingest_date=completion.ingest_date.isoformat(),
                                bronze_sha256=bronze_sha256)
                evidence["bronze_ref"] = bronze_ref(evidence)
                atomic_json(evidence_path, evidence)
                fsync_directory(evidence_path.parent)

            run_collection(
                SnapshotCollector(records), collection, collection_id,
                publication_guard=guarded_rights, prepare_publication=prepare_publication,
            )
    except Exception as error:
        evidence.update(status="failed", reason=str(error) if isinstance(error, PolicyNewsError) else type(error).__name__,
                        audit=asdict(audit))
        atomic_json(evidence_path, evidence)
        fsync_directory(evidence_path.parent)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("approval", type=Path)
    parser.add_argument("rights", type=Path)
    parser.add_argument("collections", type=Path)
    parser.add_argument("slot")
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("reservation", type=Path)
    args = parser.parse_args()
    # This implementation entrypoint is only used by the reservation-holding lane.
    try:
        # The input reservation lives at <state>/v1/real/collect/collect/inputs/<ref>.json.
        reservation = args.reservation.resolve()
        expected_receipt = reservation.parents[5] / "collection-receipts" / f"{args.slot}.json"
        reserved = checked_reservation(reservation, digest([SOURCE, args.slot]))
        if reserved["status"] != "running" or args.receipt.resolve() != expected_receipt.resolve():
            raise ValueError("An active collection reservation is required")
        one_slot(args.approval, args.rights, args.collections, args.slot, args.day, args.receipt,
                 attempt_id=reserved["attempt_id"])
    except Exception as error:
        parser.exit(1, json.dumps({"event": "collection_failed", "reason": type(error).__name__}) + "\n")


if __name__ == "__main__":
    main()
