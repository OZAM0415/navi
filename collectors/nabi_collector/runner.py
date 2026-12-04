from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from .models import BronzeRecord
from .sources import Collector
from .storage import CollectionStorage, Completion


@dataclass(frozen=True)
class CollectionResult:
    status: Literal["published", "recovered", "already_completed"]
    completion: Completion


def run_collection(collector: Collector, data_dir: Path, collection_id: str) -> CollectionResult:
    storage = CollectionStorage(data_dir, collector.source, collection_id)
    with storage.lock_source():
        completed = storage.read_completion()
        if completed is not None:
            return CollectionResult("already_completed", completed)

        recovered = storage.recover_completion()
        if recovered is not None:
            storage.write_completion(recovered)
            return CollectionResult("recovered", recovered)

        collected_at = datetime.now(UTC)
        records = (
            BronzeRecord.from_source(
                record, source=storage.source, collection_id=collection_id, collected_at=collected_at
            )
            for record in collector.collect()
        )
        completion = storage.publish_records(collected_at.date(), records)
        storage.write_completion(completion)
        return CollectionResult("published", completion)
