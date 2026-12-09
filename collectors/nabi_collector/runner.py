from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Literal

from .collection_runs import CollectionJournal, Window
from .models import BronzeRecord, SourceRecord
from .policy_news import IncompleteResponse, ResponseAudit
from .sources import Collector
from .storage import CollectionStorage, Completion, StorageConflict, bronze_line


@dataclass(frozen=True)
class CollectionResult:
    status: Literal["published", "recovered", "already_completed", "empty"]
    completion: Completion | None


def run_collection(
    collector: Collector, data_dir: Path, collection_id: str, *, window: Window | None = None,
    receive: Callable[[ResponseAudit], Iterable[SourceRecord]] | None = None,
    completeness_ref: str | None = None,
    publication_guard: Callable[[], AbstractContextManager[Callable[[], None]]] | None = None,
    prepare_publication: Callable[[Completion, str], None] | None = None,
) -> CollectionResult:
    storage = CollectionStorage(data_dir, collector.source, collection_id)
    if completeness_ref is not None and (not isinstance(completeness_ref, str) or not completeness_ref.strip()):
        raise ValueError("Expected a completeness evidence reference")
    if window is None and (receive is not None or completeness_ref is not None):
        raise ValueError("Expected a synthetic coverage window")
    if window is not None and (publication_guard is not None or prepare_publication is not None):
        raise ValueError("Source rights guards apply to direct collection publications")
    journal = CollectionJournal(data_dir, storage, window) if window else None
    with storage.lock_source():
        completed = storage.read_completion()
        if completed is not None:
            if prepare_publication is not None:
                raise StorageConflict("Existing publication requires receipt reconciliation")
            if journal:
                journal.reconcile(completed)
            return CollectionResult("already_completed", completed)

        recovered = storage.recover_completion()
        if recovered is not None:
            if prepare_publication is not None:
                raise StorageConflict("Existing Bronze requires receipt reconciliation")
            if journal:
                journal.reconcile(recovered)
            with publication_guard() if publication_guard is not None else nullcontext() as check_commit:
                storage.write_completion(recovered, check_before_commit=check_commit)
            return CollectionResult("recovered", recovered)

        collected_at = datetime.now(UTC)
        if journal:
            if journal.reconcile(None):
                return CollectionResult("already_completed", None)
            return collect_with_evidence(collector, storage, journal, collected_at, receive, completeness_ref)
        records = (
            BronzeRecord.from_source(
                record, source=storage.source, collection_id=collection_id, collected_at=collected_at
            )
            for record in collector.collect()
        )
        # Keep the source writer lock while a rights guard serializes both renames.
        with publication_guard() if publication_guard is not None else nullcontext() as check_commit:
            completion = storage.publish_records(
                collected_at.date(), records, check_before_commit=check_commit, prepare_publication=prepare_publication,
            )
            storage.write_completion(completion, check_before_commit=check_commit)
        return CollectionResult("published", completion)


def collect_with_evidence(
    collector: Collector, storage: CollectionStorage, journal: CollectionJournal, collected_at: datetime,
    receive: Callable[[ResponseAudit], Iterable[SourceRecord]] | None, completeness_ref: str | None,
) -> CollectionResult:
    journal.start()
    audit = ResponseAudit()
    try:
        source_records = list(receive(audit) if receive is not None else collector.collect())
        if receive is None:
            # The built-in synthetic source is a complete, finite fixture.
            audit.declared_count = audit.returned_count = len(source_records)
        records = [
            BronzeRecord.from_source(record, source=storage.source, collection_id=storage.collection_id,
                                     collected_at=collected_at)
            for record in source_records
        ]
    except Exception as error:
        journal.response(response_evidence(audit, None, None, None, None))
        journal.finish("partial" if isinstance(error, IncompleteResponse) else "failed", 0)
        raise
    hashes = sha256()
    for record in records:
        hashes.update(bronze_line(record).encode())
    audit.rights_filtered_count = len(records)
    identities = {record.source_record_id for record in records}
    audit.deduplicated_count = None if None in identities else len(identities)
    time_basis = journal.window["time_basis"]
    observed = [getattr(record, time_basis) for record in records]
    if time_basis == "collected_at" and not observed:
        observed = [collected_at.isoformat(timespec="microseconds")]
    start = datetime.fromisoformat(journal.window["window_start"])
    end = datetime.fromisoformat(journal.window["window_end"])
    in_range = all(start <= datetime.fromisoformat(value) < end for value in observed if value is not None)
    range_matches = False if not in_range else (None if None in observed else True)
    journal.response(response_evidence(
        audit, completeness_ref, collected_at.date().isoformat(), hashes.hexdigest() if records else None, range_matches,
    ))
    if not records:
        journal.finish("empty", 0)
        return CollectionResult("empty", None)
    completion = storage.publish_records(collected_at.date(), records)
    storage.write_completion(completion)
    journal.finish("published", completion.record_count)
    return CollectionResult("published", completion)


def response_evidence(
    audit: ResponseAudit, completeness_ref: str | None, day: str | None, bronze_sha256: str | None,
    range_matches: bool | None,
) -> dict:
    return {
        "http_status": audit.http_status, "response_sha256": audit.response_sha256,
        "declared_count": audit.declared_count, "returned_count": audit.returned_count,
        "eligible_count": audit.rights_filtered_count, "unique_count": audit.deduplicated_count,
        "completeness_ref": completeness_ref, "ingest_date": day, "bronze_sha256": bronze_sha256,
        "range_matches": range_matches,
    }
