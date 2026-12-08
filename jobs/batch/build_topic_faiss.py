"""Read the frozen Spark exchange using the standalone CPU search environment."""
import json
from collections.abc import Iterator
from pathlib import Path

from analysis.events import EmbeddingSpace, digest
from analysis.topic_search import DocumentRef, TopicRef, TopicIndexes, build_indexes
from jobs.batch.topic_search_inputs import LINK_FIELDS, read_snapshot


def exchange(root: Path, snapshot: dict, table: str) -> Iterator[dict]:
    prefix = f"exchange/{table}/"
    rows = 0
    for name in sorted(snapshot["files"]):
        if name.startswith(prefix + "part-") and name.endswith(".json"):
            with (root / name).open("rb") as stream:
                for line in stream:
                    rows += 1
                    yield json.loads(line)
    if rows != snapshot["rows"][table]:
        raise ValueError("Topic search exchange row count mismatch")


def load_indexes(root: Path, snapshot: dict | None = None) -> TopicIndexes:
    if snapshot is None:
        snapshot = read_snapshot(root)
    space = EmbeddingSpace(**snapshot["bindings"]["embedding_space"])

    def documents():
        for row in exchange(root, snapshot, "documents"):
            vector = row.pop("vector")
            reference = DocumentRef(**row)
            if digest(vector) != reference.vector_sha256:
                raise ValueError("Topic search document vector differs from the pinned digest")
            yield reference, vector

    topics = ((TopicRef(row["topic_id"]), row["vector"]) for row in exchange(root, snapshot, "topics"))
    links = (tuple(row[key] for key in LINK_FIELDS) for row in exchange(root, snapshot, "topic_documents"))
    indexes = build_indexes(space, topics, documents(), links)
    if {table: indexes.counts()[table] for table in snapshot["rows"]} != snapshot["rows"]:
        raise ValueError("Topic search exchange has duplicate logical keys")
    return indexes
