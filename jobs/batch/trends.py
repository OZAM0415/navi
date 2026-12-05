"""Build Gold event trends from a frozen Silver snapshot and event catalog."""
import argparse
import hashlib
import json
import math
import os
import tempfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from pyspark.sql import Column, DataFrame, SparkSession, functions as F

from analysis.event_catalog import CatalogStore
from analysis.events import ALGORITHM, EmbeddingSpace, Policy, digest, utc
from jobs.batch.gold import TABLES, publish
from jobs.batch.scoring import SCORING_VERSION, Settings, score_windows
from jobs.streaming.bronze_to_silver import batch_directories, read_current_documents

CATALOG_SCHEMA = """
    events ARRAY<STRUCT<event_id:STRING,status:STRING,document_count:LONG,first_observed_at:STRING,
        last_observed_at:STRING,representative:STRUCT<doc_id:STRING,revision_id:STRING>,
        members:ARRAY<STRUCT<document:STRUCT<doc_id:STRING,revision_id:STRING>>>>>
"""
COVERAGE_SCHEMA = "source STRING, window_start STRING, time_basis STRING, coverage_kind STRING, complete BOOLEAN, evidence_ref STRING"
KEYS = ["doc_id", "revision_id"]
SOURCE_KEYS = ["window_epoch", "source"]


def window_epoch(timestamp: Column, window_seconds: int) -> Column:
    return (F.floor(F.unix_seconds(timestamp) / window_seconds) * window_seconds).cast("long")


def select_silver(target: Path, as_of: str) -> tuple[list[Path], str]:
    batches, fingerprints = [], []
    for batch in batch_directories(target):
        metrics = json.loads((batch / "metrics.json").read_bytes())
        if utc(metrics["processed_at"]) <= as_of:
            batches.append(batch)
            fingerprints.append((batch.name, digest(metrics)))
    if not batches:
        raise ValueError("No Silver batches eligible at analysis as_of")
    binding = json.loads((target / "_stream.json").read_bytes())
    return batches, digest({"root": str(target), "binding": binding, "batches": fingerprints})


def snapshot_coverage(source: Path, directory: Path) -> tuple[str, Path]:
    """Pin the bytes Spark reads, even when an operator replaces the input file."""
    directory.mkdir(parents=True, exist_ok=True)
    state = hashlib.sha256()
    with source.open("rb") as feed, tempfile.NamedTemporaryFile(dir=directory, prefix=".tmp-", delete=False) as staged:
        for chunk in iter(lambda: feed.read(1024 * 1024), b""):
            state.update(chunk)
            staged.write(chunk)
        staged.flush()
        os.fsync(staged.fileno())
    checksum = state.hexdigest()
    snapshot = directory / f"{checksum}.jsonl"
    os.replace(staged.name, snapshot)
    return checksum, snapshot


def catalog_path(store: CatalogStore) -> tuple[str, Path]:
    pointer = json.loads((store.root / "current.json").read_bytes())
    for generation in (pointer["current"], pointer.get("previous")):
        if not isinstance(generation, str) or len(generation) != 64 or set(generation) - set("0123456789abcdef"):
            continue
        path = store.root / "generations" / f"{generation}.json"
        if not path.is_file():
            continue
        # The catalog publisher writes canonical JSON followed by one newline.
        state = hashlib.sha256()
        with path.open("rb") as file:
            remaining = file.seek(0, os.SEEK_END)
            if remaining:
                file.seek(-1, os.SEEK_END)
                if file.read(1) == b"\n":
                    remaining -= 1
            file.seek(0)
            while remaining:
                chunk = file.read(min(remaining, 1024 * 1024))
                if not chunk:
                    break
                state.update(chunk)
                remaining -= len(chunk)
        if state.hexdigest() == generation:
            return generation, path
    raise RuntimeError("No readable committed event catalog")


def read_catalog(session: SparkSession, path: Path) -> tuple[DataFrame, DataFrame]:
    records = session.read.schema(CATALOG_SCHEMA).option("multiLine", "true").json(str(path))
    events = records.select(F.explode("events").alias("event")).select("event.*")
    members = events.select("event_id", F.explode("members").alias("member")).select(
        "event_id", "member.document.doc_id", "member.document.revision_id",
    )
    # Competitive membership is resolved by the existing catalog writer.
    return events.drop("members").withColumnRenamed("document_count", "catalog_document_count"), members


