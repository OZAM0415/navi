"""Serving's read-only checks of G01 and the independent I01 and F01 publications."""
import fcntl
import json
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from analysis.events import digest
from analysis.source_rights import unique_fields
from analysis.source_scope import Eligibility, captured_eligibility, permits
from analysis import topic_search_artifacts as search
from analysis.topic_industry_rights import require_profile_rights
from analysis.topic_serving_store import INVALID, REVISION_KEY, binding, hash_id, local, read_object
from jobs.batch import topic_gold_publication as gold
from jobs.batch import topic_industry_publication as industry
from jobs.batch.topic_gold_inputs import (
    Inputs, generation_identity, instant, member_ref, serving_rights, validate_silver_dataset,
)
from jobs.batch.topic_input import TopicInputs
from jobs.batch.topic_search_inputs import (
    LINK_FIELDS, TABLES as SEARCH_TABLES, Scope, logical_key, parquet_proof_location, parquet_verification,
    read_snapshot, search_allowed,
)
from jobs.silver_snapshot import batch_directories, select_silver, verified_silver_content

if TYPE_CHECKING:
    from analysis.topic_search import TopicIndexes


class StaleParent(ValueError):
    """An independently published feature points to another G01."""


class PhysicalVectorMismatch(ValueError):
    """Verified immutable inputs disagree about a physical FAISS vector."""


@dataclass(frozen=True)
class IndustryLocation:
    profile: Path
    captures: Path


@dataclass(frozen=True)
class SearchLocation:
    root: Path
    snapshots: tuple[Path, ...]


class SearchSource(NamedTuple):
    reference: dict
    folder: Path
    manifest: dict
    snapshot: Path
    exchange: dict
    proof: dict


def artifact_version(manifest: dict) -> None:
    if type(manifest.get("schema_version")) is not int or manifest["schema_version"] != 1:
        raise ValueError("Unsupported upstream schema version")


def checked_head(root: Path) -> str | None:
    path = root / "current.json"
    if not path.exists() and not path.is_symlink():
        return None
    value = read_object(path)
    if (set(value) != {"current", "previous"} or not hash_id(value["current"])
            or (value["previous"] is not None and not hash_id(value["previous"]))):
        raise ValueError("Invalid upstream publication pointer")
    return value["current"]


def document_key(row: dict) -> tuple[str, ...]:
    return tuple(row[key] for key in REVISION_KEY)


def display_allowed(rights: Eligibility, row: dict, field: str, now: datetime) -> bool:
    return all(permits(rights, *document_key(row), purpose, (field,), at=now)
               for purpose in ("persist_metadata", "display_evidence"))


