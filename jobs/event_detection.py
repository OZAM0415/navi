"""Incremental event assignment and Batch catalog generation for synthetic inputs."""
import argparse
import json
import time
from collections.abc import Iterator
from pathlib import Path

from analysis.event_catalog import CatalogStore, document_from_json
from analysis.events import Document, EmbeddingSpace, Policy


def fixture_records(path: Path) -> Iterator[Document]:
    fixture = json.loads(path.read_bytes())
    if fixture.get("schema_version") != 1:
        raise ValueError("Expected event observations v1")
    for row in fixture["documents"]:
        yield document_from_json(row)


def spark_records(state_root: Path, silver_root: Path, space: EmbeddingSpace) -> Iterator[Document]:
    from pyspark.sql import SparkSession, functions as F

    from jobs.streaming.bronze_to_silver import batch_directories

    completed: dict[tuple[str, str], list[float]] = {}
    records = state_root / "v1" / "mock" / space.inference_mode
    for path in sorted(records.glob("*/*.json")):
        row = json.loads(path.read_bytes())
        if row.get("status") != "embedded" or row.get("dataset") != "mock":
            continue
        declared = EmbeddingSpace(**{key: row[key] for key in vars(space)})
        if declared == space:
            completed[(row["doc_id"], row["revision_id"])] = row["vector"]
    batches = batch_directories(silver_root / "v1" / "mock")
    if not completed or not batches:
        return

    spark = SparkSession.builder.appName("nabi-event-evidence").getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        documents = spark.read.parquet(*(str(batch / "documents") for batch in batches))
        selected = documents.where(F.col("is_mock")).select(
            "doc_id", "revision_id", F.col("collected_at").cast("string").alias("observed_at"),
            "title", F.col("event_time").cast("string").alias("event_time"), "event_time_basis", "bronze_file",
        )
        keys = spark.createDataFrame(list(completed), ["doc_id", "revision_id"])
        for row in selected.join(keys, ["doc_id", "revision_id"]).toLocalIterator():
            key = (row.doc_id, row.revision_id)
            # Silver v1 has no validated place and actor IDs.
            yield Document(
                space, *key, row.observed_at + "+00:00", tuple(completed[key]), title=row.title,
                event_time=row.event_time + "+00:00" if row.event_time else None,
                event_time_basis=row.event_time_basis,
                event_evidence_ref=row.bronze_file if row.event_time else None,
            )
    finally:
        spark.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("stream", "batch"))
    parser.add_argument("--catalog-root", type=Path, required=True)
    parser.add_argument("--space", type=Path, required=True, help="JSON embedding identity")
    parser.add_argument("--assignment-min", type=float, required=True)
    parser.add_argument("--discovery-min", type=float, required=True)
    parser.add_argument("--context-hours", type=float, required=True)
    parser.add_argument("--fixture", type=Path)
    parser.add_argument("--embedding-state", type=Path)
    parser.add_argument("--silver-root", type=Path)
    parser.add_argument("--poll-seconds", type=int, default=0, help="Streaming interval; zero runs one pass")
    args = parser.parse_args()
    space = EmbeddingSpace(**json.loads(args.space.read_bytes()))
    if space.dataset != "mock":
        parser.error("Only synthetic input is enabled for event detection")
    if args.command == "stream":
        if (bool(args.fixture) == bool(args.embedding_state and args.silver_root)
                or bool(args.embedding_state) != bool(args.silver_root) or args.poll_seconds < 0):
            parser.error("Supply a fixture or both embedding-state and silver-root")
        for source in (args.embedding_state, args.silver_root):
            if source is not None and args.catalog_root.resolve().is_relative_to(source.resolve()):
                parser.error("Catalog must be outside input storage")
    elif any((args.fixture, args.embedding_state, args.silver_root, args.poll_seconds)):
        parser.error("Batch consumes the published Streaming inbox")
    policy = Policy(args.assignment_min, args.discovery_min, args.context_hours)
    store = CatalogStore(args.catalog_root, space, policy)

    if args.command == "batch":
        print(json.dumps({**store.publish(), "catalog_path": str(store.root)}, sort_keys=True), flush=True)
        return
    try:
        while True:
            records = fixture_records(args.fixture) if args.fixture else spark_records(args.embedding_state, args.silver_root, space)
            print(json.dumps({**store.ingest(records), "catalog_path": str(store.root)}, sort_keys=True), flush=True)
            if not args.poll_seconds:
                break
            time.sleep(args.poll_seconds)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
