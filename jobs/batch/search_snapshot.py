"""Export a rights-aware FAISS build input from pinned Silver, Gold and Pending."""

import argparse
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession, functions as F

from ai.contract import DIMENSION
from analysis.event_catalog import CatalogStore, atomic_json
from analysis.events import EmbeddingSpace, Policy
from analysis.search_contract import References, checksum
from jobs.batch.gold import read_current
from jobs.batch.trends import read_catalog, select_silver
from jobs.streaming.bronze_to_silver import read_current_documents

KEYS = ["doc_id", "revision_id"]
COMPLETED = """
    doc_id STRING, revision_id STRING, dataset STRING, dimension INT, model_id STRING, model_revision STRING,
    preprocessing_version STRING, inference_mode STRING, status STRING, vector ARRAY<DOUBLE>
"""
EVIDENCE = ["source", "source_record_id", "collection_id", "bronze_sha256", "canonical_url"]


def project(
    documents: DataFrame, queue: DataFrame, completed: DataFrame, events: DataFrame, membership: DataFrame,
    gold_events: DataFrame, space: EmbeddingSpace,
) -> tuple[DataFrame, DataFrame]:
    matching_dataset = F.col("is_mock") == F.lit(space.dataset == "mock")
    # Event v1 keeps its synthetic search scope. Real search uses the Topic source-policy join.
    rights = queue.groupBy(*KEYS).agg(
        F.max(F.when(F.lit(space.dataset == "mock") & matching_dataset & (F.col("status") == "pending"), 1)
              .otherwise(0)).alias("allowed"),
        F.max(F.when(F.col("status") == "blocked_source_rights", 1).otherwise(0)).alias("blocked"),
    ).where("allowed = 1 AND blocked = 0").select(*KEYS)
    identity = F.lit(True)
    for name, value in asdict(space).items():
        identity &= F.col(name) == F.lit(value)
    vectors = completed.where(identity & (F.col("status") == "embedded")).select(*KEYS, "vector")
    # Repeated identical results collapse. Conflicting final vectors fail at the FAISS build boundary.
    vectors = vectors.distinct()
    relevant_events = events.where(F.col("catalog_document_count") > 0).join(gold_events.select("event_id"), "event_id")
    eligible = documents.where(matching_dataset).select(*KEYS, *EVIDENCE).join(rights, KEYS).join(vectors, KEYS)
    doc_rows = eligible.join(membership.join(relevant_events.select("event_id"), "event_id"), KEYS, "left").select(
        F.col("doc_id").alias("key"), *KEYS, *EVIDENCE, "event_id", "vector",
    )
    # A searchable event uses the active representative's authorized, current document vector.
    reps = relevant_events.select("event_id", "representative.doc_id", "representative.revision_id")
    event_rows = reps.join(eligible, KEYS).select(F.col("event_id").alias("key"), *KEYS, *EVIDENCE, "event_id", "vector")
    return doc_rows, event_rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("silver-root", "gold-root", "catalog-root", "embedding-state", "space", "event-policy", "output"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if any(output.is_relative_to(path.resolve()) or path.resolve().is_relative_to(output)
           for path in (args.silver_root, args.gold_root, args.catalog_root, args.embedding_state)):
        parser.error("Use a separate search snapshot path")
    space = EmbeddingSpace(**json.loads(args.space.read_bytes()))
    gold = read_current(args.gold_root)
    if space.dimension != DIMENSION or not gold or gold["identity"]["dataset"] != space.dataset:
        parser.error("Expected a committed Gold generation in the matching 1,024-dimensional dataset")
    identity = gold["identity"]
    target = args.silver_root.resolve() / "v1" / space.dataset
    batches, silver = select_silver(target, identity["analysis_as_of"])
    if silver != identity["silver_snapshot"]:
        parser.error("Silver batches no longer match the selected Gold generation")
    refs = References(silver, gold["generation"], identity["catalog_generation"])
    catalog = CatalogStore(args.catalog_root, space, Policy(**json.loads(args.event_policy.read_bytes())))
    catalog.read_generation(refs.catalog_generation)
    state = args.embedding_state / "v1" / space.dataset / space.inference_mode
    output.mkdir(mode=0o700, parents=True)
    spark = SparkSession.builder.appName("nabi-search-snapshot").getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        documents = read_current_documents(spark, target, batches=batches,
                                           observed_through=datetime.fromisoformat(identity["analysis_as_of"]))
        queue = spark.read.parquet(*(str(batch / "embedding_pending") for batch in batches))
        state_paths = sorted(str(path) for path in state.glob("*/*.json"))
        completed = (spark.read.schema(COMPLETED).option("mode", "FAILFAST").json(state_paths)
                     if state_paths else spark.createDataFrame([], COMPLETED))
        events, members = read_catalog(spark, catalog.root / "generations" / f"{refs.catalog_generation}.json")
        gold_events = spark.read.parquet(str(args.gold_root / "generations" / refs.gold_generation / "events"))
        docs, event_rows = project(documents, queue, completed, events, members, gold_events, space)
        parts = {}
        for kind, table in (("documents", docs), ("events", event_rows)):
            parquet = str(output / "parquet" / kind)
            table.write.parquet(parquet)
            # The FAISS process consumes this portable view without Spark/Arrow dependencies.
            exchange = output / "exchange" / kind
            spark.read.parquet(parquet).write.json(str(exchange))
            parts[kind] = {path.name: checksum(path) for path in exchange.glob("part-*.json")}
        manifest = {"schema_version": 1, "space": asdict(space), "references": asdict(refs), "parts": parts}
        atomic_json(output / "snapshot.json", manifest)
        print(json.dumps({"event": "search_snapshot_complete", **manifest}, sort_keys=True), flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
