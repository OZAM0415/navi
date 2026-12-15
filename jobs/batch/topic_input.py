"""Build a committed Topic input generation for a single Silver and embedding dataset."""

import argparse
import fcntl
import json
import math
import os
import shutil
from collections.abc import Iterable
from contextlib import nullcontext
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from ai.contract import DIMENSION, ContractError, embedding_key, model_for, validate_silver_ids, vector_norm
from analysis.event_catalog import atomic_json
from analysis.events import EmbeddingSpace, canonical, digest, utc
from analysis.real_preview import topic_source, validate_topic_space
from analysis.search_contract import HASH, checksum, fsync_directory, private_publication_stage, read_topic_pointer
from analysis.source_rights import RightsSnapshot, RightsStore, nonempty, unique_fields
from analysis.source_scope import Eligibility, SourceScope
from jobs.silver_snapshot import select_silver, verified_silver_content

PURPOSES = ("persist_vector", "analyze")
DOCUMENT_FIELDS = ("doc_id", "revision_id", "source", "source_record_id", "collection_id", "bronze_sha256")
ROW_FIELDS = {
    "members": {*DOCUMENT_FIELDS, "dataset", "observed_at", "embedding_key", "vector_sha256"},
    "vectors": {"embedding_key", "vector"},
    "changes": {"change_id", "dataset", "source", "doc_id", "kind", "previous_revision_id", "revision_id"},
}
TABLES = tuple(ROW_FIELDS)


def operation_input_evidence(silver_ref: str, snapshot: Eligibility, state: Path, space: EmbeddingSpace,
                             cutoff: str, at: datetime) -> list:
    active = [rule["policy_id"] for rule in snapshot.policies
              if datetime.fromisoformat(rule["effective_from"]) <= at
              and (rule["expires_at"] is None or at < datetime.fromisoformat(rule["expires_at"]))] if (
                  isinstance(snapshot, RightsSnapshot)) else []
    space_state = state / "v1" / space.dataset / space.inference_mode
    files = {path.relative_to(space_state).as_posix(): checksum(path) for path in space_state.glob("*/*.json")}
    return [silver_ref, snapshot.generation, active, asdict(space), files, utc(cutoff)]


def decisions(snapshot: RightsSnapshot, member: dict, at: datetime) -> dict | None:
    result = {}
    for purpose in PURPOSES:
        decision = snapshot.decide(member["dataset"], member["source"], member["doc_id"], member["revision_id"],
                                   purpose, ("vector",), at=at)
        if decision.status != "allowed":
            return None
        result[purpose] = asdict(decision)
    # Match the JSON form used when validating previously published rows.
    return json.loads(canonical(result))


def member_eligibility(snapshot: Eligibility, member: dict, at: datetime) -> dict | None:
    if isinstance(snapshot, SourceScope):
        if snapshot.contains(member["dataset"], member["source"]):
            return {"scope_generation": snapshot.generation}
        return None
    evidence = decisions(snapshot, member, at)
    return {"decisions": evidence} if evidence is not None else None


def matches_eligibility(snapshot: Eligibility, member: dict, at: datetime) -> bool:
    expected = member_eligibility(snapshot, member, at)
    return expected is not None and all(member.get(key) == value for key, value in expected.items())


def valid_real_embedding_key(row: dict) -> bool:
    doc_id, revision_id = row["doc_id"], row["revision_id"]
    try:
        validate_silver_ids(doc_id, revision_id)
    except ContractError:
        return False
    return row["embedding_key"] == embedding_key(model_for("cuda"), "real", doc_id, revision_id)


