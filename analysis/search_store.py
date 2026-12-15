"""Publish and load immutable local FAISS artifacts behind an atomic pointer."""

import fcntl
import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import faiss

from ai.contract import DIMENSION
from analysis.event_catalog import atomic_json
from analysis.events import EmbeddingSpace, canonical, digest
from analysis.search_contract import (
    READER_FILE_MODE, References, allow_generation_reads, checksum, fsync_directory,
    private_publication_stage, reader_directory,
)
from analysis.vector_search import KINDS, Evidence, ExactIndex

PUBLICATION = re.compile(r"([0-9a-f]{64})-[a-z0-9_]{8}")


@dataclass(frozen=True)
class Snapshot:
    generation: str
    space: EmbeddingSpace
    references: References
    documents: ExactIndex
    events: ExactIndex


def table_identity(table: ExactIndex) -> dict:
    return index_identity(table.index, table.evidence)


def index_identity(index: faiss.IndexFlatIP, evidence: tuple) -> dict:
    size = index.ntotal
    if size != len(evidence) or index.d != DIMENSION:
        raise ValueError("Index and evidence counts do not match")
    vectors = faiss.rev_swig_ptr(index.get_xb(), size * DIMENSION) if size else ()
    vector_hash = hashlib.sha256(vectors.astype("<f4", copy=False) if size else b"").hexdigest()
    metadata = hashlib.sha256()
    for group in evidence:
        metadata.update(canonical([asdict(row) for row in group]) + b"\n")
    return {"vectors": size, "records": sum(map(len, evidence)), "vectors_sha256": vector_hash,
            "evidence_sha256": metadata.hexdigest()}


def write_table(path: Path, kind: str, table: ExactIndex) -> dict[str, str]:
    index_path = path / f"{kind}.faiss"
    mapping = path / f"{kind}.jsonl"
    faiss.write_index(table.index, str(index_path))
    with index_path.open("rb") as file:
        os.fsync(file.fileno())
    with mapping.open("wb") as file:
        for group in table.evidence:
            file.write(canonical([asdict(row) for row in group]) + b"\n")
        file.flush()
        os.fsync(file.fileno())
    return {file.name: checksum(file) for file in (index_path, mapping)}


def read_publication(root: Path, name: str) -> Snapshot:
    match = PUBLICATION.fullmatch(name) if isinstance(name, str) else None
    if not match:
        raise ValueError("Invalid local search publication name")
    generation = match[1]
    path = root / "publications" / name
    files = {f"{kind}.{suffix}" for kind in KINDS for suffix in ("faiss", "jsonl")}
    if any(item.is_symlink() for item in (path.parent, path, path / "manifest.json", *(path / name for name in files))):
        raise ValueError("Search publications require local regular files")
    manifest = json.loads((path / "manifest.json").read_bytes())
    identity = manifest["identity"]
    if (manifest["generation"] != generation or digest(identity) != generation
            or identity["schema_version"] != 1 or identity["index_type"] != "IndexFlatIP"
            or identity["dtype"] != "float32" or set(manifest["files"]) != files):
        raise ValueError("Invalid search generation manifest")
    space = EmbeddingSpace(**identity["space"])
    if space.dimension != DIMENSION:
        raise ValueError("Invalid index dimension")
    references = References(**identity["references"])
    for name, expected in manifest["files"].items():
        if not (path / name).is_file() or checksum(path / name) != expected:
            raise ValueError("Search artifact checksum mismatch")

    tables = []
    for kind in KINDS:
        index = faiss.read_index(str(path / f"{kind}.faiss"))
        if not isinstance(index, faiss.IndexFlatIP) or index.metric_type != faiss.METRIC_INNER_PRODUCT:
            raise ValueError("Invalid FAISS index type")
        with (path / f"{kind}.jsonl").open("rb") as file:
            evidence = tuple(tuple(Evidence(**row) for row in json.loads(line)) for line in file)
        table = ExactIndex(index, evidence)
        rows = [row for group in evidence for row in group]
        keys = [row.key for row in rows]
        if not all(evidence) or len(keys) != len(set(keys)) or table_identity(table) != identity["tables"][kind]:
            raise ValueError("Search evidence or vectors do not match the generation identity")
        if any(row.key != (row.doc_id if kind == "documents" else row.event_id) for row in rows):
            raise ValueError("Search evidence key does not match index kind")
        tables.append(table)
    return Snapshot(generation, space, references, *tables)


def known_publications(root: Path) -> list[str]:
    pointer = root / "current.json"
    if not pointer.is_file():
        return []
    if pointer.is_symlink():
        raise ValueError("Search pointer requires a local regular file")
    state = json.loads(pointer.read_bytes())
    return [name for name in (state["current"], state.get("previous")) if name]


def load_current(root: Path, *, references: References, space: EmbeddingSpace) -> Snapshot:
    for name in known_publications(root):
        try:
            snapshot = read_publication(root, name)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError):
            continue
        if snapshot.references == references and snapshot.space == space:
            return snapshot
    raise LookupError("No verified search generation for the requested references and embedding space")


def publish(root: Path, space: EmbeddingSpace, references: References, documents: ExactIndex, events: ExactIndex) -> dict:
    if space.dimension != DIMENSION:
        raise ValueError("Invalid index dimension")
    reader_directory(root)
    publications = root / "publications"
    reader_directory(publications)
    tables = dict(zip(KINDS, (documents, events), strict=True))
    identity = {"schema_version": 1, "space": asdict(space), "references": asdict(references),
                "dtype": "float32", "index_type": "IndexFlatIP", "id_mapping": "dense-fanout-jsonl-v1",
                "tables": {kind: table_identity(table) for kind, table in tables.items()}}
    generation = digest(identity)
    with (root / ".writer.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        previous = None
        for index, name in enumerate(known_publications(root)):
            try:
                existing = read_publication(root, name)
            except (OSError, ValueError, RuntimeError, KeyError, TypeError):
                continue
            if existing.generation == generation:
                if index:
                    atomic_json(root / "current.json", {"current": name, "previous": previous}, mode=READER_FILE_MODE)
                    fsync_directory(root)
                return {"generation": generation, "reused": True}
            if previous is None:
                previous = name
        stage = private_publication_stage(root)
        files = {}
        for kind, table in tables.items():
            files.update(write_table(stage, kind, table))
        atomic_json(stage / "manifest.json", {"generation": generation, "identity": identity, "files": files,
                                               "created_at": datetime.now(UTC).isoformat()})
        allow_generation_reads(stage, (*files, "manifest.json"))
        fsync_directory(stage)
        name = f"{generation}-{stage.name[-8:]}"
        os.rename(stage, publications / name)
        fsync_directory(publications)
        read_publication(root, name)
        atomic_json(root / "current.json", {"current": name, "previous": previous}, mode=READER_FILE_MODE)
        fsync_directory(root)
        return {"generation": generation, "reused": False}
