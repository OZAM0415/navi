"""Export frozen Topic Search Parquet and CPU exchange JSONL with Spark."""
import argparse
import fcntl
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from pyspark.sql import SparkSession, functions as F

from analysis.event_catalog import atomic_json
from analysis.real_preview import topic_source
from analysis.search_contract import fsync_directory, private_publication_stage
from analysis.source_scope import captured_eligibility
from jobs.batch.topic_gold_inputs import collection_paths
from jobs.batch.topic_search_inputs import (
    DOCUMENT_FIELDS, LINK_FIELDS, REVISION_KEY, Scope, add_scope_arguments, eligible_projection, instant,
    parquet_verification, population_signatures, profile_capture, projected_rows, scope_from_arguments,
    snapshot_artifacts, verify_profile_capture,
)
from jobs.batch.topic_gold_publication import private_directory, table_artifacts
from jobs.batch.topic_trends import duplicate_keys
from jobs.streaming.bronze_to_silver import read_current_documents
from jobs.streaming.topic_assignment import require_separate

REVISION_SCHEMA = ", ".join(f"{field} string" for field in REVISION_KEY)
DOCUMENT_SCHEMA = ", ".join(f"{field} string" for field in DOCUMENT_FIELDS)
LINK_SCHEMA = ", ".join(f"{field} string" for field in LINK_FIELDS)


def validate_parquet(expected, written, table: str, expected_count: int) -> None:
    if written.schema.simpleString() != expected.schema.simpleString():
        raise ValueError(f"Topic search Parquet schema differs from the pinned population: {table}")

    def fingerprints(frame):
        # Keep shuffle rows small. Both sides use the same Spark encoding and schema.
        return frame.select(F.sha2(F.to_json(F.struct(*frame.columns), {"ignoreNullFields": "false"}), 256)
                            .alias("row_sha256"))

    original, persisted = fingerprints(expected), fingerprints(written)
    if (written.count() != expected_count
            or original.exceptAll(persisted).union(persisted.exceptAll(original)).limit(1).count()):
        raise ValueError(f"Topic search Parquet content differs from the pinned population: {table}")


def export(spark: SparkSession, scope: Scope, capture_path: Path, output: Path, *, explain: bool = False) -> dict:
    parent = scope.parent()
    require_separate(output, scope.inputs.silver, scope.inputs.source.root, scope.inputs.catalog.root, scope.parent_dir,
                     *collection_paths(scope.inputs.collections, parent["dataset"]),
                     *scope.inputs.source.legacy_policy_paths, capture_path)
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    gold = parent["input_capture"]
    captured = instant(parent["input_as_of"])
    capture = verify_profile_capture(capture_path, pit_at=captured if scope.mode == "pit" else None)
    bindings = scope.bindings(parent, capture)
    batches, members, catalog = scope.pinned(parent)
    with scope.guard(parent, require_head=scope.active) as rights:
        selected, topics, links = eligible_projection(
            members, catalog, captured_eligibility(gold), rights, captured, datetime.now(UTC))

    dataset = bindings["dataset"]
    latest = (read_current_documents(spark, scope.inputs.silver, batches=batches,
                                     observed_through=instant(gold["silver_as_of"]))
              .where((F.col("is_mock") == (dataset == "mock")) & (F.col("source") == topic_source(dataset)))
              .withColumn("dataset", F.lit(dataset)).select(*REVISION_KEY))
    pinned = spark.createDataFrame([{key: row[key] for key in REVISION_KEY} for row in members],
                                   REVISION_SCHEMA)
    if duplicate_keys(latest, REVISION_KEY).limit(1).count() or pinned.join(
            latest, REVISION_KEY, "left_anti").limit(1).count():
        raise ValueError("Topic search input differs from latest pinned Silver revisions")

    vectors_path = scope.inputs.source.root / "generations" / gold["topic_input_generation"] / "vectors.jsonl"
    vectors = spark.read.schema("embedding_key string, vector array<double>").option("mode", "FAILFAST").json(str(vectors_path))
    if duplicate_keys(vectors, ["embedding_key"]).limit(1).count():
        raise ValueError("Ambiguous pinned Topic Input embedding key")
    selected_frame = spark.createDataFrame([{key: row[key] for key in DOCUMENT_FIELDS} for row in selected], DOCUMENT_SCHEMA)
    documents = (selected_frame.join(latest, REVISION_KEY, "inner").join(vectors, "embedding_key", "inner")
                 .select(*DOCUMENT_FIELDS, "vector"))
    tables = {
        "documents": documents,
        "topics": spark.createDataFrame([(row["topic_id"], row["centroid"]) for row in topics],
                                        "topic_id string, vector array<double>"),
        "topic_documents": spark.createDataFrame(links, LINK_SCHEMA),
    }
    logical = projected_rows(selected, topics, links)
    expected = population_signatures(logical)
    rows = {table: len(items) for table, items in logical.items()}
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    stage_root = output.parent / ".topic-search-snapshots"
    private_directory(stage_root)
    with (stage_root / ".writer.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        if output.exists() or output.is_symlink():
            raise FileExistsError("Choose a new immutable search snapshot output")
        stage = private_publication_stage(stage_root)
        readback_seconds = {}
        verified_parquet = {}
        for table, frame in tables.items():
            if explain:
                frame.explain()
            parquet = stage / "parquet" / table
            frame.write.parquet(str(parquet))
            verified_parquet.update({f"parquet/{table}/{name}": sha
                                     for name, sha in table_artifacts(parquet).items()})
            written = spark.read.parquet(str(parquet))
            started = perf_counter()
            validate_parquet(frame, written, table, rows[table])
            readback_seconds[table] = round(perf_counter() - started, 6)
            written.write.json(str(stage / "exchange" / table))
        files = snapshot_artifacts(stage, sync=True)
        if verified_parquet != {name: sha for name, sha in files.items() if name.startswith("parquet/")}:
            raise ValueError("Topic search Parquet bytes changed during read-back or exchange export")
        manifest = {"bindings": bindings, "capture": capture, "rows": rows, "files": files}
        atomic_json(stage / "snapshot.json", manifest)
        fsync_directory(stage)
        with scope.guard(parent, require_head=scope.active) as current:
            latest = projected_rows(*eligible_projection(
                members, catalog, captured_eligibility(gold), current, captured, datetime.now(UTC)))
            if population_signatures(latest) != expected:
                raise PermissionError("Topic search eligibility changed during snapshot export")
            proof, verification = parquet_verification(output, manifest, expected)
            private_directory(proof.parent)
            atomic_json(proof, verification)
            fsync_directory(proof.parent)
            fsync_directory(stage_root)
            os.rename(stage, output)
            fsync_directory(output.parent)
        print(json.dumps({"event": "topic_search_parquet_verified", "snapshot": output.name,
                          "readback_seconds": readback_seconds}), flush=True)
        return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("capture")
    capture.add_argument("--capture-root", required=True, type=Path)
    run = commands.add_parser("export")
    add_scope_arguments(run)
    run.add_argument("--capture", required=True, type=Path)
    run.add_argument("--snapshot", required=True, type=Path)
    run.add_argument("--explain", action="store_true")
    args = parser.parse_args()
    if args.command == "capture":
        print(profile_capture(args.capture_root))
        return
    spark = SparkSession.builder.appName("nabi-topic-search-snapshot").getOrCreate()
    try:
        result = export(spark, scope_from_arguments(args), args.capture, args.snapshot, explain=args.explain)
        print(json.dumps({"event": "topic_search_snapshot", "rows": result["rows"]}, sort_keys=True))
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
