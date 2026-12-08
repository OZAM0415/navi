"""Read the frozen Spark exchange using the standalone CPU search environment."""
import json
from collections.abc import Iterator
from pathlib import Path

from analysis.events import EmbeddingSpace, digest
from analysis.topic_search import DocumentRef, TopicRef, TopicIndexes, build_indexes
from analysis.source_rights import unique_fields
from jobs.batch.topic_search_inputs import LINK_FIELDS, logical_key


def exchange(root: Path, snapshot: dict, table: str, expected: dict) -> Iterator[dict]:
    remaining = dict(expected)
    prefix = f"exchange/{table}/"
    rows = 0
    for name in sorted(snapshot["files"]):
        if name.startswith(prefix + "part-") and name.endswith(".json"):
            with (root / name).open("rb") as stream:
                for line in stream:
                    rows += 1
                    row = json.loads(line, object_pairs_hook=unique_fields)
                    key = logical_key(table, row)
                    proof_row = row
                    if table == "documents":
                        proof_row = {field: value for field, value in row.items() if field != "vector"}
                        if digest(row["vector"]) != row["vector_sha256"]:
                            raise ValueError("Topic search document vector differs from the pinned digest")
                    if digest(proof_row) != remaining.pop(key, None):
                        raise ValueError(f"Unexpected, duplicate, or changed Topic search row in {table}")
                    yield row
    if remaining or rows != snapshot["rows"][table]:
        raise ValueError(f"Topic search exchange omitted pinned rows in {table}")


def load_indexes(root: Path, snapshot: dict, expected: dict) -> TopicIndexes:
    space = EmbeddingSpace(**snapshot["bindings"]["embedding_space"])

    def documents():
        for row in exchange(root, snapshot, "documents", expected["documents"]):
            vector = row.pop("vector")
            yield DocumentRef(**row), vector

    topics = ((TopicRef(row["topic_id"]), row["vector"]) for row in exchange(root, snapshot, "topics", expected["topics"]))
    links = (tuple(row[key] for key in LINK_FIELDS) for row in exchange(root, snapshot, "topic_documents", expected["topic_documents"]))
    indexes = build_indexes(space, topics, documents(), links)
    if {table: indexes.counts()[table] for table in snapshot["rows"]} != snapshot["rows"]:
        raise ValueError("Topic search exchange has duplicate logical keys")
    return indexes
