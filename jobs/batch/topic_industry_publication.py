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

TOPIC_KEY = ["topic_id"]
MAP_KEY = ["topic_id", "industry_code"]
EVIDENCE_KEY = [*MAP_KEY, "source", "doc_id", "revision_id"]
KEYS = {
    "topic_industry_status": TOPIC_KEY,
    "topic_industries": MAP_KEY,
    "topic_industry_evidence": EVIDENCE_KEY,
    "topic_industry_nodes": MAP_KEY,
    "topic_industry_edges": ["topic_id", "source_sha256", "cell"],
    "topic_industry_paths": ["topic_id", "route_id"],
}
TABLES = tuple(KEYS)


Guard = Callable[[dict], AbstractContextManager]
# JSON decoding and canonical checksum calculation can exceed the parser nesting limit.
READ_INVALID = (*INVALID, RecursionError)


def verify_availability(parent: dict, capture: dict) -> None:
    if parent["analysis_mode"] == "pit" and utc(capture["available_at"]) > utc(parent["input_as_of"]):
        raise ValueError("Industry PIT evidence was unavailable at the pinned G01 input cutoff")


def industry_scope(parent: dict, industry_inputs: dict, active: bool) -> dict:
    space = parent["input_capture"]["embedding_space"]
    dataset = space["dataset"]
    if parent.get("dataset", dataset) != dataset or dataset not in ("mock", "real"):
        raise ValueError("I01 dataset differs from the pinned G01 embedding space")
    return {
        "namespace": "active" if active else parent["analysis_mode"],
        "dataset": dataset,
        "topic_gold_settings_id": parent["settings_id"],
        "embedding_space": space,
        "industry_inputs": industry_inputs,
    }


def generation_identity_for(
    parent: dict, parent_generation: str, capture: dict, active: bool,
) -> dict:
    verify_availability(parent, capture)
    input_capture = parent["input_capture"]
    if capture["space"] != input_capture["embedding_space"]:
        raise ValueError("Industry profile space differs from the pinned G01 space")
    return {
        "contract_version": 1, "analysis_scope": "catalog_membership",
        **industry_scope(parent, capture["industry_inputs"], active),
        "analysis_mode": parent["analysis_mode"], "analysis_as_of": parent["analysis_as_of"],
        "input_as_of": parent["input_as_of"], "topic_gold_generation": parent_generation,
        "topic_gold_capture_sha256": parent["input_capture_sha256"],
        "topic_catalog_generation": input_capture["topic_catalog_generation"],
        "topic_input_generation": input_capture["topic_input_generation"],
        "silver_snapshot": input_capture["silver_snapshot"], "coverage_snapshot": input_capture["coverage_snapshot"],
        "rights_generation": input_capture["rights_generation"],
        "topic_policy_key": input_capture["topic_policy_key"], "industry_capture_sha256": digest(capture),
        "industry_available_at": capture["available_at"],
    }


def output_profile(root: Path, identity: dict) -> Path:
    settings_id = digest([identity["topic_gold_settings_id"], identity["embedding_space"], identity["industry_inputs"]])
    return root / "v1" / identity["dataset"] / identity["namespace"] / settings_id


def generation_directory(root: Path) -> Path:
    directory = root / "generations"
    if root.is_symlink() or directory.is_symlink():
        raise ValueError("Expected local Topic industry generation directories")
    return directory


def generation_order(identity: dict) -> tuple[str, ...]:
    return tuple(utc(identity[key]) for key in ("analysis_as_of", "input_as_of", "industry_available_at"))


def read_manifest(root: Path, generation: str) -> dict:
    if not isinstance(generation, str) or not HASH.fullmatch(generation):
        raise ValueError("Invalid Topic industry generation")
    directory = generation_directory(root) / generation
    path = directory / "manifest.json"
    if directory.is_symlink() or not directory.is_dir() or path.is_symlink() or not path.is_file():
        raise ValueError("Expected local Topic industry files")
    manifest = json.loads(path.read_bytes())
    if (manifest["schema_version"] != 1 or manifest["generation"] != generation
            or digest(manifest["identity"]) != generation or set(manifest["tables"]) != set(TABLES)
            or digest(manifest["tables"]) != manifest.get("tables_sha256")
            or {item.name for item in directory.iterdir()} != set(TABLES) | {"manifest.json"}):
        raise ValueError("Invalid Topic industry manifest")
    return manifest


def read_generation(root: Path, generation: str) -> dict:
    manifest = read_manifest(root, generation)
    directory = generation_directory(root) / generation
    for table in TABLES:
        metadata = manifest["tables"][table]
        if (type(metadata["row_count"]) is not int or metadata["row_count"] < 0
                or not isinstance(metadata["schema"], dict)
                or table_artifacts(directory / table) != metadata["files"]):
            raise ValueError(f"Topic industry table checksum or metadata mismatch: {table}")
    return manifest


def eligible_generation(root: Path, generation: str, guard: Guard) -> dict | None:
    try:
        manifest = read_generation(root, generation)
        with guard(manifest["identity"]):
            return manifest
    except READ_INVALID:
        return None


def selected(manifest: dict, selection: str, *, previous: bool = False, fallback: bool = False) -> dict:
    return {"status": "ready", "generation": manifest["generation"], "manifest": manifest,
            "selection": selection, "previous": previous, "fallback": fallback}


def read_exact(root: Path, generation: str, guard: Guard) -> dict | None:
    manifest = eligible_generation(root, generation, guard)
    return selected(manifest, "exact") if manifest is not None else None


def read_current(root: Path, guard: Guard) -> dict | None:
    try:
        generation_directory(root)
        path = root / "current.json"
        if path.exists() and not path.is_file():
            return None
        candidates = pointer(root)
    except READ_INVALID:
        return None
    for index, generation in enumerate(candidates):
        if generation is None:
            continue
        manifest = eligible_generation(root, generation, guard)
        if manifest is not None:
            return selected(manifest, "current", previous=index > 0, fallback=index > 0)
    return None


def read_archived(root: Path, parent_generation: str, guard: Guard) -> dict | None:
    """Rank matching manifests first, then check files and rights only for eligible candidates."""
    try:
        entries = list(generation_directory(root).iterdir())
    except READ_INVALID:
        return None
    ranked = []
    for entry in entries:
        if not HASH.fullmatch(entry.name):
            continue
        try:
            identity = read_manifest(root, entry.name)["identity"]
            if identity["topic_gold_generation"] == parent_generation:
                ranked.append((generation_order(identity), entry.name))
        except READ_INVALID:
            continue
    for index, (_, generation) in enumerate(sorted(ranked, reverse=True)):
        manifest = eligible_generation(root, generation, guard)
        if manifest is not None:
            return selected(manifest, "archive", fallback=index > 0)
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
                except READ_INVALID:
                    continue
        started = time.monotonic()
        with guard(identity):
            if stage is not None:
                os.rename(stage, final)
                fsync_directory(generations)
            promoted = head != generation and (
                previous is None or previous["generation"] == generation
                or generation_order(identity) > generation_order(previous["identity"])
            )
            if promoted:
                prior = previous["generation"] if previous and previous["generation"] != generation else fallback
                atomic_json(root / "current.json", {"current": generation, "previous": prior if prior != generation else None})
                fsync_directory(root)
        return {"generation": generation, "reused": reused, "promoted": promoted,
                "artifact_verification_seconds": round(verified, 6),
                "publish_commit_seconds": round(time.monotonic() - started, 6)}
