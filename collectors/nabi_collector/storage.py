import fcntl
import json
import os
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TextIO

from .models import SCHEMA_VERSION, BronzeRecord, validate_identifier


class StorageConflict(ValueError):
    """The on-disk state does not describe a single completed collection."""


@dataclass(frozen=True)
class Completion:
    ingest_date: date
    record_count: int


def bronze_line(record: BronzeRecord) -> str:
    return json.dumps(asdict(record), ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"


@contextmanager
def _publish_text(
    staging: Path, destination: Path, *, check_before_commit: Callable[[], None] | None = None,
) -> Iterator[TextIO]:
    staging.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(destination):
        raise FileExistsError("the destination already exists")

    stream = NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n", dir=staging, suffix=".tmp", delete=False
    )
    temporary_path = Path(stream.name)
    try:
        with stream:
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        # All publishers for this source hold the same lock across this check and rename.
        if os.path.lexists(destination):
            raise FileExistsError("the destination already exists")
        if check_before_commit is not None:
            check_before_commit()
        os.rename(temporary_path, destination)
    finally:
        temporary_path.unlink(missing_ok=True)


class CollectionStorage:
    def __init__(self, data_dir: Path, source: str, collection_id: str) -> None:
        validate_identifier(source)
        validate_identifier(collection_id)
        self.source = source
        self.collection_id = collection_id
        version = f"v{SCHEMA_VERSION}"
        self.bronze_dir = data_dir / "bronze" / version / f"source={source}"
        self.state_dir = data_dir / "state" / version / source
        self.staging_dir = data_dir / "staging"
        self.completion_path = self.state_dir / f"{collection_id}.json"

    @contextmanager
    def lock_source(self) -> Iterator[None]:
        self.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Keep the lock file in place so concurrent processes always lock the same inode.
        with (self.state_dir / ".lock").open("a", encoding="utf-8") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield

    def bronze_path(self, ingest_date: date) -> Path:
        return self.bronze_dir / f"ingest_date={ingest_date.isoformat()}" / f"{self.collection_id}.jsonl"

    def read_completion(self) -> Completion | None:
        try:
            with self.completion_path.open(encoding="utf-8") as stream:
                metadata = json.load(stream)
        except FileNotFoundError:
            return None

        if not isinstance(metadata, dict):
            raise StorageConflict("invalid completion record")
        day = metadata.get("ingest_date")
        count = metadata.get("record_count")
        if not isinstance(day, str) or type(count) is not int or count < 1:
            raise StorageConflict("invalid completion record")
        ingest_date = date.fromisoformat(day)
        if day != ingest_date.isoformat() or not self.bronze_path(ingest_date).is_file():
            raise StorageConflict("completion record does not match a published file")
        return Completion(ingest_date, count)

    def recover_completion(self) -> Completion | None:
        # The published collection may be in an earlier UTC partition than the retry.
        try:
            partitions = list(self.bronze_dir.iterdir())
        except FileNotFoundError:
            return None

        files: list[Path] = []
        for partition in partitions:
            if not partition.name.startswith("ingest_date="):
                continue
            candidate = partition / f"{self.collection_id}.jsonl"
            try:
                candidate.lstat()
            except FileNotFoundError:
                continue
            files.append(candidate)
        if not files:
            return None
        if len(files) != 1:
            raise StorageConflict("collection already appears in multiple partitions")

        published = files[0]
        day = published.parent.name.removeprefix("ingest_date=")
        ingest_date = date.fromisoformat(day)
        if day != ingest_date.isoformat():
            raise StorageConflict("invalid published partition")
        count = 0
        with published.open(encoding="utf-8") as stream:
            for line in stream:
                record = json.loads(line)
                if not line.endswith("\n") or not isinstance(record, dict):
                    raise StorageConflict("invalid published record")
                if (
                    record.get("schema_version") != SCHEMA_VERSION
                    or record.get("source") != self.source
                    or record.get("collection_id") != self.collection_id
                    or not isinstance(record.get("collected_at"), str)
                    or not record["collected_at"].startswith(f"{day}T")
                    or not isinstance(record.get("payload"), str)
                    or not isinstance(json.loads(record["payload"]), dict)
                ):
                    raise StorageConflict("published record does not match the collection")
                count += 1
        if count == 0:
            raise StorageConflict("published file is empty")
        return Completion(ingest_date, count)

    def publish_records(
        self, ingest_date: date, records: Iterable[BronzeRecord], *,
        check_before_commit: Callable[[], None] | None = None,
        prepare_publication: Callable[[Completion, str], None] | None = None,
    ) -> Completion:
        count = 0
        content = sha256()
        with _publish_text(self.staging_dir, self.bronze_path(ingest_date), check_before_commit=check_before_commit) as stream:
            for record in records:
                line = bronze_line(record)
                stream.write(line)
                if prepare_publication is not None:
                    content.update(line.encode("utf-8"))
                count += 1
            if count == 0:
                raise ValueError("collection did not yield any records")
            completion = Completion(ingest_date, count)
            if prepare_publication is not None:
                prepare_publication(completion, content.hexdigest())
        return completion

    def write_completion(
        self, completion: Completion, *, check_before_commit: Callable[[], None] | None = None,
    ) -> None:
        with _publish_text(self.staging_dir, self.completion_path, check_before_commit=check_before_commit) as stream:
            metadata = {
                "ingest_date": completion.ingest_date.isoformat(),
                "record_count": completion.record_count,
            }
            json.dump(metadata, stream)
            stream.write("\n")
