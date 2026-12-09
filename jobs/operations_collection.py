"""Budget one explicitly approved forward-only policy-news request per slot."""

import argparse
import json
import os
import sys
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

from ai.consumer import HandoffRejected, guarded_opener
from analysis.event_catalog import atomic_json
from analysis.events import digest, utc
from analysis.search_contract import fsync_directory
from analysis.source_rights import RightsStore, nonempty
from collectors.nabi_collector.config import policy_news_settings
from collectors.nabi_collector.policy_news import PolicyNewsError, ResponseAudit, _download
from collectors.nabi_collector.policy_news_history import SnapshotCollector, inspect_response
from collectors.nabi_collector.runner import run_collection
from collectors.nabi_collector.storage import CollectionStorage
from jobs.operations_pipeline import EXPECTED, read
from jobs.operations_runner import Job

SOURCE = "policy-news"
METADATA = ("source_record_id", "title", "canonical_url", "publisher", "license_code", "approve_date_raw", "ministry_code")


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
        raise PermissionError("policy_news_collection_rights_unavailable")
    # The API response is fetched in whole-day batches. Pause on item exceptions for review.
    if any(rule["dataset"] == "real" and rule["source"] == SOURCE and "doc_id" in rule
           and datetime.fromisoformat(rule["effective_from"]) <= at for rule in rights.policies):
        raise PermissionError("policy_news_collection_has_document_exceptions")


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


def collection_receipt(storage, evidence_path):
    try:
        evidence = read(evidence_path)
        if evidence["status"] in ("source_empty", "filtered_empty"):
            return {"status": evidence["status"], "documents": 0}
        completion = storage.read_completion() or storage.recover_completion()
        if completion and completion.record_count == evidence["eligible_count"]:
            return {"status": "published", "documents": completion.record_count}
    except EXPECTED:
        pass
    return None


def collect(config, runner):
    now = runner.clock()
    if config.collection_approval is None:
        return runner.blocked("collect", digest(["collect", "disabled"]), "collection_disabled")["exit_code"]
    try:
        approval, zone = approved(config.collection_approval, now)
        permit(RightsStore(config.rights), now)
    except (*EXPECTED, PermissionError):
        return runner.blocked("collect", digest(["collect", "approval"]), "collection_approval_unavailable")["exit_code"]
    minutes = approval.get("slot_minutes", 30)
    window = now.replace(minute=(now.minute // minutes) * minutes, second=0, microsecond=0)
    day = now.astimezone(zone).date()
    slot = window.strftime("%Y%m%d-%H%M")
    ref = digest([SOURCE, slot])
    receipt_root = config.state_root / "collection-receipts"
    evidence_path = receipt_root / f"{slot}.json"
    storage = CollectionStorage(config.collections, SOURCE, f"policy-news-forward-{slot}")
    attempts = [read(path) for path in (runner.root / "collect/attempts").glob("*.json")]
    prior = [row for row in attempts if row["input_ref"] != ref and row["status"] != "succeeded"]
    for entry in prior:
        if entry["attempt_id"] in approval.get("resume_after_attempts", []):
            continue
        matching = next((path for path in receipt_root.glob("*.json") if digest([SOURCE, path.stem]) == entry["input_ref"]), None)
        if matching:
            previous_store = CollectionStorage(config.collections, SOURCE, f"policy-news-forward-{matching.stem}")
            if collection_receipt(previous_store, matching):
                continue
        return runner.blocked("collect", ref, "previous_collection_unresolved")["exit_code"]
    calls = sum(datetime.fromisoformat(r["started_at"]).astimezone(zone).date() == day for r in attempts)
    if calls >= approval["daily_calls"] and not any(row["input_ref"] == ref for row in attempts):
        return runner.blocked("collect", ref, "collection_budget_reached")["exit_code"]
    command = (sys.executable, "-B", "-m", "jobs.operations_collection", str(config.collection_approval),
               str(config.rights), str(config.collections), slot, day.isoformat(), str(evidence_path),
               str(runner.root / "collect" / "inputs" / f"{ref}.json"))
    return runner.execute(Job("collect", ref, command, verify=lambda _: collection_receipt(storage, evidence_path),
                              timeout=60, attempts=1, replay_interrupted=False))["exit_code"]


def one_slot(approval_path, rights, collection, slot, day, evidence_path, receive=None):
    now = datetime.now(UTC)
    approval, zone = approved(approval_path, now)
    if now.astimezone(zone).date() != day:
        raise ValueError("A new collection must target the current approved provider day")
    store = RightsStore(rights)
    permit(store, now)
    audit = ResponseAudit()
    evidence = {"approval_id": digest(approval), "slot": slot, "source_day": day.isoformat(), "status": "request_reserved"}
    evidence_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    reservation = os.open(evidence_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(reservation, "w", encoding="utf-8") as file:
        json.dump(evidence, file)
        file.flush()
        os.fsync(file.fileno())
    fsync_directory(evidence_path.parent)
    guarded_rights = partial(rights_guard, store)
    if receive is None:
        receive = partial(_download, opener=guarded_opener(guarded_rights))
    try:
        try:
            body = receive(policy_news_settings(os.environ), day, audit=audit)
        except HandoffRejected as error:
            raise error.error from None
        summary, records, issue = inspect_response(body, day, day, audit)
        if issue:
            raise PolicyNewsError(issue)
        permit(store, datetime.now(UTC))
        evidence.update(**asdict(audit), eligible_count=len(records), status=(
            "prepared" if records else "filtered_empty" if summary["raw_count"] else "source_empty"
        ))
        atomic_json(evidence_path, evidence)
        fsync_directory(evidence_path.parent)
        if records:
            run_collection(
                SnapshotCollector(records), collection, f"policy-news-forward-{slot}",
                publication_guard=guarded_rights,
            )
    except Exception as error:
        evidence.update(status="failed", reason=str(error) if isinstance(error, PolicyNewsError) else type(error).__name__,
                        audit=asdict(audit))
        atomic_json(evidence_path, evidence)
        fsync_directory(evidence_path.parent)
        raise


def main():
    from datetime import date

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
        reserved = read(args.reservation)
        if (reserved["status"] != "running" or reserved["input_ref"] != digest([SOURCE, args.slot])
                or reserved["dataset"] != "real" or reserved["lane"] != "collect" or reserved["job"] != "collect"):
            raise ValueError("An active collection reservation is required")
        one_slot(args.approval, args.rights, args.collections, args.slot, args.day, args.receipt)
    except Exception as error:
        parser.exit(1, json.dumps({"event": "collection_failed", "reason": type(error).__name__}) + "\n")


if __name__ == "__main__":
    main()
