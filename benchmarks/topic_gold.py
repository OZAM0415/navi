"""Time Topic Gold DataFrame aggregation on two deterministic synthetic sizes."""
import argparse
import json
import time

from pyspark.sql import SparkSession, functions as F

from jobs.batch.scoring import Settings
from jobs.batch.topic_trends import COVERAGE_SCHEMA, REVISION_KEY, build_topic_gold

WINDOW = 3600
START = 3600 * 100


def compare(spark, size: int) -> dict:
    docs = spark.range(size).select(
        F.lit("mock").alias("dataset"),
        F.when(F.col("id") % 2 == 0, "mock-a").otherwise("mock-b").alias("source"),
        F.col("id").cast("string").alias("doc_id"), F.lit("r1").alias("revision_id"),
        F.when(F.col("id") % 4 == 0, "p1").otherwise("p2").alias("publisher_id"),
        F.timestamp_seconds(F.lit(START + 60)).alias("published_at"), "id",
    )
    members = (docs.where("id % 2 = 0").select(F.lit("T1").alias("topic_id"), *REVISION_KEY)
               .union(docs.where("id % 3 = 0").select(F.lit("T2").alias("topic_id"), *REVISION_KEY)))
    topics = spark.createDataFrame([("T1", "active"), ("T2", "active")], "topic_id STRING, status STRING")
    sources = ("mock-a", "mock-b")
    coverage = spark.createDataFrame([
        (source, START, "complete", "fixture", None, None, None, 0, 0, 0, "complete")
        for source in sources
    ], COVERAGE_SCHEMA)
    settings = Settings("published_at", sources, WINDOW, 1, 1, 1, 1, 1, 0, 100, 4)
    cached = []

    def cache(frame):
        cached.append(frame.persist())
        return frame

    try:
        began = time.monotonic()
        output = build_topic_gold(docs.drop("id"), topics, members, coverage, settings, START + WINDOW,
                                  dict.fromkeys(sources, "bench"), dict.fromkeys(("p1", "p2"), sources), cache=cache)
        corpus = output["corpus_windows"].first()
        results = {row.topic_id: row.document_count for row in output["topic_windows"].collect()}
        institutions = {row.publisher_id: row.publisher_eligible_documents
                        for row in output["corpus_window_publishers"].collect()}
        assert corpus.eligible_document_count == size
        assert corpus.assigned_document_count == (size + 1) // 2 + (size + 2) // 3 - (size + 5) // 6
        return {"documents": size, "revisions": size, "membership_join_rows": sum(results.values()),
                "topic_documents": results, "assigned_union": corpus.assigned_document_count,
                "unassigned": corpus.unassigned_document_count, "publisher_documents": institutions,
                "aggregation_seconds": round(time.monotonic() - began, 6)}
    finally:
        for frame in reversed(cached):
            frame.unpersist()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sizes", nargs="+", type=int)
    args = parser.parse_args()
    if min(args.sizes) < 4:
        parser.error("Use at least four synthetic documents")
    spark = SparkSession.builder.appName("topic-gold-aggregation-benchmark").getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        for size in args.sizes:
            print(json.dumps(compare(spark, size), sort_keys=True), flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