@contextmanager
def current_topic_input(source: TopicInputs, silver: Path, verification_root: Path) -> Iterator[
    tuple[dict, list[dict], list[Path], Eligibility]
]:
    """Pin the current Silver and Topic Input with read-only shared locks."""
    with (
        local(silver / ".writer.lock").open("rb") as silver_lock,
        local(source.root / ".writer.lock").open("rb") as input_lock,
    ):
        for lock in (silver_lock, input_lock):
            fcntl.flock(lock.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
        with source.policy_lock(read_only=True, blocking=False):
            dataset = source.space.dataset
            validate_silver_dataset(silver, dataset)
            manifest, members = source._read(source._pointer().get("current"))
            identity = manifest["identity"]
            cutoff = identity["silver_as_of"]
            if instant(cutoff) > datetime.now(UTC):
                raise ValueError("Topic Input uses a future Silver cutoff")
            batches, reference = select_silver(silver, cutoff)
            if reference != identity["silver_snapshot"] or batches != batch_directories(silver):
                raise ValueError("Topic Input does not cover the current Silver head")
            if dataset == "real":
                verified_silver_content(silver, batches, verification_root)
            if source.rights is None:
                source._check_rights(identity["rights_generation"], members)
            yield manifest, members, batches, source.eligibility()


@dataclass(frozen=True)
class Authority:
    inputs: Inputs
    gold_dir: Path
    mode: str
    active: bool
    industry_location: IndustryLocation | None = None
    search_location: SearchLocation | None = None

    @property
    def namespace(self) -> str:
        return "active" if self.active else self.mode

    def directory(self, root: Path) -> Path:
        result = root / "v1" / self.inputs.source.space.dataset / self.namespace / self.gold_dir.name
        if not hash_id(self.gold_dir.name) or any(path.is_symlink() for path in (result, *result.parents[:4])):
            raise ValueError("Invalid Topic Serving profile directory")
        return result

    def active_generation(self) -> str | None:
        if not self.active:
            raise ValueError("Active lookup requires the active profile")
        return checked_head(self.gold_dir)

    def scope(self, generation: str) -> Scope:
        return Scope(self.inputs, self.gold_dir, generation, self.mode, self.active)

    def parent(self, generation: str) -> tuple[dict, dict]:
        if not hash_id(generation):
            raise ValueError("Invalid G01 generation")
        local(self.gold_dir, directory=True)
        local(self.gold_dir / "generations", directory=True)
        manifest_path = self.gold_dir / "generations" / generation / "manifest.json"
        declared = read_object(manifest_path)
        artifact_version(declared)
        manifest = gold.read_generation(self.gold_dir, generation)
        if digest(manifest) != digest(declared):
            raise ValueError("G01 Manifest changed during verification")
        parent = manifest["identity"]
        capture = parent["input_capture"]
        artifact_version(capture)
        self.scope(generation).validate_parent(parent)
        if digest(parent) != digest(generation_identity(capture, self.mode, self.active)):
            raise ValueError("G01 identity or mode does not match the Serving profile")
        common = ("topic_catalog_generation", "topic_input_generation", "silver_snapshot", "silver_batches",
                  "coverage_snapshot", "rights_generation", "topic_policy_key", "embedding_space")
        return parent, {
            "dataset": parent["dataset"], "namespace": self.namespace, "topic_gold_generation": generation,
            "g01_settings_id": parent["settings_id"], "g01_capture_sha256": parent["input_capture_sha256"],
            "g01_manifest_sha256": digest(manifest),
            "analysis_mode": parent["analysis_mode"], "analysis_as_of": parent["analysis_as_of"],
            "input_as_of": parent["input_as_of"], **{key: capture[key] for key in common},
        }

    def pinned(self, parent: dict):
        scope = self.scope(digest(parent))
        snapshot = parent["input_capture"]
        catalog = read_object(self.inputs.catalog.path(snapshot["topic_catalog_generation"]))
        artifact_version(catalog)
        result = scope.pinned(parent)
        if digest(catalog) != digest(result[2]):
            raise ValueError("Pinned Catalog changed during verification")
        return result

    @contextmanager
    def guard(self, generation: str, parent: dict, *, active: bool):
        with self.publication_guard(generation, parent, active=active) as (rights, check_time):
            yield rights
            check_time()

    @contextmanager
    def publication_guard(self, generation: str, parent: dict, *, active: bool):
        """Hold writer-created locks and supply a check for the publication boundary."""
        with ExitStack() as locks:
            if active:
                handle = locks.enter_context(local(self.gold_dir / ".writer.lock").open("rb"))
                fcntl.flock(handle.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
                if self.active_generation() != generation:
                    raise StaleParent("Active G01 changed")
            source, catalog = self.inputs.source, self.inputs.catalog
            local(source.pointer)
            local(catalog.pointer)
            checked = locks.enter_context(serving_rights(self.inputs, parent, exact_head=active))
            current_catalog = catalog.pointers()["current"]
            local(catalog.path(current_catalog))
            current = read_object(catalog.path(current_catalog))
            artifact_version(current)
            if digest(current) != digest(catalog.read(current_catalog)):
                raise ValueError("Current Catalog changed during verification")
            yield checked

    def industry(self, generation: str, parent: dict, exact: str | None = None) -> tuple[dict, Path] | None:
        location = self.industry_location
        if location is None:
            if parent["dataset"] == "real":
                raise PermissionError("No approved real industry profiles are available")
            return None
        if any(path.is_symlink() for path in (location.profile, *location.profile.parents[:3], location.captures)):
            raise ValueError("Expected local I01 directories")
        candidate = checked_head(location.profile) if exact is None else exact
        if candidate is None:
            if parent["dataset"] == "real":
                raise PermissionError("No approved real industry publication is available")
            return None
        if not hash_id(candidate):
            raise ValueError("Invalid I01 generation ID")
        manifest_path = location.profile / "generations" / candidate / "manifest.json"
        declared = read_object(manifest_path)
        artifact_version(declared)
        manifest = industry.read_manifest(location.profile, candidate)
        if digest(manifest) != digest(declared):
            raise ValueError("I01 Manifest changed during verification")
        identity = manifest["identity"]
        if identity["topic_gold_generation"] != generation:
            raise StaleParent("I01 has another G01")
        capture_hash = identity["industry_capture_sha256"]
        if not hash_id(capture_hash):
            raise ValueError("Invalid I01 capture ID")
        capture = read_object(location.captures / f"{capture_hash}.json")
        artifact_version(capture)
        if (digest(capture) != capture_hash or capture["space"] != parent["input_capture"]["embedding_space"]
                or instant(capture["available_at"]) > datetime.now(UTC)
                or digest(identity) != digest(industry.generation_identity_for(parent, generation, capture, self.active))
                or tuple(location.profile.parts[-4:]) != (
                    "v1", parent["dataset"], self.namespace,
                    industry.output_profile(Path(), identity).name,
                )):
            raise ValueError("I01 capture, asset references or settings mismatch")
        if parent["dataset"] == "real":
            require_profile_rights(capture["industry_inputs"], self.inputs.source.eligibility(),
                                   capture["available_at"], datetime.now(UTC))
        verified = industry.read_generation(location.profile, candidate)
        return {
            "generation": candidate, "profile": location.profile.name,
            "manifest_sha256": digest(verified), "capture_sha256": capture_hash,
            "available_at": capture["available_at"], "assets": capture["industry_inputs"],
        }, location.profile / "generations" / candidate

    def search(self, generation: str, parent: dict, exact: str | None = None, *,
               verify_population: bool = False) -> SearchSource | None:
        location = self.search_location
        if location is None:
            return None
        scope = self.scope(generation)
        profile = scope.output_profile(location.root, parent)
        if exact is None:
            if not profile.exists():
                return None
            names = search.pointer(profile)
            if not names:
                return None
            exact = names[0]
        folder, manifest = search.manifest_for(profile, exact)
        bindings = manifest["identity"]["bindings"]
        if bindings["topic_gold_generation"] != generation:
            raise StaleParent("F01 has another G01")
        capture = read_object(folder / "capture.json")
        if digest(bindings) != digest(scope.bindings(parent, capture)):
            raise ValueError("F01 publication does not bind the exact G01 and search capture")
        sources = []
        for snapshot in location.snapshots:
            # An unrelated damaged snapshot must not mask this publication's original one.
            try:
                declared = read_object(local(snapshot, directory=True) / "snapshot.json")
                if digest(declared) == manifest["snapshot_sha256"]:
                    sources.append(snapshot)
            except INVALID:
                continue
        for snapshot in sources:
            try:
                source = read_snapshot(snapshot)
                if digest(source) != manifest["snapshot_sha256"] or digest(source["bindings"]) != digest(bindings):
                    raise ValueError("F01 physical publication uses a different Spark snapshot")
                path, identity = parquet_proof_location(snapshot, source)
                if any(local(parent_path, directory=True).stat().st_mode & 0o077
                       for parent_path in (path.parent, path.parent.parent)):
                    raise PermissionError("F01 Parquet verification requires a private location")
                proof = read_object(path)
                artifact_version(proof)
                if (set(proof) != {*identity, "schema_version", "logical_population_sha256"}
                        or not hash_id(proof["logical_population_sha256"])
                        or digest({key: proof[key] for key in identity}) != digest(identity)):
                    raise ValueError("F01 Parquet verification does not bind this snapshot")
                search.check_payloads(folder, manifest)
                if verify_population:
                    expected = exchange_signatures(snapshot, source)
                    if digest(proof) != digest(parquet_verification(snapshot, source, expected)[1]):
                        raise ValueError("F01 proof differs from the population of its original exchange")
                    verify_physical_mapping(folder, expected)
                reference = {
                    "generation": manifest["generation"], "publication": exact, "profile": profile.name,
                    "manifest_sha256": digest(manifest), "snapshot_sha256": digest(source),
                    "proof_sha256": digest(proof), "population_sha256": proof["logical_population_sha256"],
                    "available_at": bindings["search_available_at"],
                }
                return SearchSource(reference, folder, manifest, snapshot, source, proof)
            except INVALID:
                continue
        raise ValueError("Missing or damaged evidence for the original F01 physical publication")



def exchange_signatures(snapshot: Path, source: dict, *,
                        check_vector: Callable[[str, tuple[str, ...], list], None] | None = None) -> dict:
    """Check the certified original population without materializing all vectors."""
    signatures = {name: {} for name in SEARCH_TABLES}
    for name, table in signatures.items():
        prefix = f"exchange/{name}/part-"
        for file in sorted(path for path in source["files"] if path.startswith(prefix) and path.endswith(".json")):
            with local(snapshot / file).open("rb") as stream:
                for line in stream:
                    row = json.loads(line, object_pairs_hook=unique_fields)
                    key = logical_key(name, row)
                    if key in table:
                        raise ValueError("Duplicate F01 original exchange key")
                    if name != "topic_documents":
                        vector = row["vector"]
                        if name == "documents":
                            del row["vector"]
                            if digest(vector) != row["vector_sha256"]:
                                raise ValueError("F01 original exchange document vector differs from its digest")
                        if check_vector is not None:
                            check_vector(name, key, vector)
                    table[key] = digest(row)
        if len(table) != source["rows"][name]:
            raise ValueError("F01 original exchange count differs")
    return signatures


def verify_physical_mapping(folder: Path, expected: dict) -> None:
    """Prevent another valid snapshot of the same G01 from certifying different postings."""
    for name, signatures in expected.items():
        seen = set()
        with local(folder / f"{name}.jsonl").open("rb") as stream:
            for line in stream:
                value = json.loads(line, object_pairs_hook=unique_fields)
                rows = [dict(zip(LINK_FIELDS, value, strict=True))] if name == "topic_documents" else value
                for row in rows:
                    key = logical_key(name, row)
                    if key not in signatures or key in seen or (name != "topics" and digest(row) != signatures[key]):
                        raise ValueError("F01 physical mapping differs from its certified Spark exchange")
                    seen.add(key)
        if seen != signatures.keys():
            raise ValueError("F01 physical mapping omits certified logical rows")


def verify_physical_vectors(source: SearchSource, indexes: "TopicIndexes") -> None:
    verify_index_vectors(source.folder, source.snapshot, source.exchange, source.proof, indexes)


def verify_index_vectors(folder: Path, snapshot: Path, exchange: dict, proof: dict, indexes: "TopicIndexes") -> None:
    """Match each original exchange vector to the actual float32 bytes of its posting."""
    from analysis.vector_search import unit_float32, vector_signature

    physical = {name: {} for name in ("topics", "documents")}
    for name, index, groups in (("topics", indexes.topic_index, indexes.topics),
                                ("documents", indexes.document_index, indexes.documents)):
        positions = set()
        for position, group in enumerate(groups):
            signature = vector_signature(index.reconstruct(position))
            if signature in positions:
                raise PhysicalVectorMismatch("F01 physical vector is duplicated across positions")
            positions.add(signature)
            for ref in group:
                physical[name][logical_key(name, vars(ref))] = signature

    mismatch = None

    def check(name: str, key: tuple[str, ...], vector: list) -> None:
        nonlocal mismatch
        if mismatch is None and physical[name].pop(key, None) != vector_signature(unit_float32(vector)):
            mismatch = name

    expected = exchange_signatures(snapshot, exchange, check_vector=check)
    if digest(proof) != digest(parquet_verification(snapshot, exchange, expected)[1]):
        raise ValueError("F01 proof differs from the population of its original exchange")
    # Only a mismatch against the confirmed proof can be cached as permanent for this binding.
    if mismatch is not None:
        raise PhysicalVectorMismatch(f"F01 physical vector differs from its certified Spark exchange in {mismatch}")
    if any(physical.values()):
        raise PhysicalVectorMismatch("F01 physical vectors include keys outside the certified Spark exchange")
    verify_physical_mapping(folder, expected)


def validate_search_rights(folder: Path, parent: dict, rights: Eligibility, members: list[dict]) -> None:
    """Check every indexed revision, including all contributors of every indexed Topic."""
    pinned = {document_key(row): row for row in members}
    historical = captured_eligibility(parent["input_capture"])
    at, now = instant(parent["input_as_of"]), datetime.now(UTC)
    indexed = set()
    with local(folder / "documents.jsonl").open("rb") as stream:
        for line in stream:
            group = json.loads(line, object_pairs_hook=unique_fields)
            if not isinstance(group, list) or not group:
                raise ValueError("Invalid F01 document mapping")
            for ref in group:
                key = document_key(ref)
                row = pinned[key]
                if key in indexed or member_ref(ref) != member_ref(row):
                    raise ValueError("F01 document mapping is not the pinned revision or vector")
                indexed.add(key)
                if not (search_allowed(historical, row, at) and search_allowed(rights, row, now)):
                    raise PermissionError("F01 document no longer permits search")
    # F01's original population proof checked Centroids against these exact references.
    with local(folder / "topic_documents.jsonl").open("rb") as stream:
        for line in stream:
            link = json.loads(line)
            if not isinstance(link, list) or len(link) != 5 or tuple(link[1:]) not in indexed:
                raise ValueError("F01 Centroid contributor does not resolve to an indexed revision")


def feature_state(attempt):
    try:
        item = attempt()
        return binding("ready", item[0]) if item is not None else binding("not_ready"), item
    except StaleParent:
        return binding("stale_parent"), None
    except PermissionError:
        return binding("unavailable"), None
    except INVALID:
        return binding("corrupt"), None