def eligible_members(
    rows: Iterable[dict], space: EmbeddingSpace, snapshot: Eligibility, at: datetime,
) -> tuple[list[dict], list[dict]]:
    """Accept completed rows for a single, already-selected current Silver revision per document."""
    validate_topic_space(space)
    source = topic_source(space.dataset)
    is_mock = space.dataset == "mock"
    identity = asdict(space)
    members, vectors = {}, {}
    for row in rows:
        if (row.get("source") != source or row.get("is_mock") is not is_mock or row.get("status") != "embedded"
                or any(row.get(key) != val for key, val in identity.items())):
            continue
        if not all(nonempty(row.get(key)) for key in (*DOCUMENT_FIELDS, "observed_at", "embedding_key")):
            continue
        if not HASH.fullmatch(row["embedding_key"]) or not HASH.fullmatch(row["bronze_sha256"]):
            continue
        if not is_mock and (row.get("embedding_source") != source or not valid_real_embedding_key(row)):
            continue
        member = {key: row[key] for key in DOCUMENT_FIELDS}
        member.update(dataset=space.dataset, observed_at=utc(row["observed_at"]), embedding_key=row["embedding_key"])
        eligibility = member_eligibility(snapshot, member, at)
        if eligibility is None:
            continue
        vector = row.get("vector")
        try:
            normalized = math.isclose(vector_norm(vector), 1, abs_tol=1e-5)
        except ValueError:
            continue
        if not normalized:
            continue
        member.update(vector_sha256=digest(vector), **eligibility)
        key = (member["source"], member["doc_id"])
        if key in members and members[key] != member:
            raise ValueError("Conflicting embeddings for the selected current document")
        members[key] = member
        vectors[key] = {"embedding_key": member["embedding_key"], "vector": vector}
    keys = sorted(members)
    return [members[key] for key in keys], [vectors[key] for key in keys]


def write_rows(file: Path, rows: list[dict]) -> str:
    with file.open("xb") as stream:
        for row in rows:
            stream.write(canonical(row) + b"\n")
        stream.flush()
        os.fsync(stream.fileno())
    file.chmod(0o600)
    return checksum(file)


def _read_rows(folder: Path, table: str) -> list[dict]:
    filename = f"{table}.jsonl"
    rows = []
    for number, line in enumerate((folder / filename).read_bytes().splitlines(), start=1):
        try:
            row = json.loads(line)
        except (ValueError, RecursionError) as error:
            raise ValueError(f"Invalid Topic input {filename} row {number} JSON") from error
        if not isinstance(row, dict):
            raise ValueError(f"Topic input {filename} row {number} must be an object")
        missing = ROW_FIELDS[table] - row.keys()
        if table == "members":
            if "scope_generation" in row:
                generation = row["scope_generation"]
                if "decisions" in row or not isinstance(generation, str) or not HASH.fullmatch(generation):
                    raise ValueError("Invalid Topic input member eligibility")
            elif "decisions" not in row:
                missing.add("decisions or scope_generation")
        if table == "changes" and row.get("kind") == "removed":
            missing |= {"reason", "scope_generation" if "scope_generation" in row else "decision_id"} - row.keys()
        if missing:
            fields = ", ".join(sorted(missing))
            raise ValueError(f"Topic input {filename} row {number} is missing required fields: {fields}")
        rows.append(row)
    return rows


def changes(
    previous: list[dict], members: list[dict], snapshot: Eligibility, at: datetime,
) -> list[dict]:
    def keyed(rows: list[dict]) -> dict:
        return {(row["source"], row["doc_id"]): row for row in rows}

    old, new = keyed(previous), keyed(members)
    result = []
    for source, doc_id in sorted(old.keys() | new.keys()):
        before, after = old.get((source, doc_id)), new.get((source, doc_id))
        if before == after:
            continue
        if before is None:
            kind = "added"
        elif after is None:
            kind = "removed"
        elif before["revision_id"] != after["revision_id"]:
            kind = "revision_replaced"
        else:
            kind = "updated"
        current = after if after is not None else before
        change = {"dataset": current["dataset"], "source": source, "doc_id": doc_id, "kind": kind,
                  "previous_revision_id": before["revision_id"] if before else None,
                  "revision_id": after["revision_id"] if after else None}
        if kind == "removed":
            if isinstance(snapshot, SourceScope):
                change["reason"] = ("no_current_eligible_embedding" if snapshot.contains(before["dataset"], source)
                                    else "source_outside_scope")
                change["scope_generation"] = snapshot.generation
            else:
                verdict = snapshot.decide(before["dataset"], source, doc_id, before["revision_id"],
                                          "analyze", ("vector",), at=at)
                change["reason"] = verdict.reason if verdict.status != "allowed" else "no_current_eligible_embedding"
                change["decision_id"] = verdict.decision_id
        result.append(change)
    return result


