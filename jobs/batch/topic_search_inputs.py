"""Pin Topic FAISS inputs and validate current search rights without Spark or FAISS."""
import fcntl
import json
import os
from collections import defaultdict
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from analysis.event_catalog import atomic_json
from analysis.events import digest
from analysis.real_preview import topic_source, validate_topic_space
from analysis.search_contract import checksum, fsync_directory
from analysis.source_rights import RightsStore, unique_fields
from analysis.source_scope import Eligibility, captured_eligibility, permits
from analysis.topic_catalog import TopicCatalog
from analysis.topics import load_policy, load_space
from jobs.batch import topic_gold_publication as gold
from jobs.batch.topic_gold_inputs import Inputs, current_rights, generation_identity, instant, member_ref, pinned_inputs
from jobs.batch.topic_input import TopicInputs

PROFILE = {"contract_version": 1, "algorithm": "IndexFlatIP", "dtype": "float32", "dimension": 1024,
           "ranking": "cosine-float32-key-v1", "document_scope": "pinned-topic-input-v1",
           "topic_scope": "catalog-centroid-v1", "filters": ["source", "topic_id"]}
PROFILE_ID = digest(PROFILE)
TABLES = ("topics", "documents", "topic_documents")
DOC_KEY = ["dataset", "source", "doc_id"]
REVISION_KEY = [*DOC_KEY, "revision_id"]
DOCUMENT_FIELDS = [*REVISION_KEY, "embedding_key", "vector_sha256"]
LINK_FIELDS = ["topic_id", *REVISION_KEY]


