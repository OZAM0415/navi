"""Publish and recover complete Topic industry generations on the local filesystem."""
import fcntl
import json
import os
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from pathlib import Path

from analysis.event_catalog import atomic_json
from analysis.events import digest, utc
from analysis.search_contract import HASH, fsync_directory, private_publication_stage
from jobs.batch.topic_gold_publication import INVALID, pointer, private_directory, table_artifacts
from jobs.batch.topic_industry_mapping import TABLES

Guard = Callable[[dict], AbstractContextManager]


def read_generation(root: Path, generation: str) -> dict:
    if not isinstance(generation, str) or not HASH.fullmatch(generation):
        raise ValueError("Invalid Topic industry generation")
    directory = root / "generations" / generation
    path = directory / "manifest.json"
    if directory.is_symlink() or path.is_symlink():
        raise ValueError("Expected local Topic industry files")
    manifest = json.loads(path.read_bytes())
    if (manifest["schema_version"] != 1 or manifest["generation"] != generation
            or digest(manifest["identity"]) != generation or set(manifest["tables"]) != set(TABLES)
            or digest(manifest["tables"]) != manifest.get("tables_sha256")
            or {item.name for item in directory.iterdir()} != set(TABLES) | {"manifest.json"}):
        raise ValueError("Invalid Topic industry manifest")
    for table in TABLES:
        metadata = manifest["tables"][table]
        if (type(metadata["row_count"]) is not int or metadata["row_count"] < 0
                or not isinstance(metadata["schema"], dict)
                or table_artifacts(directory / table) != metadata["files"]):
            raise ValueError(f"Topic industry table checksum or metadata mismatch: {table}")
    return manifest


def read_current(root: Path, guard: Guard) -> dict | None:
    try:
        candidates = pointer(root)
    except INVALID:
        return None
    for index, generation in enumerate(candidates):
        if generation is None:
            continue
        try:
            manifest = read_generation(root, generation)
            with guard(manifest["identity"]):
                return {"manifest": manifest, "previous": index > 0}
        except INVALID:
            continue
    return None


def publish(root: Path, identity: dict, write: Callable[[Path, str], dict], guard: Guard) -> dict:
    generation = digest(identity)
    private_directory(root)
    generations = root / "generations"
    private_directory(generations)
    with (root / ".writer.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        head, fallback = pointer(root)
        final = generations / generation
        reused = final.exists()
        stage = None
        if reused:
            started = time.monotonic()
            read_generation(root, generation)
        else:
            stage = private_publication_stage(root)
            metadata = write(stage, generation)
            if set(metadata) != set(TABLES):
                raise ValueError("Every Topic industry table must be written")
            started = time.monotonic()
            tables = {table: {**metadata[table], "files": table_artifacts(stage / table, sync=True)} for table in TABLES}
            atomic_json(stage / "manifest.json", {
                "schema_version": 1, "generation": generation, "identity": identity,
                "tables": tables, "tables_sha256": digest(tables), "published_at": utc(datetime.now(UTC).isoformat()),
            })
            fsync_directory(stage)
        verified = time.monotonic() - started
        previous = None
        for candidate in (head, fallback):
            if candidate is not None:
                try:
                    previous = read_generation(root, candidate)
                    break
                except INVALID:
                    continue
        def order(item):
            return tuple(utc(item[key]) for key in ("analysis_as_of", "input_as_of", "industry_available_at"))

        started = time.monotonic()
        with guard(identity):
            if stage is not None:
                os.rename(stage, final)
                fsync_directory(generations)
            promoted = head != generation and (
                previous is None or previous["generation"] == generation or order(identity) > order(previous["identity"])
            )
            if promoted:
                prior = previous["generation"] if previous and previous["generation"] != generation else fallback
                atomic_json(root / "current.json", {"current": generation, "previous": prior if prior != generation else None})
                fsync_directory(root)
        return {"generation": generation, "reused": reused, "promoted": promoted,
                "artifact_verification_seconds": round(verified, 6),
                "publish_commit_seconds": round(time.monotonic() - started, 6)}