def source_coverage(frame: DataFrame, settings: Settings) -> DataFrame:
    selected = frame.where(
        (F.col("time_basis") == settings.time_basis) & F.col("source").isin(*settings.sources)
    ).withColumn(
        "timestamp", F.when(F.col("window_start").rlike(r"(Z|[+-]\d\d:\d\d)$"), F.try_to_timestamp("window_start"))
    ).withColumn("window_epoch", F.unix_seconds("timestamp"))
    valid = ((F.col("coverage_kind") == "synthetic_complete") & F.col("complete")
             & (F.length(F.trim("evidence_ref")) > 0))
    return selected.where(F.col("window_epoch") % settings.window_seconds == 0).groupBy(*SOURCE_KEYS).agg(
        F.min(F.when(valid, 1).otherwise(0)).cast("boolean").alias("source_covered"),
        F.array_sort(F.collect_set(F.when(valid, F.col("evidence_ref")))).alias("coverage_evidence_refs"),
    )


def build_gold(
    documents: DataFrame, events: DataFrame, membership: DataFrame, coverage: DataFrame,
    settings: Settings, cutoff: int,
) -> tuple[DataFrame, DataFrame, DataFrame]:
    session = documents.sparkSession
    seconds = settings.window_seconds
    warmup_windows = max(settings.baseline_windows, settings.persistence_windows - 1)
    report_start = cutoff - settings.report_windows * seconds
    floor = report_start - warmup_windows * seconds
    windows = session.range(floor, cutoff, seconds).select(F.col("id").alias("window_epoch"))
    sources = session.createDataFrame([(source,) for source in settings.sources], "source STRING")

    allowed_time = F.col(settings.time_basis).isNotNull()
    if settings.time_basis == "event_time":
        allowed_time = allowed_time & (F.col("event_time_basis") == "source_event_time")
    selected = documents.where(F.col("is_mock") & allowed_time & F.col("source").isin(*settings.sources)).select(
        *KEYS, "source", F.unix_seconds(settings.time_basis).alias("mention_epoch"),
        window_epoch(F.col(settings.time_basis), seconds).alias("window_epoch"),
    ).where(F.col("window_epoch") < cutoff)
    assigned = selected.join(membership, KEYS, "inner")
    first_dated = assigned.groupBy("event_id").agg(F.min("window_epoch").alias("first_dated_window"))
    mentions = assigned.where(F.col("window_epoch") >= floor).groupBy("event_id", *SOURCE_KEYS).agg(
        F.count("*").alias("source_observed_mentions"), F.max("mention_epoch").alias("source_last_mention"),
    )
    feed = selected.where(F.col("window_epoch") >= floor).groupBy(*SOURCE_KEYS).agg(
        F.count("*").alias("source_feed_documents")
    )
    calendar = windows.crossJoin(sources).join(source_coverage(coverage, settings), SOURCE_KEYS, "left").join(
        feed, SOURCE_KEYS, "left"
    ).fillna({"source_covered": False, "source_feed_documents": 0})

    breakdown = events.select("event_id").crossJoin(calendar).join(
        mentions, ["event_id", *SOURCE_KEYS], "left"
    ).fillna({"source_observed_mentions": 0})
    breakdown = breakdown.withColumns({
        "source_document_count": F.when(F.col("source_covered"), F.col("source_observed_mentions")),
        # Balance source contribution by its observed article throughput in this same window.
        "source_relative_rate": F.when(
            F.col("source_covered") & (F.col("source_feed_documents") > 0),
            F.try_divide("source_observed_mentions", "source_feed_documents"),
        ),
    })
    rate = F.col("source_relative_rate")
    totals = breakdown.groupBy("event_id", "window_epoch").agg(
        F.sum("source_observed_mentions").alias("document_count"),
        F.sum(F.col("source_covered").cast("int")).alias("covered_sources"),
        F.sum(F.when(F.col("source_observed_mentions") > 0, 1).otherwise(0)).alias("source_count"),
        F.max("source_last_mention").alias("last_mention_epoch"),
        F.sum(rate).alias("rate_total"), F.sum(F.when(rate > 0, rate * F.log(rate))).alias("rate_log_total"),
    ).join(first_dated, "event_id", "left")
    cohort = len(settings.sources)
    entropy = F.log("rate_total") - F.try_divide("rate_log_total", "rate_total")
    totals = totals.withColumns({
        "source_cohort_size": F.lit(cohort), "coverage_complete": F.col("covered_sources") == cohort,
        "source_entropy": F.when(
            (F.col("rate_total") > 0) & F.lit(cohort > 1),
            F.greatest(F.lit(0.0), F.least(F.lit(1.0), entropy / math.log(max(cohort, 2)))),
        ),
    }).drop("rate_total", "rate_log_total")

    def reported(frame: DataFrame) -> DataFrame:
        identity = F.struct("event_id", F.lit(settings.time_basis).alias("time_basis"), "window_epoch",
                            F.lit(seconds).alias("window_seconds"))
        return frame.where(F.col("window_epoch") >= report_start).withColumns({
            "event_window_id": F.sha2(F.to_json(identity), 256),
            "window_start": F.timestamp_seconds("window_epoch"),
            "window_end": F.timestamp_seconds(F.col("window_epoch") + seconds),
        }).drop("window_epoch")

    return events, reported(score_windows(totals, settings)), reported(breakdown.drop("source_last_mention"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("silver-root", "catalog-root", "gold-root", "settings", "coverage", "space", "event-policy"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--as-of", required=True, help="ISO timestamp with UTC offset")
    parser.add_argument("--discover-events", action="store_true", help="Publish pending observations with the existing event Batch")
    parser.add_argument("--explain", action="store_true")
    args = parser.parse_args()
    settings = Settings(**json.loads(args.settings.read_bytes()))
    space = EmbeddingSpace(**json.loads(args.space.read_bytes()))
    if space.dataset != "mock":
        parser.error("Scoring is currently enabled for synthetic datasets only")
    policy = Policy(**json.loads(args.event_policy.read_bytes()))
    roots = tuple(path.resolve() for path in (args.gold_root, args.catalog_root, args.silver_root))
    if any(first.is_relative_to(second) or second.is_relative_to(first)
           for index, first in enumerate(roots) for second in roots[index + 1:]):
        parser.error("Gold, event catalog and Silver roots must be separate")
    as_of = utc(args.as_of)
    analysis_time = datetime.fromisoformat(as_of)
    epoch = int(analysis_time.timestamp()) - settings.allowed_lateness_seconds
    cutoff = epoch // settings.window_seconds * settings.window_seconds

    target = args.silver_root.resolve() / "v1" / space.dataset
    batches, snapshot = select_silver(target, as_of)
    store = CatalogStore(args.catalog_root, space, policy)
    if args.discover_events:
        store.publish()
    catalog_generation, catalog = catalog_path(store)
    settings_id = digest({"dataset": space.dataset, "space": asdict(space), "settings": asdict(settings)})
    coverage_digest, coverage_path = snapshot_coverage(args.coverage, roots[0] / ".coverage")
    identity = {
        "dataset": space.dataset, "analysis_as_of": as_of, "cutoff_epoch": cutoff,
        "settings_id": settings_id, "settings": asdict(settings), "catalog_generation": catalog_generation,
        "algorithm_version": ALGORITHM, "scoring_version": SCORING_VERSION, "silver_snapshot": snapshot,
        "coverage_sha256": coverage_digest,
    }
    session = SparkSession.builder.appName("nabi-gold-trend-batch").getOrCreate()
    session.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        docs = read_current_documents(session, target, batches=batches, observed_through=analysis_time)
        catalog_events, membership = read_catalog(session, catalog)
        coverage = session.read.schema(COVERAGE_SCHEMA).json(str(coverage_path))
        tables = build_gold(docs, catalog_events, membership, coverage, settings, cutoff)
        if args.explain:
            tables[1].explain(mode="formatted")

        def write(path: Path, generation: str) -> None:
            for name, table in zip(TABLES, tables, strict=True):
                table.withColumns({
                    "schema_version": F.lit(1), "dataset": F.lit(space.dataset),
                    "catalog_generation": F.lit(catalog_generation), "generation_id": F.lit(generation),
                    "time_basis": F.lit(settings.time_basis), "settings_id": F.lit(settings_id),
                    "algorithm_version": F.lit(ALGORITHM), "scoring_version": F.lit(SCORING_VERSION),
                    "analysis_as_of": F.lit(analysis_time),
                }).write.parquet(str(path / name))

        result = publish(args.gold_root / "v1" / settings_id, identity, write)
        print(json.dumps({"event": "gold_batch_complete", **result}, sort_keys=True), flush=True)
    finally:
        session.stop()


if __name__ == "__main__":
    main()
