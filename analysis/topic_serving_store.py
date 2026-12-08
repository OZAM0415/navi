"""Immutable Topic Serving tables and atomic publication."""
import fcntl
import hashlib
import json
import os
import shutil
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from analysis.event_catalog import atomic_json, stage_json
from analysis.events import canonical, digest, utc
from analysis.search_contract import HASH, checksum, fsync_directory, private_publication_stage
from analysis.source_rights import unique_fields
from jobs.batch.topic_gold_publication import KEYS as GOLD_KEYS, private_directory
from jobs.batch.topic_industry_publication import KEYS as INDUSTRY_PRIMARY_KEYS

REVISION_KEY = ("dataset", "source", "doc_id", "revision_id")
CORE_KEYS = {
    **GOLD_KEYS,
    "topic_latest_windows": ("topic_id",),
    "documents": REVISION_KEY[:-1],
    "topic_documents": ("topic_id", *REVISION_KEY),
    "topic_events": ("topic_id", "event_generation", "event_id"),
}
INDUSTRY_KEYS = {name: tuple(key) for name, key in INDUSTRY_PRIMARY_KEYS.items()}
KEYS = CORE_KEYS | INDUSTRY_KEYS
STATES = frozenset({"ready", "not_ready", "corrupt", "stale_parent", "unavailable"})
INVALID = (ValueError, TypeError, KeyError, OSError, RecursionError, OverflowError)
VERSION = 1


def hash_id(value) -> bool:
    return isinstance(value, str) and HASH.fullmatch(value) is not None


def local(path: Path, *, directory: bool = False) -> Path:
    if path.is_symlink() or not (path.is_dir() if directory else path.is_file()):
        raise ValueError("Expected a local Topic Serving artifact")
    return path


def object_json(data: bytes | str) -> dict:
    value = json.loads(data, object_pairs_hook=unique_fields)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def read_object(path: Path) -> dict:
    return object_json(local(path).read_bytes())


def binding(state: str, reference: dict | None = None) -> dict:
    if not isinstance(state, str) or state not in STATES or (state == "ready") != isinstance(reference, dict):
        raise ValueError("Invalid Topic Serving feature state")
    if state != "ready" and reference is not None:
        raise ValueError("Unavailable feature cannot carry a reference")
    return {"state": state, "reference": reference}


def tables_for(features: dict) -> set[str]:
    if not isinstance(features, dict) or set(features) != {"industry", "search"}:
        raise ValueError("Expected independent industry and search bindings")
    for feature in features.values():
        if not isinstance(feature, dict) or set(feature) != {"state", "reference"}:
            raise ValueError("Invalid Topic Serving feature binding")
        binding(**feature)
    return set(CORE_KEYS) | (set(INDUSTRY_KEYS) if features["industry"]["state"] == "ready" else set())


def as_of(parent: dict) -> tuple[str, str]:
    return utc(parent["analysis_as_of"]), utc(parent["input_as_of"])


def table_key(name: str, row: dict) -> tuple[str | None, ...]:
    fields = KEYS[name]
    key = tuple(row[field] for field in fields)
    if any(not (isinstance(part, str) and part or field == "publisher_id" and part is None)
           for field, part in zip(fields, key, strict=True)):
        raise ValueError(f"Invalid Topic Serving logical key in {name}")
    return key


def signature(name: str, rows: Iterable[dict], output=None) -> dict:
    keys = set()
    content = hashlib.sha256()
    for row in rows:
        key = table_key(name, row)
        if key in keys:
            raise ValueError(f"Duplicate Topic Serving logical key in {name}")
        keys.add(key)
        data = canonical(row) + b"\n"
        content.update(data)
        if output is not None:
            output.write(data)
    return {"count": len(keys), "logical_sha256": content.hexdigest()}


def stage_table(stage: Path, name: str, expected: Iterable[dict]) -> dict:
    """Hash the trusted upstream row stream separately from the subsequent file read-back."""
    path = stage / f"{name}.jsonl"
    with path.open("xb") as output:
        path.chmod(0o600)
        result = signature(name, expected, output)
        output.flush()
        os.fsync(output.fileno())
    return result


