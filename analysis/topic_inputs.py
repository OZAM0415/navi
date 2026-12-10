"""Read Topic input v1 with the upstream publication and rights locks."""

import fcntl
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from analysis.topics import TopicDocument
from jobs.batch.topic_input import TopicInputs


class InputSuperseded(ValueError):
    """A notification no longer points at the authoritative input."""


@dataclass(frozen=True)
class TopicInput:
    manifest: dict
    documents: dict[str, TopicDocument]
    changes: list[dict]

    @property
    def generation(self) -> str:
        return self.manifest["generation"]

    @property
    def rights_generation(self) -> str:
        return self.manifest["identity"]["rights_generation"]


def read_view(source: TopicInputs, manifest: dict, members: list[dict]) -> TopicInput:
    """Load vectors while the caller holds the Topic Input and rights locks."""
    folder = source.root / "generations" / manifest["generation"]
    vectors = [json.loads(line) for line in (folder / "vectors.jsonl").read_bytes().splitlines()]
    documents = {}
    for member, vector in zip(members, vectors, strict=True):
        if member["embedding_key"] != vector["embedding_key"]:
            raise ValueError("Topic input member/vector mismatch")
        doc = TopicDocument.from_input(source.space, member, vector["vector"])
        if doc.doc_id in documents:
            raise ValueError("Duplicate current document in Topic input")
        documents[doc.doc_id] = doc
    changes = [json.loads(line) for line in (folder / "changes.jsonl").read_bytes().splitlines()]
    return TopicInput(manifest, documents, changes)


@contextmanager
def locked_input(source: TopicInputs, expected: str | None = None) -> Iterator[TopicInput]:
    # Same lock order as TopicInputs.publish. Keep both held during final publication.
    with (source.root / ".writer.lock").open("rb") as writer:
        fcntl.flock(writer.fileno(), fcntl.LOCK_SH)
        with source.rights.locked():
            generation = source._pointer().get("current")
            if expected is not None and generation != expected:
                raise InputSuperseded("Topic input notification has been superseded")
            manifest, members = source._read(generation)
            source._check_rights(manifest["identity"]["rights_generation"], members)
            yield read_view(source, manifest, members)
