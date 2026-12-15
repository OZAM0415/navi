"""Project verified Spark outputs into a single read-only Serving JSON generation."""

import argparse
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession, functions as F

from analysis.event_catalog import CatalogStore
from analysis.events import EmbeddingSpace, Policy, digest
from analysis.search_contract import References
from api.serving import INDUSTRY, Identity, pin_search, publish
from jobs.batch.gold import read_current
from jobs.batch.trends import read_catalog, select_silver
from jobs.streaming.bronze_to_silver import read_current_documents

KEY = ["doc_id", "revision_id"]


def checked(frame: DataFrame, **expected: str) -> DataFrame:
    for column, value in expected.items():
        if frame.where(~F.col(column).eqNullSafe(F.lit(value))).limit(1).count():
            raise ValueError(f"Serving input reference does not match {column}")
    return frame


def sorted_records(frame: DataFrame, *keys: str):
    for line in frame.orderBy(*keys).toJSON().toLocalIterator():
        yield json.loads(line)


def project(
    spark: SparkSession, gold_directory: Path, silver: Path, batches: list[Path], catalog_file: Path, identity: Identity,
) -> dict:
    refs = identity.refs
    gold_references = {"generation_id": refs.gold_generation, "catalog_generation": refs.catalog_generation,
                       "dataset": identity.space.dataset}
    events, membership = read_catalog(spark, catalog_file)
    gold_events = checked(spark.read.parquet(str(gold_directory / "events")), **gold_references)
    if (events.select("event_id").subtract(gold_events.select("event_id")).limit(1).count()
            or gold_events.select("event_id").subtract(events.select("event_id")).limit(1).count()):
        raise ValueError("Gold and catalog event identifiers differ")
    pinned = datetime.fromisoformat(identity.analysis_as_of)
    documents = read_current_documents(spark, silver, batches=batches, observed_through=pinned).select(
        *KEY, "source", "source_record_id", "collection_id", "bronze_sha256", "canonical_url", "title",
        "published_at", "event_time", F.col("last_observed_at").alias("collected_at"),
    )
    queue = spark.read.parquet(*(str(batch / "embedding_pending") for batch in batches))
    rights = queue.groupBy(*KEY).agg(
        F.max(F.when(F.col("status") == "blocked_source_rights", 1).otherwise(0)).alias("blocked"),
        F.max(F.when(F.col("status") == "pending", 1).otherwise(0)).alias("pending"),
    ).select(*KEY, F.when(F.col("blocked") == 1, "blocked_source_rights")
             .when(F.lit(space.dataset == "mock") & (F.col("pending") == 1), "eligible")
             .otherwise("unverified").alias("embedding_rights"))
    documents = documents.join(membership, KEY, "left").join(rights, KEY, "left").fillna({"embedding_rights": "unverified"})
    counts = documents.where(F.col("event_id").isNotNull()).groupBy("event_id").agg(
        F.countDistinct("doc_id").alias("document_count"), F.sort_array(F.collect_set("source")).alias("sources"),
    )
    titles = documents.select(F.col("doc_id").alias("representative_doc_id"),
                               F.col("revision_id").alias("representative_revision_id"), "title")
    summaries = events.select(
        "event_id", "status", "first_observed_at", "last_observed_at", "catalog_document_count",
        F.col("representative.doc_id").alias("representative_doc_id"),
        F.col("representative.revision_id").alias("representative_revision_id"),
    ).join(titles, ["representative_doc_id", "representative_revision_id"], "left").join(counts, "event_id", "left")
    summaries = summaries.fillna({"document_count": 0}).withColumn("sources", F.coalesce(F.col("sources"), F.array()))
    windows = checked(spark.read.parquet(str(gold_directory / "event_windows")), **gold_references)
    sources = checked(spark.read.parquet(str(gold_directory / "event_window_sources")), **gold_references)
    return {"events": sorted_records(summaries, "event_id"),
            "event_windows": sorted_records(windows, "event_id", "window_start"),
            "event_window_sources": sorted_records(sources, "event_id", "window_start", "source"),
            "documents": sorted_records(documents, "doc_id", "revision_id")}


def source_rows(path: Path | None, space: EmbeddingSpace, cohort: list[str]) -> list[dict]:
    records = json.loads(path.read_bytes()) if path else []
    present = {(row["dataset"], row["source"]) for row in records}
    records.extend({"source": source, "name": source, "dataset": space.dataset,
                    "collection_state": "synthetic" if space.dataset == "mock" else "reported_in_gold",
                    "analysis_state": "gold_available", "embedding_state": "unverified"}
                   for source in cohort if (space.dataset, source) not in present)
    return sorted(records, key=lambda row: (row["dataset"], row["source"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("gold-root", "silver-root", "catalog-root", "space", "event-policy", "output"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    for optional in ("industry-root", "search-root", "source-status"):
        parser.add_argument(f"--{optional}", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    for source in (args.gold_root, args.silver_root, args.catalog_root, args.industry_root, args.search_root):
        if source and (source.resolve().is_relative_to(output) or output.is_relative_to(source.resolve())):
            parser.error("Use a separate Serving output path")
    space = EmbeddingSpace(**json.loads(args.space.read_bytes()))
    policy = Policy(**json.loads(args.event_policy.read_bytes()))
    gold = read_current(args.gold_root)
    if not gold or gold["identity"]["dataset"] != space.dataset:
        parser.error("A committed Gold generation matching the requested dataset is required")
    head = gold["identity"]
    silver_target = args.silver_root.resolve() / "v1" / space.dataset
    batches, silver = select_silver(silver_target, head["analysis_as_of"])
    if silver != head["silver_snapshot"]:
        parser.error("Silver batches differ from the Gold reference")
    refs = References(silver, gold["generation"], head["catalog_generation"])
    catalog = CatalogStore(args.catalog_root, space, policy)
    catalog.read_generation(refs.catalog_generation)
    industry = read_current(args.industry_root, tables=("event_industries", "industry_paths", "industry_edges", "industry_nodes")) if args.industry_root else None
    if args.industry_root and (not industry or any(industry["identity"][key] != getattr(refs, key)
                                                 for key in ("gold_generation", "catalog_generation"))
                               or industry["identity"]["embedding_space"] != asdict(space)):
        parser.error("Industry publication does not match the pinned Gold, catalog and embedding space")
    source_status = source_rows(args.source_status, space, head["settings"]["sources"])
    identity = Identity(refs, space, head["analysis_as_of"], head["settings"]["time_basis"], head["scoring_version"],
                        head["settings"]["weights"], digest(source_status), industry["generation"] if industry else None,
                        pin_search(args.search_root, refs, space) if args.search_root else None)
    spark = SparkSession.builder.appName("nabi-serving-json").getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        tables = project(spark, args.gold_root / "generations" / refs.gold_generation, silver_target, batches,
                         catalog.root / "generations" / f"{refs.catalog_generation}.json", identity)
        tables["sources"] = source_status
        if industry:
            root = args.industry_root / "generations" / industry["generation"]
            keys = {"event_industries": "industry_code", "industry_nodes": "industry_code",
                    "industry_edges": "cell", "industry_paths": "route_id"}
            for name in INDUSTRY:
                frame = checked(spark.read.parquet(str(root / name)), analysis_generation=industry["generation"],
                                gold_generation=refs.gold_generation, catalog_generation=refs.catalog_generation)
                tables[name] = sorted_records(frame, "event_id", keys[name])
        result = publish(output, identity, tables)
        print(json.dumps({"event": "serving_complete", **result}, sort_keys=True), flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
