"""Immutable Topic Serving tables and atomic publication."""
import fcntl
import hashlib
import json
import os
import re
import shutil
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from analysis.event_catalog import atomic_json, stage_json
from analysis.events import EmbeddingSpace, canonical, digest, utc
from analysis.real_preview import validate_topic_space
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
VERSION = 2
PUBLICATION = re.compile(r"([0-9a-f]{64})-[0-9a-f]{32}")


def hash_id(value) -> bool:
    return isinstance(value, str) and HASH.fullmatch(value) is not None


@dataclass(frozen=True)
class PublicationRef:
    generation: str
    publication: str | None = None

    def __post_init__(self) -> None:
        if not hash_id(self.generation):
            raise ValueError("Invalid Topic Serving generation")
        if self.publication is not None:
            match = PUBLICATION.fullmatch(self.publication) if isinstance(self.publication, str) else None
            if match is None or match[1] != self.generation:
                raise ValueError("Invalid Topic Serving publication")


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


def validate_parent(root: Path, parent: dict) -> None:
    if (not hash_id(parent["topic_gold_generation"]) or not hash_id(parent["g01_settings_id"])
            or parent["dataset"] not in ("mock", "real") or parent["namespace"] not in ("active", "pit", "backfill")
            or parent["analysis_mode"] not in ("pit", "backfill")
            or parent["namespace"] != "active" and parent["namespace"] != parent["analysis_mode"]):
        raise ValueError("Invalid Topic Serving parent")
    if parent["dataset"] == "real":
        space = EmbeddingSpace(**parent["embedding_space"])
        if (space.dataset != "real" or tuple(root.parts[-4:]) != (
                "v1", "real", parent["namespace"], parent["g01_settings_id"],
        )):
            raise ValueError("Invalid real Topic Serving dataset or profile path")
        validate_topic_space(space)
    as_of(parent)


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


def read_manifest(root: Path, generation: str, publication: str | None = None) -> tuple[Path, dict]:
    """Read one exact publication, using the legacy location when publication is absent."""
    ref = PublicationRef(generation, publication)
    fields = {"schema_version", "generation", "identity", "published_at"}
    if ref.publication is None:
        layout, name, version = "generations", ref.generation, 1
    else:
        layout, name, version = "publications", ref.publication, VERSION
        fields.add("publication")
    directory = local(local(root, directory=True) / layout, directory=True)
    folder = local(directory / name, directory=True)
    manifest = read_object(folder / "manifest.json")
    if (set(manifest) != fields
            or type(manifest["schema_version"]) is not int or manifest["schema_version"] != version
            or manifest.get("publication") != ref.publication
            or not isinstance(manifest["identity"], dict) or manifest["generation"] != generation
            or digest(manifest["identity"]) != generation):
        raise ValueError("Invalid Topic Serving manifest")
    utc(manifest["published_at"])
    identity = manifest["identity"]
    if set(identity) != {"parent", "features", "tables"} or not isinstance(identity["parent"], dict):
        raise ValueError("Invalid Topic Serving identity")
    validate_parent(root, identity["parent"])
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
    fields = {"current", "previous", "parent", "analysis_as_of", "input_as_of"}
    legacy = set(value) == fields
    if not legacy and (set(value) != fields | {"schema_version"}
                       or type(value["schema_version"]) is not int or value["schema_version"] != VERSION):
        raise ValueError("Invalid Topic Serving pointer")

    def reference(encoded) -> PublicationRef:
        if legacy:
            return PublicationRef(encoded)
        if not isinstance(encoded, dict) or set(encoded) != {"generation", "publication"}:
            raise ValueError("Invalid Topic Serving pointer reference")
        return PublicationRef(**encoded)

    current = reference(value["current"])
    previous = reference(value["previous"]) if value["previous"] is not None else None
    if not hash_id(value["parent"]) or previous == current:
        raise ValueError("Invalid Topic Serving pointer")
    as_of(value)
    return {**value, "current": current, "previous": previous}


def ranked_publications(root: Path, parent: str, generation: str | None = None,
                        *, exclude: PublicationRef | None = None) -> list[tuple[PublicationRef, Path, dict]]:
    root = local(root, directory=True)
    matches = []
    for layout in ("generations", "publications"):
        try:
            entries = list(local(root / layout, directory=True).iterdir())
        except INVALID:
            continue
        for entry in entries:
            try:
                if layout == "generations":
                    ref = PublicationRef(entry.name)
                else:
                    ref = PublicationRef(entry.name.partition("-")[0], entry.name)
                if ref == exclude or (generation is not None and ref.generation != generation):
                    continue
                folder, manifest = read_manifest(root, ref.generation, ref.publication)
                pinned = manifest["identity"]["parent"]
                if pinned["topic_gold_generation"] == parent:
                    order = (*as_of(pinned), utc(manifest["published_at"]), ref.generation, ref.publication or "")
                    matches.append((order, ref, folder, manifest))
            except INVALID:
                continue
    matches.sort(key=lambda entry: entry[0], reverse=True)
    return [(ref, folder, manifest) for _, ref, folder, manifest in matches]


