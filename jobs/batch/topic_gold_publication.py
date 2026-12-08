"""Commit a complete private Topic Gold generation through one atomic pointer."""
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
from analysis.search_contract import HASH, checksum, fsync_directory, private_publication_stage

Guard = Callable[[dict], AbstractContextManager]
INVALID = (OSError, ValueError, KeyError, TypeError)
TABLES = ("topics", "topic_windows", "topic_window_sources", "topic_window_publishers",
          "corpus_windows", "corpus_window_sources", "corpus_window_publishers")
KEYS = {
    "topics": ("topic_id",),
    "topic_windows": ("topic_window_id",),
    "topic_window_sources": ("topic_window_id", "source"),
    "topic_window_publishers": ("topic_window_id", "publisher_id"),
    "corpus_windows": ("window_start",),
    "corpus_window_sources": ("window_start", "source"),
    "corpus_window_publishers": ("window_start", "publisher_id"),
}


def private_directory(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise PermissionError("Topic Gold requires private directories")


def table_artifacts(directory: Path, *, sync: bool = False) -> dict:
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Expected a local Parquet table directory")
    if sync:
        directory.chmod(0o700)
    files = {}
    for file in sorted(directory.iterdir()):
        if file.is_symlink() or not file.is_file():
            raise ValueError("Invalid Topic Gold table file")
        if sync:
            file.chmod(0o600)
            with file.open("rb") as handle:
                os.fsync(handle.fileno())
        files[file.name] = checksum(file)
    if "_SUCCESS" not in files or not any(name.endswith(".parquet") for name in files):
        raise ValueError("Incomplete Topic Gold table")
    if sync:
        fsync_directory(directory)
    return files


def read_generation(root: Path, generation: str) -> dict:
    if not isinstance(generation, str) or not HASH.fullmatch(generation):
        raise ValueError("Invalid Topic Gold generation ID")
    directory = root / "generations" / generation
    file = directory / "manifest.json"
    if directory.is_symlink() or file.is_symlink():
        raise ValueError("Expected local Topic Gold generation files")
    manifest = json.loads(file.read_bytes())
    if (manifest["schema_version"] != 1 or manifest["generation"] != generation
            or digest(manifest["identity"]) != generation or set(manifest["tables"]) != set(TABLES)):
        raise ValueError("Invalid Topic Gold manifest identity")
    if set(item.name for item in directory.iterdir()) != set(TABLES) | {"manifest.json"}:
        raise ValueError("Unexpected Topic Gold generation files")
    for table in TABLES:
        metadata = manifest["tables"][table]
        if (type(metadata["row_count"]) is not int or metadata["row_count"] < 0
                or not isinstance(metadata["schema"], dict) or table_artifacts(directory / table) != metadata["files"]):
            raise ValueError("Topic Gold table checksum or metadata mismatch")
    return manifest


def pointer(root: Path) -> tuple[str | None, str | None]:
    path = root / "current.json"
    if not path.exists():
        return None, None
    if path.is_symlink():
        raise ValueError("Invalid Topic Gold pointer path")
    value = json.loads(path.read_bytes())
    current, previous = value["current"], value.get("previous")
    if not isinstance(current, str) or (previous is not None and not isinstance(previous, str)):
        raise ValueError("Invalid Topic Gold pointer")
    return current, previous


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
            with guard(manifest["identity"]) as stale:
                return {"manifest": manifest, "previous": index > 0, "stale": bool(stale or index)}
        except INVALID:
            continue
    return None


def order(identity: dict) -> tuple[str, str]:
    return utc(identity["analysis_as_of"]), utc(identity["input_as_of"])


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
        if reused:
            started = time.monotonic()
            read_generation(root, generation)
            verification_seconds = time.monotonic() - started
            stage = None
        else:
            stage = private_publication_stage(root)
            metadata = write(stage, generation)
            if set(metadata) != set(TABLES):
                raise ValueError("Every Topic Gold table must be written")
            started = time.monotonic()
            tables = {table: {**metadata[table], "files": table_artifacts(stage / table, sync=True)} for table in TABLES}
            verification_seconds = time.monotonic() - started
            atomic_json(stage / "manifest.json", {
                "schema_version": 1, "generation": generation, "identity": identity, "tables": tables,
                "published_at": datetime.now(UTC).isoformat(),
            })
            fsync_directory(stage)
        previous = None
        for candidate in (head, fallback):
            if candidate is not None:
                try:
                    previous = read_generation(root, candidate)
                    break
                except INVALID:
                    continue
        started = time.monotonic()
        with guard(identity):
            if stage is not None:
                os.rename(stage, final)
                fsync_directory(generations)
            promote = head != generation and (
                previous is None or previous["generation"] == generation or order(identity) > order(previous["identity"])
            )
            if promote:
                prior = previous["generation"] if previous and previous["generation"] != generation else None
                if previous and previous["generation"] == generation:
                    prior = fallback if fallback != generation else None
                atomic_json(root / "current.json", {"current": generation, "previous": prior})
                fsync_directory(root)
        return {"generation": generation, "reused": reused, "promoted": promote,
                "artifact_verification_seconds": round(verification_seconds, 6),
                "publish_commit_seconds": round(time.monotonic() - started, 6)}