def verify_table(folder: Path, name: str, expected: dict) -> dict:
    path = local(folder / f"{name}.jsonl")
    content = hashlib.sha256()
    with path.open("rb") as stream:
        def rows():
            for line in stream:
                content.update(line)
                yield object_json(line)

        actual = signature(name, rows())
    if actual != expected or content.hexdigest() != expected["logical_sha256"]:
        raise ValueError(f"Staged Topic Serving logical rows differ from pinned inputs: {name}")
    return {**actual, "file_sha256": content.hexdigest()}


def read_table(folder: Path, manifest: dict, name: str) -> list[dict]:
    path = local(folder / f"{name}.jsonl")
    expected = manifest["identity"]["tables"][name]
    content = hashlib.sha256()
    rows = []
    with path.open("rb") as stream:
        for line in stream:
            content.update(line)
            rows.append(object_json(line))
    key_count = len({table_key(name, row) for row in rows})
    if (content.hexdigest() != expected["file_sha256"]
            or content.hexdigest() != expected["logical_sha256"] or key_count != len(rows)
            or len(rows) != expected["count"]):
        raise ValueError(f"Topic Serving table checksum or row mismatch: {name}")
    return rows


def check_files(folder: Path, manifest: dict, names: Iterable[str]) -> None:
    for name in names:
        expected = manifest["identity"]["tables"][name]["file_sha256"]
        if checksum(local(folder / f"{name}.jsonl")) != expected:
            raise ValueError(f"Topic Serving table checksum mismatch: {name}")


def read_manifest(root: Path, generation: str) -> tuple[Path, dict]:
    if not hash_id(generation):
        raise ValueError("Invalid Topic Serving generation")
    folder = local(local(local(root, directory=True) / "generations", directory=True) / generation, directory=True)
    manifest = read_object(folder / "manifest.json")
    if (set(manifest) != {"schema_version", "generation", "identity", "published_at"}
            or type(manifest["schema_version"]) is not int or manifest["schema_version"] != VERSION
            or not isinstance(manifest["identity"], dict) or manifest["generation"] != generation
            or digest(manifest["identity"]) != generation):
        raise ValueError("Invalid Topic Serving manifest")
    utc(manifest["published_at"])
    identity = manifest["identity"]
    if set(identity) != {"parent", "features", "tables"} or not isinstance(identity["parent"], dict):
        raise ValueError("Invalid Topic Serving identity")
    parent = identity["parent"]
    if (not hash_id(parent["topic_gold_generation"]) or not hash_id(parent["g01_settings_id"])
            or parent["dataset"] != "mock" or parent["namespace"] not in ("active", "pit", "backfill")
            or parent["analysis_mode"] not in ("pit", "backfill")
            or parent["namespace"] != "active" and parent["namespace"] != parent["analysis_mode"]):
        raise ValueError("Invalid Topic Serving parent")
    as_of(parent)
    tables = identity["tables"]
    if not isinstance(tables, dict) or set(tables) != tables_for(identity["features"]):
        raise ValueError("Invalid Topic Serving manifest tables")
    for metadata in tables.values():
        if (not isinstance(metadata, dict) or set(metadata) != {"count", "logical_sha256", "file_sha256"}
                or type(metadata["count"]) is not int or metadata["count"] < 0
                or not all(hash_id(metadata[key]) for key in ("logical_sha256", "file_sha256"))):
            raise ValueError("Invalid Topic Serving table metadata")
    # Missing optional files are a feature failure. Unknown artifacts cannot be used.
    if {entry.name for entry in folder.iterdir()} - {"manifest.json", *(f"{name}.jsonl" for name in tables)}:
        raise ValueError("Unexpected Topic Serving generation file")
    return folder, manifest


def pointer(root: Path) -> dict | None:
    path = root / "current.json"
    if path.is_symlink():
        raise ValueError("Invalid Topic Serving pointer path")
    if not path.exists():
        return None
    value = read_object(path)
    if (set(value) != {"current", "previous", "parent", "analysis_as_of", "input_as_of"}
            or not hash_id(value["current"]) or not hash_id(value["parent"])
            or (value["previous"] is not None and (not hash_id(value["previous"])
                or value["previous"] == value["current"]))):
        raise ValueError("Invalid Topic Serving pointer")
    as_of(value)
    return value


