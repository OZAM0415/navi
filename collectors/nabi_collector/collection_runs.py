"""Opt-in synthetic collection evidence, separate from the Bronze completion contract."""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .models import validate_identifier
from .storage import CollectionStorage, Completion, StorageConflict, _publish_text


@dataclass(frozen=True)
class Window:
    dataset: str
    source: str
    collection_scope: str
    time_basis: str
    window_start: str
    window_end: str
    mode: str

    def __post_init__(self) -> None:
        if self.dataset != "mock" or self.source != "mock":
            raise ValueError("Collection evidence is enabled only for the synthetic source")
        validate_identifier(self.collection_scope)
        if self.time_basis not in ("collected_at", "published_at", "event_time") or self.mode not in ("live", "backfill"):
            raise ValueError("Invalid coverage time basis or mode")
        for field in ("window_start", "window_end"):
            instant = datetime.fromisoformat(getattr(self, field))
            if instant.tzinfo is None:
                raise ValueError("Coverage window requires UTC offsets")
            object.__setattr__(self, field, instant.astimezone(UTC).isoformat(timespec="microseconds"))
        if self.window_start >= self.window_end:
            raise ValueError("Invalid coverage window")


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def file_sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def write_marker(stage: Path, target: Path, record: dict) -> None:
    with _publish_text(stage, target) as file:
        json.dump(record, file, sort_keys=True, allow_nan=False)
        file.write("\n")


def read_marker(path: Path) -> dict | None:
    try:
        record = json.loads(path.read_bytes())
    except FileNotFoundError:
        return None
    if not isinstance(record, dict):
        raise ValueError("Invalid collection attempt marker")
    return record


class CollectionJournal:
    def __init__(self, data_dir: Path, storage: CollectionStorage, window: Window) -> None:
        if storage.source != window.source:
            raise ValueError("Coverage source does not match the Collector")
        self.storage = storage
        self.window = asdict(window)
        evidence = data_dir / "collection-runs"
        evidence.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.root = evidence / "v1" / window.dataset / window.source / storage.collection_id
        self.attempt = None

    def _runs(self) -> Iterable[tuple[Path, dict]]:
        for attempt in sorted(self.root.glob("*/")):
            start = read_marker(attempt / "started.json")
            if start is None:
                continue
            if (start.get("schema_version") != 1 or start.get("window") != self.window
                    or start.get("collection_id") != self.storage.collection_id
                    or start.get("attempt_id") != attempt.name):
                raise StorageConflict("Coverage window or attempt identity changed for this collection")
            yield attempt, start

    def reconcile(self, completion: Completion | None) -> bool:
        """Tie a completed file to its original pre-publication response evidence."""
        matches = []
        checksum = file_sha256(self.storage.bronze_path(completion.ingest_date)) if completion else None
        empty = False
        runs = list(self._runs())
        for attempt, _ in runs:
            response = read_marker(attempt / "response.json")
            final = read_marker(attempt / "finished.json")
            if completion is None:
                empty |= bool(final and final.get("outcome") == "empty" and response
                              and response.get("range_matches") is True and response.get("completeness_ref")
                              and response.get("declared_count") is not None
                              and response["declared_count"] == response.get("returned_count"))
            elif (response and response.get("bronze_sha256") == checksum
                  and response.get("ingest_date") == completion.ingest_date.isoformat()
                  and response.get("eligible_count") == completion.record_count):
                matches.append((attempt, final))
        if completion is None:
            return empty
        if len(matches) > 1:
            raise StorageConflict("Bronze matches more than one response attempt")
        if matches:
            self.attempt, final = matches[0]
            if final is None:
                self.finish("recovered", completion.record_count)
            elif final.get("outcome") not in ("published", "recovered"):
                raise StorageConflict("Bronze conflicts with the completed attempt")
        elif not runs:
            self.start()
            self.finish("legacy", None)
        return True

    def start(self) -> None:
        self.attempt = self.root / uuid4().hex
        write_marker(self.storage.staging_dir, self.attempt / "started.json", {
            "schema_version": 1, "collection_id": self.storage.collection_id, "attempt_id": self.attempt.name,
            "window": self.window, "started_at": utc_now(),
        })

    def response(self, record: dict) -> None:
        assert self.attempt is not None
        write_marker(self.storage.staging_dir, self.attempt / "response.json", record)

    def finish(self, outcome: str, published_count: int | None) -> None:
        assert self.attempt is not None
        write_marker(self.storage.staging_dir, self.attempt / "finished.json", {
            "outcome": outcome, "published_count": published_count, "finished_at": utc_now(),
        })
