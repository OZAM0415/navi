"""Append-only Streaming observations and Batch-owned catalog generations."""
import fcntl
import json
import os
import re
import tempfile
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Iterable, Iterator

from analysis.events import (
    ALGORITHM, Catalog, Document, EmbeddingSpace, Event, Member, Policy, assign_existing, canonical,
    digest, rebuild, require_space,
)

GENERATION_ID = re.compile(r"[a-f0-9]{64}")


@contextmanager
def stage_json(path: Path, value: object, *, mode: int = 0o600) -> Iterator[Path]:
    """Prepare a synced private JSON file on the destination filesystem."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".tmp-") as directory:
        staged = Path(directory) / path.name
        with staged.open("xb") as file:
            file.write(canonical(value) + b"\n")
            file.flush()
            os.fchmod(file.fileno(), mode)
            os.fsync(file.fileno())
        yield staged


def atomic_json(path: Path, value: object, *, mode: int = 0o600) -> None:
    with stage_json(path, value, mode=mode) as staged:
        os.replace(staged, path)


def document_from_json(data: dict) -> Document:
    return Document(**{**data, "space": EmbeddingSpace(**data["space"])})


def event_json(event: Event) -> dict:
    evidence = [{
        "doc_id": member.document.doc_id, "revision_id": member.document.revision_id,
        "event_time": member.document.event_time, "basis": member.document.event_time_basis,
        "reference": member.document.event_evidence_ref,
    } for member in event.members if member.document.event_time]
    return {**asdict(event), "document_count": event.document_count, "event_time_evidence": evidence}


def catalog_json(catalog: Catalog) -> dict:
    return {
        "schema_version": 1, "algorithm_version": ALGORITHM, "space": asdict(catalog.space),
        "policy": asdict(catalog.policy), "events": [event_json(event) for event in catalog.events],
        "pending": [asdict(document) for document in catalog.pending],
    }


def event_from_json(data: dict) -> Event:
    members = tuple(Member(document_from_json(member["document"]), member["similarity"]) for member in data["members"])
    return Event(
        data["event_id"], document_from_json(data["anchor"]), members, tuple(data["centroid"]),
        document_from_json(data["representative"]), data["first_observed_at"], data["last_observed_at"], data["status"],
    )


class CatalogStore:
    def __init__(self, root: Path, space: EmbeddingSpace, policy: Policy) -> None:
        self.space, self.policy = space, policy
        self.root = root / "v1" / digest({"space": asdict(space), "policy": asdict(policy), "algorithm": ALGORITHM})
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)

    def read(self) -> tuple[str | None, Catalog]:
        pointer = self.root / "current.json"
        if not pointer.is_file():
            return None, Catalog(self.space, self.policy)
        manifest = json.loads(pointer.read_bytes())
        for generation in (manifest["current"], manifest.get("previous")):
            try:
                return generation, self.read_generation(generation)
            except (FileNotFoundError, KeyError, TypeError, ValueError):
                continue
        raise RuntimeError("No valid published catalog generation")

    def read_generation(self, generation: str) -> Catalog:
        """Resolve the exact catalog reference carried by a committed downstream generation."""
        if not isinstance(generation, str) or not GENERATION_ID.fullmatch(generation):
            raise ValueError("Invalid catalog generation ID")
        data = json.loads((self.root / "generations" / f"{generation}.json").read_bytes())
        if (digest(data) != generation or data["space"] != asdict(self.space) or data["policy"] != asdict(self.policy)
                or data["algorithm_version"] != ALGORITHM or data["schema_version"] != 1):
            raise ValueError("Catalog generation does not match its declared identity")
        return Catalog(
            self.space, self.policy, tuple(event_from_json(event) for event in data["events"]),
            tuple(document_from_json(document) for document in data["pending"]),
        )

    def ingest(self, documents: Iterable[Document]) -> dict:
        supplied: dict[str, Document] = {}
        counts = {"assigned": 0, "unassigned": 0, "already_seen": 0}
        for document in documents:
            require_space(self.space, document)
            key = digest([document.doc_id, document.revision_id])
            if key in supplied:
                if supplied[key] != document:
                    raise ValueError("Conflicting content for the same document revision")
                counts["already_seen"] += 1
            supplied[key] = document
        with (self.root / ".stream.lock").open("a") as owner:
            fcntl.flock(owner.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            generation, catalog = self.read()
            new: list[tuple[Path, Document]] = []
            for key, document in supplied.items():
                path = self.root / "inbox" / f"{key}.json"
                if path.is_file():
                    if document_from_json(json.loads(path.read_bytes())["document"]) != document:
                        raise ValueError("Conflicting content for the same document revision")
                    counts["already_seen"] += 1
                    continue
                new.append((path, document))
            for path, document in new:
                event_id, score = assign_existing(catalog, document)
                status = "assigned" if event_id else "unassigned"
                atomic_json(path, {
                    "schema_version": 1, "algorithm_version": ALGORITHM, "document": asdict(document),
                    "catalog_generation": generation, "event_id": event_id, "similarity": score, "status": status,
                })
                counts[status] += 1
        return {"catalog_generation": generation, **counts}

    def publish(self) -> dict:
        with (self.root / ".batch.lock").open("a") as owner:
            fcntl.flock(owner.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            previous, catalog = self.read()
            paths = sorted((self.root / "inbox").glob("*.json"))
            observations = (document_from_json(json.loads(path.read_bytes())["document"]) for path in paths)
            updated = rebuild(catalog, observations)
            data = catalog_json(updated)
            generation = digest(data)
            if generation != previous:
                atomic_json(self.root / "generations" / f"{generation}.json", data)
                atomic_json(self.root / "current.json", {"current": generation, "previous": previous})
        return {
            "catalog_generation": generation, "changed": generation != previous, "event_count": len(updated.events),
            "pending_count": len(updated.pending), "assigned_count": sum(event.document_count for event in updated.events),
        }