def candidates(root: Path, parent: str) -> list[str]:
    matches = []
    for path in local(root / "generations", directory=True).iterdir():
        try:
            _, manifest = read_manifest(root, path.name)
            pinned = manifest["identity"]["parent"]
            if pinned["topic_gold_generation"] == parent:
                matches.append((*as_of(pinned), utc(manifest["published_at"]), path.name))
        except INVALID:
            continue
    return [match[-1] for match in sorted(matches, reverse=True)]


def preserved_previous(root: Path, head: dict | None, parent: str, generation: str) -> str | None:
    if head is None or head["parent"] != parent:
        return None
    for candidate in (head["current"], head["previous"]):
        if candidate is None or candidate == generation:
            continue
        try:
            folder, prior = read_manifest(root, candidate)
            if prior["identity"]["parent"]["topic_gold_generation"] == parent:
                check_files(folder, prior, CORE_KEYS)
                return candidate
        except INVALID:
            continue
    return None


def publish(root: Path, parent: dict, features: dict, write,
            guard: Callable[[dict], AbstractContextManager[Callable[[], None] | None]]) -> dict:
    names = tables_for(features)
    private_directory(root)
    generations = root / "generations"
    private_directory(generations)
    with (root / ".writer.lock").open("a") as writer:
        fcntl.flock(writer.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        head = pointer(root)
        stage = private_publication_stage(root)
        try:
            started = perf_counter()
            expected = write(stage)
            projection_seconds = perf_counter() - started
            started = perf_counter()
            if set(expected) != names or {p.name for p in stage.iterdir()} != {f"{name}.jsonl" for name in names}:
                raise ValueError("Incomplete Topic Serving staged tables")
            tables = {name: verify_table(stage, name, proof) for name, proof in expected.items()}
            identity = {"parent": parent, "features": features, "tables": tables}
            generation = digest(identity)
            final = generations / generation
            reused = final.exists()
            if reused:
                folder, manifest = read_manifest(root, generation)
                check_files(folder, manifest, names)
            else:
                staged_manifest = {
                    "schema_version": VERSION, "generation": generation, "identity": identity,
                    "published_at": datetime.now(UTC).isoformat(),
                }
                atomic_json(stage / "manifest.json", staged_manifest)
                fsync_directory(stage)
            parent_id = parent["topic_gold_generation"]
            previous = preserved_previous(root, head, parent_id, generation)
            promote = head is None or (
                head["current"] != generation
                and (head["parent"] == parent_id or as_of(parent) >= as_of(head))
            )
            verification_seconds = perf_counter() - started
            started = perf_counter()
            pointer_path = root / "current.json"
            pointer_stage = nullcontext()
            if promote:
                analysis, captured = as_of(parent)
                pointer_stage = stage_json(pointer_path, {
                    "current": generation, "previous": previous, "parent": parent_id,
                    "analysis_as_of": analysis, "input_as_of": captured,
                })
            with guard(identity) as check_time:
                with pointer_stage as staged_pointer:
                    if not reused:
                        check_files(stage, {"identity": identity}, names)
                        if digest(read_object(stage / "manifest.json")) != digest(staged_manifest):
                            raise ValueError("Staged Topic Serving Manifest changed before publication")
                        if check_time is not None:
                            check_time()
                        os.rename(stage, final)
                        fsync_directory(generations)
                        fsync_directory(stage.parent)
                    if staged_pointer is not None:
                        if check_time is not None:
                            check_time()
                        os.replace(staged_pointer, pointer_path)
                    elif reused and check_time is not None:
                        check_time()
                if promote:
                    fsync_directory(root)
            return {"generation": generation, "reused": reused, "promoted": promote,
                    "projection_seconds": projection_seconds, "verification_seconds": verification_seconds,
                    "publish_seconds": perf_counter() - started}
        finally:
            if stage.exists():
                shutil.rmtree(stage)
