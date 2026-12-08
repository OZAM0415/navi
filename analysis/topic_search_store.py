"""Immutable Topic FAISS publications with independent validation of every candidate."""
import fcntl
import json
import os
import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import faiss

from analysis.event_catalog import atomic_json
from analysis.events import EmbeddingSpace, canonical, digest, utc
from analysis.search_contract import HASH, checksum, fsync_directory, private_publication_stage
from analysis.search_store import index_identity
from analysis.source_rights import unique_fields
from analysis.topic_search import DocumentRef, TopicIndexes, TopicRef

PUBLICATION = re.compile(r"([0-9a-f]{64})-([a-z0-9_]{8})")
PAYLOADS = {"topics.faiss", "documents.faiss", "topics.jsonl", "documents.jsonl",
            "topic_documents.jsonl", "capture.json"}
INVALID = (OSError, ValueError, KeyError, TypeError, RuntimeError, RecursionError, OverflowError)
Guard = Callable[[dict, dict, TopicIndexes], AbstractContextManager]


def local(path: Path, *, directory: bool = False) -> Path:
    if path.is_symlink() or not (path.is_dir() if directory else path.is_file()):
        raise ValueError("Expected a local regular Topic search artifact")
    return path


def json_read(path: Path) -> dict:
    value = json.loads(local(path).read_bytes(), object_pairs_hook=unique_fields)
    if not isinstance(value, dict):
        raise ValueError("Expected a Topic search JSON object")
    return value


def directory(root: Path) -> Path:
    path = local(local(root, directory=True) / "publications", directory=True)
    if any(folder.stat().st_mode & 0o077 for folder in (root, path)):
        raise PermissionError("Topic search directories must be private")
    return path


def manifest_for(root: Path, name: str) -> tuple[Path, dict]:
    match = PUBLICATION.fullmatch(name) if isinstance(name, str) else None
    if not match:
        raise ValueError("Invalid Topic search publication ID")
    folder = local(directory(root) / name, directory=True)
    return folder, read_manifest(folder, name)


def read_manifest(folder: Path, name: str) -> dict:
    manifest = json_read(folder / "manifest.json")
    files = manifest["files"]
    if (not isinstance(files, dict) or set(files) != PAYLOADS
            or any(not isinstance(value, str) or not HASH.fullmatch(value) for value in files.values())
            or type(manifest.get("schema_version")) is not int or manifest["schema_version"] != 1
            or name != manifest["publication"] or
            manifest["generation"] != name.split("-")[0] or digest(manifest["identity"]) != manifest["generation"]
            or not HASH.fullmatch(manifest["snapshot_sha256"])
            or {path.name for path in folder.iterdir()} != PAYLOADS | {"manifest.json"}):
        raise ValueError("Topic search Manifest identity mismatch")
    utc(manifest["published_at"])
    return manifest


def logical_content(indexes: TopicIndexes) -> dict:
    return {"topics": index_identity(indexes.topic_index, indexes.topics),
            "documents": index_identity(indexes.document_index, indexes.documents),
            "topic_documents_sha256": digest(indexes.links), "counts": indexes.counts()}


def read_payloads(folder: Path, manifest: dict) -> tuple[dict, TopicIndexes]:
    for name, expected in manifest["files"].items():
        if checksum(local(folder / name)) != expected:
            raise ValueError("Topic search file checksum mismatch")
    identity = manifest["identity"]
    capture = json_read(folder / "capture.json")
    if digest(capture) != identity["bindings"]["search_capture_sha256"]:
        raise ValueError("Topic search capture checksum mismatch")

    def mapping(name, row_type):
        with (folder / f"{name}.jsonl").open("rb") as stream:
            return tuple(tuple(row_type(**row) for row in json.loads(line, object_pairs_hook=unique_fields))
                         for line in stream)

    with (folder / "topic_documents.jsonl").open("rb") as stream:
        links = tuple(tuple(json.loads(line)) for line in stream)
    indexes = TopicIndexes(EmbeddingSpace(**identity["bindings"]["embedding_space"]),
                           faiss.read_index(str(folder / "topics.faiss")), mapping("topics", TopicRef),
                           faiss.read_index(str(folder / "documents.faiss")), mapping("documents", DocumentRef), links)
    if logical_content(indexes) != identity["content"]:
        raise ValueError("Topic search payload differs from the generation identity")
    return capture, indexes


def pointer(root: Path) -> tuple[str, ...]:
    path = root / "current.json"
    if not path.exists() and not path.is_symlink():
        return ()
    state = json_read(path)
    previous = state.get("previous")
    names = (state["current"],) if previous is None else (state["current"], previous)
    if not all(isinstance(name, str) and PUBLICATION.fullmatch(name) for name in names):
        raise ValueError("Invalid Topic search pointer")
    return names


def order(identity: dict) -> tuple[str, ...]:
    bindings = identity["bindings"]
    return tuple(utc(bindings[key]) for key in ("analysis_as_of", "input_as_of", "search_available_at"))


def archived(root: Path, parent: str, generation: str | None = None) -> list[str]:
    ranked = []
    for entry in directory(root).iterdir():
        match = PUBLICATION.fullmatch(entry.name)
        if match is None or (generation is not None and match[1] != generation):
            continue
        try:
            manifest = read_manifest(local(entry, directory=True), entry.name)
            if manifest["identity"]["bindings"]["topic_gold_generation"] == parent:
                ranked.append((order(manifest["identity"]), manifest["generation"],
                               utc(manifest["published_at"]), entry.name))
        except INVALID:
            continue
    return [item[-1] for item in sorted(ranked, reverse=True)]


