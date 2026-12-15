"""Immutable Serving JSON publications shared by the exporter and API reader."""

import fcntl
import json
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from analysis.event_catalog import atomic_json
from analysis.events import EmbeddingSpace, canonical, digest, utc
from analysis.search_contract import (
    HASH, READER_FILE_MODE, References, allow_generation_reads, checksum, fsync_directory,
    private_publication_stage, reader_directory,
)

CORE = ("events", "event_windows", "event_window_sources", "documents", "sources")
INDUSTRY = ("event_industries", "industry_nodes", "industry_edges", "industry_paths")
INDEX_NAME = re.compile(r"([0-9a-f]{64})-[a-z0-9_]{8}")


@dataclass(frozen=True)
class SearchBinding:
    generation: str
    publication: str

    def __post_init__(self) -> None:
        match = INDEX_NAME.fullmatch(self.publication)
        if not match or match[1] != self.generation:
            raise ValueError("Invalid search publication binding")


@dataclass(frozen=True)
class Identity:
    refs: References
    space: EmbeddingSpace
    analysis_as_of: str
    time_basis: str
    scoring_version: str
    weights: dict[str, float]
    sources_sha256: str
    industry_generation: str | None = None
    search: SearchBinding | None = None
    schema_version: int = 1

    def __post_init__(self) -> None:
        if (self.schema_version != 1 or utc(self.analysis_as_of) != self.analysis_as_of
                or self.time_basis not in ("event_time", "published_at", "collected_at")
                or not HASH.fullmatch(self.sources_sha256)
                or self.industry_generation is not None and not HASH.fullmatch(self.industry_generation)):
            raise ValueError("Invalid Serving identity")

    @property
    def tables(self) -> tuple[str, ...]:
        return CORE + (INDUSTRY if self.industry_generation else ())

    @classmethod
    def from_json(cls, row: dict) -> "Identity":
        return cls(**{**row, "refs": References(**row["refs"]), "space": EmbeddingSpace(**row["space"]),
                      "search": SearchBinding(**row["search"]) if row.get("search") else None})


def candidates(root: Path) -> tuple[str, ...]:
    try:
        value = json.loads((root / "current.json").read_bytes())
    except FileNotFoundError:
        return ()
    current, previous = value["current"], value.get("previous")
    if not isinstance(current, str) or previous is not None and not isinstance(previous, str):
        raise ValueError("Invalid Serving pointer")
    return (current, previous) if previous else (current,)


def open_generation(root: Path, generation: str) -> tuple[Path, Identity]:
    if not HASH.fullmatch(generation):
        raise ValueError("Invalid Serving generation")
    path = root / "generations" / generation
    manifest = json.loads((path / "manifest.json").read_bytes())
    identity = Identity.from_json(manifest["identity"])
    files = manifest["files"]
    if (manifest["generation"] != generation or digest(manifest["identity"]) != generation
            or set(files) != {f"{name}.jsonl" for name in identity.tables}
            or any(not (path / name).is_file() or checksum(path / name) != sha256 for name, sha256 in files.items())):
        raise ValueError("Incomplete Serving publication")
    return path, identity


def pin_search(root: Path, refs: References, space: EmbeddingSpace) -> SearchBinding:
    for name in candidates(root):
        match = INDEX_NAME.fullmatch(name)
        if not match:
            continue
        path = root / "publications" / name
        try:
            manifest = json.loads((path / "manifest.json").read_bytes())
            identity = manifest["identity"]
            files = manifest["files"]
            if (match[1] == manifest["generation"] == digest(identity) and identity["references"] == asdict(refs)
                    and identity["space"] == asdict(space)
                    and set(files) == {f"{kind}.{suffix}" for kind in ("documents", "events") for suffix in ("faiss", "jsonl")}
                    and all((path / item).is_file() and checksum(path / item) == sha for item, sha in files.items())):
                return SearchBinding(match[1], name)
        except (OSError, ValueError, TypeError, KeyError):
            continue
    raise ValueError("There is no matching committed search publication")


def publish(root: Path, identity: Identity, tables: Mapping[str, Iterable[dict]]) -> dict:
    if set(tables) != set(identity.tables):
        raise ValueError("Serving table set does not match its manifest")
    identity_body = asdict(identity)
    generation = digest(identity_body)
    reader_directory(root)
    generations = root / "generations"
    reader_directory(generations)
    with (root / ".writer.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        pointer = candidates(root)
        previous = None
        for name in pointer:
            try:
                previous = (name, open_generation(root, name)[1])
            except (OSError, ValueError, KeyError, TypeError):
                continue
            break
        target = generations / generation
        reused = target.exists()
        if not reused:
            pending = private_publication_stage(root)
            files = {}
            for table in identity.tables:
                file = pending / f"{table}.jsonl"
                with file.open("wb") as stream:
                    for row in tables[table]:
                        stream.write(canonical(row) + b"\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                files[file.name] = checksum(file)
            atomic_json(pending / "manifest.json", {"generation": generation, "identity": identity_body,
                                                    "files": files, "created_at": datetime.now(UTC).isoformat()})
            allow_generation_reads(pending, (*files, "manifest.json"))
            fsync_directory(pending)
            os.rename(pending, target)
            fsync_directory(generations)
        open_generation(root, generation)
        promote = (not previous or (previous[0] != generation and identity.analysis_as_of >= previous[1].analysis_as_of)
                   or pointer[0] != previous[0] and generation == previous[0])
        if promote:
            atomic_json(root / "current.json", {"current": generation,
                                                "previous": previous[0] if previous and previous[0] != generation else None},
                        mode=READER_FILE_MODE)
            fsync_directory(root)
        return {"generation": generation, "reused": reused, "promoted": promote}


def rows(path: Path, table: str) -> Iterable[dict]:
    with (path / f"{table}.jsonl").open("rb") as stream:
        for line in stream:
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError("Expected a Serving record")
            yield value