def candidates(root: Path, parent: str) -> list[PublicationRef]:
    return [ref for ref, _, _ in ranked_publications(root, parent)]


def reusable_publication(root: Path, head: dict | None, parent: str,
                         generation: str) -> tuple[PublicationRef, Path, dict] | None:
    current = head["current"] if head is not None else None
    if current is not None and current.generation == generation:
        try:
            folder, manifest = read_manifest(root, current.generation, current.publication)
            check_files(folder, manifest, manifest["identity"]["tables"])
            return current, folder, manifest
        except INVALID:
            pass
    for ref, folder, manifest in ranked_publications(root, parent, generation, exclude=current):
        try:
            check_files(folder, manifest, manifest["identity"]["tables"])
            return ref, folder, manifest
        except INVALID:
            continue
    return None


def preserved_previous(root: Path, head: dict | None, parent: str, current: PublicationRef) -> PublicationRef | None:
    if head is None or head["parent"] != parent:
        return None
    for candidate in (head["current"], head["previous"]):
        if candidate is None or candidate == current:
            continue
        try:
            folder, prior = read_manifest(root, candidate.generation, candidate.publication)
            if prior["identity"]["parent"]["topic_gold_generation"] == parent:
                check_files(folder, prior, CORE_KEYS)
                return candidate
        except INVALID:
            continue
    return None


def check_publication(folder: Path, manifest: dict) -> None:
    local(folder.parent, directory=True)
    local(folder, directory=True)
    names = manifest["identity"]["tables"]
    if {path.name for path in folder.iterdir()} != {"manifest.json", *(f"{name}.jsonl" for name in names)}:
        raise ValueError("Unexpected or missing Topic Serving publication file")
    if digest(read_object(folder / "manifest.json")) != digest(manifest):
        raise ValueError("Topic Serving Manifest changed before publication")
    check_files(folder, manifest, names)


def sync_reused_publication(folder: Path, names: Iterable[str]) -> None:
    local(folder.parent, directory=True)
    local(folder, directory=True)
    for name in ("manifest.json", *(f"{table}.jsonl" for table in names)):
        with local(folder / name).open("rb") as stream:
            os.fsync(stream.fileno())
    fsync_directory(folder)


def publish(root: Path, parent: dict, features: dict, write,
            guard: Callable[[dict], AbstractContextManager[Callable[[], None] | None]]) -> dict:
    validate_parent(root, parent)
    names = tables_for(features)
    private_directory(root)
    publications = root / "publications"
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
            staged_verification_seconds = perf_counter() - started
            parent_id = parent["topic_gold_generation"]
            reuse_started = perf_counter()
            saved = reusable_publication(root, head, parent_id, generation)
            reuse_check_seconds = perf_counter() - reuse_started
            reused = saved is not None
            if saved is not None:
                current, final, manifest = saved
            else:
                publication = f"{generation}-{uuid4().hex}"
                current = PublicationRef(generation, publication)
                private_directory(publications)
                final = publications / publication
                if os.path.lexists(final):
                    raise FileExistsError("Topic Serving publication already exists")
                manifest = {
                    "schema_version": VERSION, "generation": generation, "publication": publication, "identity": identity,
                    "published_at": datetime.now(UTC).isoformat(),
                }
                atomic_json(stage / "manifest.json", manifest)
                fsync_directory(stage)
            promote = head is None or (
                head["current"] != current
                and (head["parent"] == parent_id or as_of(parent) >= as_of(head))
            )
            previous = preserved_previous(root, head, parent_id, current) if promote else None
            verification_seconds = perf_counter() - started
            started = perf_counter()
            pointer_path = root / "current.json"
            pointer_stage = nullcontext()
            if promote:
                analysis, captured = as_of(parent)
                pointer_stage = stage_json(pointer_path, {
                    "schema_version": VERSION, "current": asdict(current),
                    "previous": asdict(previous) if previous is not None else None, "parent": parent_id,
                    "analysis_as_of": analysis, "input_as_of": captured,
                })
            with guard(identity) as check_time:
                with pointer_stage as staged_pointer:
                    if reused:
                        sync_reused_publication(final, names)
                    else:
                        check_publication(stage, manifest)
                        if check_time is not None:
                            check_time()
                        os.rename(stage, final)
                    # A visible directory may be left by a failed rename sync.
                    # Persist the target path even if the pointer will be reused unchanged.
                    fsync_directory(final.parent)
                    fsync_directory(stage.parent)
                    fsync_directory(root)
                    if reused or staged_pointer is not None:
                        check_publication(final, manifest)
                        if check_time is not None:
                            check_time()
                    if staged_pointer is not None:
                        os.replace(staged_pointer, pointer_path)
                if promote:
                    fsync_directory(root)
            return {"generation": generation, "publication": current.publication, "reused": reused, "promoted": promote,
                    "projection_seconds": projection_seconds, "verification_seconds": verification_seconds,
                    "staged_verification_seconds": staged_verification_seconds, "reuse_check_seconds": reuse_check_seconds,
                    "publish_seconds": perf_counter() - started}
        finally:
            if stage.exists():
                shutil.rmtree(stage)