def profile_capture(root: Path) -> Path:
    gold.private_directory(root)
    path = root / f"{PROFILE_ID}.json"
    with (root / ".writer.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        if path.exists() or path.is_symlink():
            verify_profile_capture(path)
        else:
            record = {"profile": PROFILE, "available_at": datetime.now(UTC).isoformat()}
            atomic_json(path, {"record": record, "sha256": digest(record)})
            fsync_directory(root)
    return path


def verify_profile_capture(path: Path, *, pit_at: datetime | None = None) -> dict:
    value = read_local_object(path)
    record = value["record"]
    if value["sha256"] != digest(record):
        raise ValueError("Invalid Topic search profile capture checksum")
    verify_profile_record(record, pit_at=pit_at)
    return record


def verify_profile_record(record: dict, *, pit_at: datetime | None = None) -> None:
    if (set(record) != {"profile", "available_at"} or digest(record["profile"]) != PROFILE_ID
            or instant(record["available_at"]) > datetime.now(UTC)):
        raise ValueError("Invalid Topic search profile capture")
    if pit_at is not None and instant(record["available_at"]) > pit_at:
        raise ValueError("PIT search profile was captured after input_as_of")


def search_allowed(rights: Eligibility, row: dict, at: datetime) -> bool:
    return permits(rights, row["dataset"], row["source"], row["doc_id"], row["revision_id"],
                   "index_search", ("vector",), at=at)


def catalog_members(members: list[dict], catalog: dict) -> dict:
    refs = {member_ref(row): row for row in members}
    topics = {row["topic_id"]: row for row in catalog["topics"]}
    by_topic = defaultdict(dict)
    for link in catalog["members"]:
        ref = member_ref(link["document"])
        key = link["topic_id"]
        if ref not in refs or key not in topics or ref in by_topic[key]:
            raise ValueError("Topic search membership disagrees with its pinned input")
        by_topic[key][ref] = refs[ref]
    for key, topic in topics.items():
        if (topic["eligible_count"] != len(by_topic[key]) or
                (topic["status"] == "active" and (not by_topic[key] or topic["centroid"] is None))):
            raise ValueError("Topic search contributions disagree with its pinned catalog")
    return by_topic


def eligible_projection(members, catalog, historical, current, captured_at, now):
    by_topic = catalog_members(members, catalog)
    selected = [row for row in members if search_allowed(historical, row, captured_at)
                and search_allowed(current, row, now)]
    refs = {member_ref(row) for row in selected}
    topics = [topic for topic in catalog["topics"] if topic["status"] == "active"
              and refs.issuperset(by_topic[topic["topic_id"]])]
    links = [{"topic_id": topic["topic_id"], **{key: row[key] for key in REVISION_KEY}}
             for topic in topics for row in by_topic[topic["topic_id"]].values()]
    return selected, topics, links


@dataclass(frozen=True)
class Scope:
    inputs: Inputs
    parent_dir: Path
    parent_generation: str
    mode: str
    active: bool

    @property
    def namespace(self) -> str:
        return "active" if self.active else self.mode

    def validate_parent(self, parent: dict) -> None:
        space = self.inputs.source.space
        validate_topic_space(space)
        if (parent["dataset"] != space.dataset or parent["input_capture"]["embedding_space"] != asdict(space)
                or self.inputs.catalog.space != space
                or tuple(self.parent_dir.parts[-4:]) != ("v1", space.dataset, self.namespace, parent["settings_id"])):
            raise ValueError("G01 dataset, embedding space or profile path differs from the Topic input scope")

    def parent(self) -> dict:
        check_local(self.parent_dir)
        check_local(self.parent_dir / "generations")
        manifest = gold.read_generation(self.parent_dir, self.parent_generation)
        parent = manifest["identity"]
        expected = generation_identity(parent["input_capture"], self.mode, self.active)
        if self.mode not in ("pit", "backfill") or parent != expected:
            raise ValueError("Topic search and G01 identity or mode differ")
        self.validate_parent(parent)
        return parent

    def output_profile(self, root: Path, parent: dict) -> Path:
        self.validate_parent(parent)
        profile = root / "v1" / parent["dataset"] / self.namespace / digest([parent["settings_id"], PROFILE_ID])
        for path in (profile, *profile.parents[:4]):
            check_local(path)
        return profile

    def bindings(self, parent: dict, capture: dict) -> dict:
        self.validate_parent(parent)
        snapshot = parent["input_capture"]
        verify_profile_record(capture, pit_at=instant(snapshot["input_as_of"]) if self.mode == "pit" else None)
        fields = ("silver_snapshot", "coverage_snapshot", "rights_generation", "topic_input_generation",
                  "topic_catalog_generation", "topic_policy_key", "embedding_space")
        return {"schema_version": 1, "profile_id": PROFILE_ID, "g01_settings_id": parent["settings_id"],
                "dataset": parent["dataset"], "topic_gold_generation": self.parent_generation,
                "namespace": self.namespace, "analysis_mode": self.mode, "analysis_as_of": parent["analysis_as_of"],
                "input_as_of": parent["input_as_of"], "search_available_at": capture["available_at"],
                "search_capture_sha256": digest(capture), "g01_capture_sha256": parent["input_capture_sha256"],
                **{key: snapshot[key] for key in fields}}

    @contextmanager
    def guard(self, parent: dict, *, require_head: bool):
        # Match I01 and G01: the G01 writer lock precedes the upstream and Rights locks.
        with ExitStack() as locks:
            if require_head:
                handle = locks.enter_context((self.parent_dir / ".writer.lock").open("rb"))
                fcntl.flock(handle.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
                if gold.pointer(self.parent_dir)[0] != self.parent_generation:
                    raise ValueError("Active G01 changed")
            if self.inputs.source.space.dataset == "real":
                locks.enter_context(current_rights(self.inputs, parent, exact_head=require_head, serving_read=True))
            else:
                locks.enter_context(current_rights(self.inputs, parent, exact_head=require_head))
            catalog = self.inputs.catalog
            current_catalog = catalog.pointers().get("current")
            check_local(catalog.path(current_catalog))
            catalog.read(current_catalog)
            yield self.inputs.source.eligibility()

    def pinned(self, parent: dict):
        self.validate_parent(parent)
        snapshot = parent["input_capture"]
        for path in (self.inputs.silver, self.inputs.source.root, self.inputs.catalog.root,
                     self.inputs.source.root / "generations", self.inputs.catalog.root / "generations",
                     self.inputs.source.root / "generations" / snapshot["topic_input_generation"],
                     self.inputs.catalog.path(snapshot["topic_catalog_generation"])):
            check_local(path)
        batches, members, catalog = pinned_inputs(self.inputs, snapshot)
        dataset = parent["dataset"]
        if any((row["dataset"], row["source"]) != (dataset, topic_source(dataset)) for row in members):
            raise ValueError("Pinned Topic Input members differ from the G01 dataset or source")
        return batches, members, catalog


def check_local(path: Path) -> None:
    if path.is_symlink():
        raise ValueError("Expected a local Topic search artifact")


def read_local_object(path: Path) -> dict:
    check_local(path)
    if not path.is_file():
        raise ValueError("Expected a local regular Topic search file")
    value = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
    if not isinstance(value, dict):
        raise ValueError("Expected a Topic search JSON object")
    return value


def add_scope_arguments(parser) -> None:
    for key in ("silver", "collections", "input", "catalog", "space", "policy", "topic-gold-profile"):
        parser.add_argument(f"--{key}", required=True, type=Path)
    parser.add_argument("--rights", type=Path, help="Read a legacy policy-bound profile")
    parser.add_argument("--topic-gold-generation", required=True)
    parser.add_argument("--mode", choices=("pit", "backfill"), required=True)
    parser.add_argument("--active", action="store_true")


def scope_from_arguments(args) -> Scope:
    space = load_space(args.space)
    inputs = Inputs(args.silver, args.collections, TopicInputs(args.input, RightsStore(args.rights) if args.rights else None, space),
                    TopicCatalog(args.catalog, space, load_policy(args.policy)))
    return Scope(inputs, args.topic_gold_profile, args.topic_gold_generation, args.mode, args.active)


def snapshot_artifacts(root: Path, *, sync: bool = False) -> dict:
    files = {}
    check_local(root)
    for layer, extension in (("parquet", ".parquet"), ("exchange", ".json")):
        layer_path = root / layer
        check_local(layer_path)
        if set(p.name for p in layer_path.iterdir()) != set(TABLES):
            raise ValueError("Invalid Topic search snapshot tables")
        for table in TABLES:
            folder = layer_path / table
            check_local(folder)
            entries = sorted(folder.iterdir())
            if "_SUCCESS" not in {p.name for p in entries} or not any(
                    p.name.startswith("part-") and p.name.endswith(extension) for p in entries):
                raise ValueError("Incomplete Topic search snapshot table")
            for path in entries:
                check_local(path)
                if not path.is_file():
                    raise ValueError("Invalid Topic search snapshot file")
                if sync:
                    path.chmod(0o600)
                    with path.open("rb") as handle:
                        os.fsync(handle.fileno())
                files[str(path.relative_to(root))] = checksum(path)
            if sync:
                folder.chmod(0o700)
                fsync_directory(folder)
        if sync:
            layer_path.chmod(0o700)
            fsync_directory(layer_path)
    return files


def read_snapshot(root: Path) -> dict:
    check_local(root)
    if root.stat().st_mode & 0o077:
        raise PermissionError("Topic search snapshot directory must be private")
    manifest = read_local_object(root / "snapshot.json")
    if (set(manifest) != {"bindings", "capture", "rows", "files"}
            or not isinstance(manifest["rows"], dict) or set(manifest["rows"]) != set(TABLES)
            or any(type(value) is not int or value < 0 for value in manifest["rows"].values())
            or set(p.name for p in root.iterdir()) != {"snapshot.json", "parquet", "exchange"}
            or manifest["files"] != snapshot_artifacts(root)):
        raise ValueError("Invalid Topic search snapshot or checksum mismatch")
    return manifest


def projected_rows(selected, topics, links) -> dict:
    return {
        "documents": [{key: row[key] for key in DOCUMENT_FIELDS} for row in selected],
        "topics": [{"topic_id": row["topic_id"], "vector": row["centroid"]} for row in topics],
        "topic_documents": links,
    }


KEY_FIELDS = {"documents": DOC_KEY, "topics": ("topic_id",), "topic_documents": LINK_FIELDS}


def logical_key(table: str, row: dict) -> tuple[str, ...]:
    return tuple(row[key] for key in KEY_FIELDS[table])


def population_signatures(rows: dict) -> dict:
    signatures = {}
    for table, records in rows.items():
        signatures[table] = {logical_key(table, row): digest(row) for row in records}
        if len(signatures[table]) != len(records):
            raise ValueError(f"Duplicate pinned Topic search key in {table}")
    return signatures


def expected_population(scope: Scope, parent: dict, members: list[dict], catalog: dict) -> dict:
    prior = captured_eligibility(parent["input_capture"])
    with scope.guard(parent, require_head=scope.active) as current:
        return population_signatures(projected_rows(*eligible_projection(
            members, catalog, prior, current, instant(parent["input_as_of"]), datetime.now(UTC))))


def parquet_proof_location(snapshot: Path, manifest: dict) -> tuple[Path, dict]:
    """Locate the Spark read-back proof independently of the exchange."""
    files = {name: value for name, value in manifest["files"].items() if name.startswith("parquet/")}
    identity = {"bindings_sha256": digest(manifest["bindings"]), "parquet_files": files}
    root = snapshot.parent / ".topic-search-snapshots" / "verified-parquet"
    for path in (root.parent, root):
        check_local(path)
    return root / f"{digest(identity)}.json", identity


def parquet_verification(snapshot: Path, manifest: dict, expected: dict) -> tuple[Path, dict]:
    path, identity = parquet_proof_location(snapshot, manifest)
    rows = {table: sorted(signatures.items()) for table, signatures in expected.items()}
    return path, {
        "schema_version": 1, **identity, "logical_population_sha256": digest(rows),
    }


def require_parquet_verification(snapshot: Path, manifest: dict, expected: dict) -> dict:
    path, verification = parquet_verification(snapshot, manifest, expected)
    try:
        if any(parent.stat().st_mode & 0o077 for parent in (path.parent, path.parent.parent)):
            raise PermissionError("Spark Topic search verification must be private")
        recorded = read_local_object(path)
    except FileNotFoundError as error:
        raise ValueError("No Spark read-back proof for these Parquet artifacts; re-export the snapshot") from error
    if digest(recorded) != digest(verification):
        raise ValueError("Topic search Parquet read-back proof differs from the pinned population")
    return recorded


def verified_snapshot(snapshot: Path, scope: Scope, parent: dict, *, expected: dict | None = None) -> tuple[dict, dict]:
    """Verify one physical exchange against its exact G01 and independent Spark read-back."""
    source = read_snapshot(snapshot)
    if digest(source["bindings"]) != digest(scope.bindings(parent, source["capture"])):
        raise ValueError("Spark search snapshot binds different G01 inputs")
    if expected is None:
        _, members, catalog = scope.pinned(parent)
        expected = expected_population(scope, parent, members, catalog)
    return source, require_parquet_verification(snapshot, source, expected)