class TopicInputs:
    def __init__(self, root: Path, rights: RightsStore | None, space: EmbeddingSpace) -> None:
        validate_topic_space(space)
        if space.dimension != DIMENSION:
            raise ValueError("Topic inputs require a 1,024-dimensional space")
        self.rights, self.space = rights, space
        self.source = topic_source(space.dataset)
        self.scope = SourceScope(space.dataset, self.source)
        self.root = root / "v1" / space.dataset / digest(asdict(space))
        self.pointer = self.root / "current.json"

    def _pointer(self) -> dict:
        return read_topic_pointer(self.pointer)

    def eligibility(self) -> Eligibility:
        return self.rights.load() if self.rights is not None else self.scope

    def policy_lock(self, *, read_only: bool = False, blocking: bool = True):
        if self.rights is None:
            return nullcontext()
        return self.rights.locked(read_only=read_only, blocking=blocking)

    @property
    def legacy_policy_paths(self) -> tuple[Path, ...]:
        return (self.rights.path,) if self.rights is not None else ()

    def _read(self, generation: str) -> tuple[dict, list[dict]]:
        if not isinstance(generation, str) or not HASH.fullmatch(generation):
            raise ValueError("Invalid Topic input generation")
        folder = self.root / "generations" / generation
        try:
            manifest = json.loads((folder / "manifest.json").read_bytes(), object_pairs_hook=unique_fields)
        except (ValueError, RecursionError) as error:
            raise ValueError("Invalid Topic input manifest JSON") from error
        if (not isinstance(manifest, dict) or type(manifest.get("schema_version")) is not int
                or manifest["schema_version"] != 1 or manifest.get("generation") != generation):
            raise ValueError("Invalid Topic input manifest")

        files = manifest.get("files")
        if (not isinstance(files, dict) or files.keys() != set(TABLES)
                or not all(isinstance(value, str) and HASH.fullmatch(value) for value in files.values())):
            raise ValueError("Invalid Topic input manifest file checksums")

        identity = manifest.get("identity")
        hash_fields = ("silver_snapshot", "rights_generation", "members_sha256", "vectors_sha256", "changes_sha256")
        if not isinstance(identity, dict) or not {*hash_fields, "space", "silver_as_of", "parent"} <= identity.keys():
            raise ValueError("Invalid Topic input manifest identity fields")
        space, parent, cutoff = identity["space"], identity["parent"], identity["silver_as_of"]
        references = [identity[field] for field in hash_fields]
        if "operation_input_ref" in identity:
            references.append(identity["operation_input_ref"])
        if parent is not None:
            references.append(parent)
        if (not isinstance(space, dict) or type(space.get("dimension")) is not int or space != asdict(self.space)
                or not isinstance(cutoff, str)
                or not all(isinstance(value, str) and HASH.fullmatch(value) for value in references)):
            raise ValueError("Invalid Topic input manifest identity")
        try:
            utc(cutoff)
        except (ValueError, OverflowError) as error:
            raise ValueError("Invalid Topic input manifest Silver cutoff") from error
        if digest(identity) != generation:
            raise ValueError("Invalid Topic input manifest identity digest")

        for table, expected in files.items():
            if checksum(folder / f"{table}.jsonl") != expected:
                raise ValueError("Topic input checksum mismatch")
        members = _read_rows(folder, "members")
        vectors = _read_rows(folder, "vectors")
        delta = _read_rows(folder, "changes")
        for change in delta:
            if change.pop("change_id") != digest([generation, change]):
                raise ValueError("Topic input change ID mismatch")
        if (digest(members) != identity["members_sha256"] or digest(vectors) != identity["vectors_sha256"]
                or digest(delta) != identity["changes_sha256"]):
            raise ValueError("Topic input rows do not match identity")
        return manifest, members

    def _check_rights(self, generation: str, members: list[dict]) -> None:
        current = self.eligibility()
        if generation != current.generation:
            raise ValueError("Topic input rights generation changed")
        now = datetime.now(UTC)
        for row in members:
            if (row["dataset"] != self.space.dataset or row["source"] != self.source
                    or (self.space.dataset == "real" and not valid_real_embedding_key(row))):
                raise ValueError("Topic input member does not match its dataset and embedding space")
            if not matches_eligibility(current, row, now):
                raise ValueError("Topic input member no longer matches its source scope or historical policy")

    def read_current(self) -> dict | None:
        with self.policy_lock():
            pointer = self._pointer()
            candidates = (pointer.get("current"), pointer.get("previous") if pointer.get("previous_safe") is True else None)
            for generation in candidates:
                if generation is None:
                    continue
                try:
                    manifest, rows = self._read(generation)
                    self._check_rights(manifest["identity"]["rights_generation"], rows)
                except (OSError, ValueError, TypeError, KeyError):
                    continue
                return manifest
        return None

    def publish(
        self, silver_snapshot: str, silver_as_of: str, snapshot: Eligibility, members: list[dict], vectors: list[dict],
        *, operation_input_ref: str | None = None,
    ) -> dict:
        if not isinstance(silver_snapshot, str) or not HASH.fullmatch(silver_snapshot):
            raise ValueError("Expected a committed Silver snapshot")
        if len({row["doc_id"] for row in members}) != len(members) or any(
            row["embedding_key"] != vector["embedding_key"] or row["vector_sha256"] != digest(vector["vector"])
            for row, vector in zip(members, vectors, strict=True)
        ):
            raise ValueError("Topic members and vectors do not match")
        identity = {
            "space": asdict(self.space), "silver_snapshot": silver_snapshot, "silver_as_of": utc(silver_as_of),
            "rights_generation": snapshot.generation, "members_sha256": digest(members), "vectors_sha256": digest(vectors),
        }
        if operation_input_ref is not None:
            if not HASH.fullmatch(operation_input_ref):
                raise ValueError("Invalid Topic Input operation reference")
            identity["operation_input_ref"] = operation_input_ref
        generations = self.root / "generations"
        generations.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.root / ".writer.lock").open("a") as writer:
            fcntl.flock(writer.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            active = self._pointer().get("current")
            # An intact head is required to compute changes. A read fallback does not change that base.
            parent, previous_rows = self._read(active) if active is not None else (None, [])
            if parent:
                old_identity = parent["identity"]
                if identity["silver_as_of"] < old_identity["silver_as_of"]:
                    raise ValueError("Cannot replace Topic inputs with an earlier Silver cutoff")
                if identity == {key: old_identity.get(key) for key in identity}:
                    with self.policy_lock():
                        self._check_rights(snapshot.generation, members)
                    return parent

            identity["parent"] = parent["generation"] if parent else None
            delta = changes(previous_rows, members, snapshot, datetime.now(UTC))
            identity["changes_sha256"] = digest(delta)
            generation = digest(identity)
            stage = private_publication_stage(self.root)
            try:
                delta = [{"change_id": digest([generation, change]), **change} for change in delta]
                files = {name: write_rows(stage / f"{name}.jsonl", rows) for name, rows in (
                    ("members", members), ("vectors", vectors), ("changes", delta),
                )}
                manifest = {"schema_version": 1, "generation": generation, "identity": identity, "files": files}
                atomic_json(stage / "manifest.json", manifest)
                fsync_directory(stage)
                with self.policy_lock():
                    self._check_rights(snapshot.generation, members)
                    target = generations / generation
                    if target.exists():
                        stored, _ = self._read(generation)
                        if stored != manifest:
                            raise ValueError("Topic input publication does not match its generation")
                    else:
                        os.rename(stage, target)
                        fsync_directory(generations)
                    atomic_json(self.pointer, {
                        "current": generation, "previous": identity["parent"],
                        "previous_safe": all(change["kind"] == "added" for change in delta),
                    })
                    fsync_directory(self.root)
                return manifest
            finally:
                if stage.exists():
                    shutil.rmtree(stage)


def spark_rows(spark, batches: list[Path], silver: Path, state: Path, space: EmbeddingSpace, cutoff: str, maximum: int):
    from pyspark.sql import functions as F

    from jobs.batch.search_snapshot import COMPLETED, KEYS
    from jobs.streaming.bronze_to_silver import read_current_documents

    source = topic_source(space.dataset)
    is_mock = space.dataset == "mock"
    documents = read_current_documents(spark, silver, batches=batches, observed_through=datetime.fromisoformat(cutoff))
    documents = (documents.where((F.col("is_mock") == F.lit(is_mock)) & (F.col("source") == F.lit(source))).select(
        *DOCUMENT_FIELDS, "is_mock", F.date_format("last_observed_at", "yyyy-MM-dd'T'HH:mm:ss.SSSSSSXXX").alias("observed_at"),
    ))
    paths = sorted(str(path) for path in (state / "v1" / space.dataset / space.inference_mode).glob("*/*.json"))
    if not paths:
        return []
    schema = COMPLETED + ", embedding_key STRING"
    if not is_mock:
        schema += ", source STRING"
    completed = spark.read.schema(schema).option("mode", "FAILFAST").json(paths)
    allowed_space = F.lit(True)
    for field, value in asdict(space).items():
        allowed_space &= F.col(field) == F.lit(value)
    if not is_mock:
        allowed_space &= F.col("source") == F.lit(source)
    completed = completed.where(allowed_space & (F.col("status") == "embedded"))
    if not is_mock:
        completed = completed.withColumnRenamed("source", "embedding_source")
    rows = (documents.join(completed, KEYS)
            .distinct().limit(maximum + 1).collect())
    if len(rows) > maximum:
        raise ValueError("Topic input exceeds the verification row limit; no partial snapshot is published")
    return [row.asDict() for row in rows]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("silver-root", "embedding-state", "space", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--rights", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--as-of", required=True, help="Silver cutoff with UTC offset")
    parser.add_argument("--max-rows", type=int, default=1000)
    parser.add_argument("--operation-input-ref")
    parser.add_argument("--silver-verification-root", type=Path)
    args = parser.parse_args()
    space = EmbeddingSpace(**json.loads(args.space.read_bytes()))
    if not 1 <= args.max_rows <= 1000:
        parser.error("Expected a verification row limit from 1 to 1000")
    output = args.output.resolve()
    if any(output.is_relative_to(path.resolve()) or path.resolve().is_relative_to(output)
           for path in (args.silver_root, args.embedding_state, args.rights) if path is not None):
        parser.error("Use a separate Topic input output root")
    rights = RightsStore(args.rights) if args.rights is not None else None
    store = TopicInputs(output, rights, space)

    from pyspark.sql import SparkSession

    snapshot = store.eligibility()
    started = datetime.now(UTC)
    cutoff = utc(args.as_of)
    silver = args.silver_root.resolve() / "v1" / space.dataset
    batches, reference = select_silver(silver, cutoff)

    def validate_operation_inputs() -> None:
        if args.operation_input_ref is None:
            return
        with (silver / ".writer.lock").open("rb") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
            if select_silver(silver, cutoff) != (batches, reference):
                raise ValueError("Committed Silver selection changed during Topic Input")
            current_silver = verified_silver_content(silver, batches, args.silver_verification_root)
            actual = operation_input_evidence(
                current_silver, store.eligibility(), args.embedding_state, space, cutoff, datetime.now(UTC),
            )
            if digest(actual) != args.operation_input_ref:
                raise ValueError("Topic Input operation inputs no longer match the scheduled reference")

    validate_operation_inputs()
    spark = SparkSession.builder.appName("nabi-topic-input").getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        rows = spark_rows(spark, batches, silver, args.embedding_state, space, cutoff, args.max_rows)
        members, vectors = eligible_members(rows, space, snapshot, started)
        validate_operation_inputs()
        manifest = store.publish(reference, cutoff, snapshot, members, vectors, operation_input_ref=args.operation_input_ref)
        print(json.dumps({"generation": manifest["generation"], "documents": len(members)}), flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