@dataclass(frozen=True)
class Selection:
    manifest: dict
    capture: dict
    indexes: TopicIndexes
    selection: str
    fallback: bool

    @property
    def publication(self) -> str:
        return self.manifest["publication"]

    def info(self) -> dict:
        return {"status": "ready", "generation": self.manifest["generation"], "publication": self.publication,
                "selection": self.selection, "fallback": self.fallback}

    def query(self, guard: Guard, space, target: str, vector, k: int, **filters) -> dict:
        hits = self.indexes.search(space, target, vector, k, **filters)
        try:
            # The same guard runs for cached selections immediately before returning a result.
            with guard(self.manifest["identity"], self.capture, self.indexes):
                return {**self.info(), "target": target, "matches": [
                    {"key": hit.evidence.key, "rank": rank, "score": hit.score, "reference": asdict(hit.evidence)}
                    for rank, hit in enumerate(hits, start=1)]}
        except INVALID:
            return {"status": "unavailable", "target": target}


def select(
    root: Path, parent: str, guard: Guard, *, active: bool = False, generation: str | None = None,
    publication: str | None = None,
) -> Selection | None:
    if generation is not None and publication is not None:
        raise ValueError("Choose a logical generation or an exact physical publication")
    try:
        directory(root)
        if publication is not None:
            request, names = "publication", (publication,)
        elif generation is not None:
            request, names = "generation", archived(root, parent, generation)
        elif active:
            request, names = "active", pointer(root)
        else:
            request, names = "archive", archived(root, parent)
        for index, name in enumerate(names):
            try:
                folder, manifest = manifest_for(root, name)
                identity = manifest["identity"]
                if identity["bindings"]["topic_gold_generation"] != parent:
                    continue
                capture, indexes = read_payloads(folder, manifest)
                with guard(identity, capture, indexes):
                    return Selection(manifest, capture, indexes, request, index > 0 and request != "publication")
            except INVALID:
                continue
    except INVALID:
        return None
    return None


def write_payloads(stage: Path, indexes: TopicIndexes, capture: dict) -> None:
    from analysis.search_store import write_table
    from analysis.vector_search import ExactIndex

    write_table(stage, "topics", ExactIndex(indexes.topic_index, indexes.topics))
    write_table(stage, "documents", ExactIndex(indexes.document_index, indexes.documents))
    with (stage / "topic_documents.jsonl").open("wb") as stream:
        for link in indexes.links:
            stream.write(canonical(link) + b"\n")
        stream.flush()
        os.fsync(stream.fileno())
    atomic_json(stage / "capture.json", capture)


def publish(root: Path, bindings: dict, capture: dict, indexes: TopicIndexes, snapshot_sha256: str, guard: Guard) -> dict:
    identity = {"bindings": bindings, "content": logical_content(indexes)}
    generation = digest(identity)
    for folder in (root, root / "publications"):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        local(folder, directory=True)
        if folder.stat().st_mode & 0o077:
            raise PermissionError("Topic search directories must be private")
    with (root / ".writer.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        heads = pointer(root)
        saved = select(root, bindings["topic_gold_generation"], guard, generation=generation)
        if saved is None:
            stage = private_publication_stage(root)
            name = f"{generation}-{stage.name[-8:]}"
            write_payloads(stage, indexes, capture)
            manifest = {"schema_version": 1, "identity": identity, "generation": generation, "publication": name,
                        "published_at": datetime.now(UTC).isoformat(), "snapshot_sha256": snapshot_sha256,
                        "files": {name: checksum(stage / name) for name in sorted(PAYLOADS)}}
            atomic_json(stage / "manifest.json", manifest)
            fsync_directory(stage)
            verified_capture, verified_indexes = read_payloads(stage, read_manifest(stage, name))
        else:
            stage, name = None, saved.publication
            verified_capture, verified_indexes = saved.capture, saved.indexes
        previous = None
        watermark = None
        head_order_known = False
        for position, candidate in enumerate(heads):
            try:
                folder, item = manifest_for(root, candidate)
                sort_key = order(item["identity"])
                if position == 0:
                    head_order_known = True
                if watermark is None or sort_key > watermark:
                    watermark = sort_key
                if (previous is None and candidate != name and
                        item["identity"]["bindings"]["topic_gold_generation"] == bindings["topic_gold_generation"]):
                    old_capture, old_indexes = read_payloads(folder, item)
                    with guard(item["identity"], old_capture, old_indexes):
                        previous = candidate
            except INVALID:
                continue
        with guard(identity, verified_capture, verified_indexes):
            if stage is not None:
                os.rename(stage, directory(root) / name)
                fsync_directory(directory(root))
            promote = (not heads or name != heads[0]) and (
                not heads or heads[0].startswith(generation + "-")
                or (head_order_known and watermark is not None and order(identity) >= watermark))
            if promote:
                atomic_json(root / "current.json", {"current": name, "previous": previous})
                fsync_directory(root)
    return {"generation": generation, "publication": name, "reused": saved is not None, "promoted": promote,
            "counts": indexes.counts()}
