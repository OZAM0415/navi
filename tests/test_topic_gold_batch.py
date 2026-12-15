"""Small independent examples of the Topic Gold facts and score inputs."""
import json
from pathlib import Path

import pytest

from jobs.batch.scoring import Settings

START = 3600 * 100
DOCS = "dataset string, source string, doc_id string, revision_id string, publisher_id string, published_at timestamp"
MEMBERS = "topic_id string, dataset string, source string, doc_id string, revision_id string"
COVERAGE = (
    "source string, window_epoch long, coverage_status string, coverage_generation string, "
    "collection_observed_count long, collected_rows long, silver_rows long, quarantined_rows long, "
    "rights_excluded_documents long, embedding_pending_documents long, processing_status string"
)


@pytest.fixture(scope="module")
def spark():
    from pyspark.sql import SparkSession

    session = (SparkSession.builder.master("local[2]").appName("topic-gold-tests")
               .config("spark.ui.enabled", "false").config("spark.sql.shuffle.partitions", "2")
               .config("spark.sql.session.timeZone", "UTC").getOrCreate())
    try:
        yield session
    finally:
        session.stop()


def example(spark, *, complete=True):
    from datetime import UTC, datetime

    case = json.loads((Path(__file__).parent / "fixtures/topic_gold/overlap.json").read_bytes())
    documents = [("mock", doc["source"], doc["doc_id"], "r1", doc["publisher_id"],
                  datetime.fromtimestamp(START + 60, UTC)) for doc in case["documents"]]
    keyed = {row[2]: row[:4] for row in documents}
    members = [(topic_id, *keyed[doc_id]) for topic_id, doc_id in case["memberships"]]
    coverage = [(source, START, "complete", "fixture", 2, 2, 2, 0, 0, 0, "complete" if complete else "pending")
                for source in ("mock-a", "mock-b")]
    settings = Settings("published_at", ("mock-a", "mock-b"), 3600, 1, 1, 1, 1, 1, 0, 100, 4)
    return (
        spark.createDataFrame(documents, DOCS),
        spark.createDataFrame([("T1", "active"), ("T2", "active")], "topic_id string, status string"),
        spark.createDataFrame(members, MEMBERS), spark.createDataFrame(coverage, COVERAGE),
        settings, START + 3600, {"mock-a":"range", "mock-b":"range"},
        {"p1": ("mock-a",), "p2": ("mock-b",)},
    )


def test_overlap_facts_and_unknown_publisher(spark):
    from jobs.batch.topic_trends import build_topic_gold

    result = build_topic_gold(*example(spark))
    corpus = result["corpus_windows"].first()
    assert (corpus.eligible_document_count, corpus.assigned_document_count, corpus.unassigned_document_count) == (4, 3, 1)
    topics = {row.topic_id: row for row in result["topic_windows"].collect()}
    assert {key: row.document_count for key, row in topics.items()} == {"T1": 2, "T2": 2}
    assert topics["T1"].verified_publisher_count == 1 and topics["T2"].verified_publisher_count == 2
    assert topics["T2"].publisher_participation_rate is None
    assert topics["T2"].baseline_status == "insufficient_baseline"
    publishers = {row.publisher_id: row for row in result["corpus_window_publishers"].collect()}
    assert {key: row.publisher_observed_eligible_documents for key, row in publishers.items()} == {"p1": 2, "p2": 1, None: 1}
    assert publishers["p1"].publisher_eligible_documents == 2
    assert publishers["p2"].publisher_eligible_documents is None


def test_complete_publisher_scope_and_pending_collection(spark):
    from pyspark.sql import functions as F

    from jobs.batch.topic_trends import build_topic_gold

    docs, topics, members, coverage, settings, cutoff, scopes, publishers = example(spark)
    docs = docs.withColumn("publisher_id", F.coalesce("publisher_id", F.lit("p2")))
    outputs = build_topic_gold(docs, topics, members, coverage, settings, cutoff, scopes, publishers)
    window = {row.topic_id: row for row in outputs["topic_windows"].collect()}
    assert window["T1"].publisher_participation_rate == 0.5
    assert window["T2"].publisher_participation_rate == 1.0
    stats = {(row.topic_window_id, row.publisher_id): row for row in outputs["topic_window_publishers"].collect()}
    assert stats[(window["T2"].topic_window_id, "p2")].publisher_relative_rate == 0.5

    pending = build_topic_gold(*example(spark, complete=False))["corpus_windows"].first()
    assert pending.observed_eligible_documents == 4 and pending.eligible_document_count is None


def test_rejects_membership_to_wrong_revision(spark):
    from pyspark.sql import functions as F

    from jobs.batch.topic_trends import build_topic_gold

    docs, topics, members, *rest = example(spark)
    with pytest.raises(ValueError, match="membership"):
        build_topic_gold(docs, topics, members.withColumn("revision_id", F.lit("r0")), *rest)


def test_undated_quality_count_does_not_invalidate_an_unrelated_empty_window(spark):
    from pyspark.sql import functions as F

    from jobs.batch.topic_trends import build_topic_gold

    docs, topics, members, coverage, settings, cutoff, scopes, publishers = example(spark)
    docs = docs.withColumn("published_at", F.when(F.col("doc_id") != "D", F.col("published_at")))
    docs = docs.withColumn("published_at", F.when(F.col("doc_id") != "C", F.col("published_at")))
    coverage = coverage.withColumn("coverage_status", F.when(F.col("source") == "mock-b", "source_empty")
                                   .otherwise(F.col("coverage_status")))
    result = build_topic_gold(docs, topics, members, coverage, settings, cutoff, scopes, publishers)
    other = result["corpus_window_sources"].where("source = 'mock-b'").first()
    assert other.undated_eligible_documents == 2 and other.source_eligible_documents == 0


def test_verified_publisher_id_across_sources_keeps_both_document_keys(spark):
    from pyspark.sql import functions as F

    from jobs.batch.topic_trends import build_topic_gold

    docs, topics, members, coverage, settings, cutoff, scopes, _ = example(spark)
    docs = docs.withColumn("publisher_id", F.when(F.col("doc_id") == "D", "p2").otherwise("p1"))
    tables = build_topic_gold(docs, topics, members, coverage, settings, cutoff, scopes,
                              {"p1": ("mock-a", "mock-b"), "p2": ("mock-b",)})
    topic = tables["topic_windows"].where("topic_id = 'T2'").first()
    assert topic.document_count == 2 and topic.verified_publisher_count == 1
    assert topic.publisher_participation_rate == 0.5
    publisher = tables["topic_window_publishers"].where(
        (F.col("topic_window_id") == topic.topic_window_id) & (F.col("publisher_id") == "p1")).first()
    assert publisher.publisher_document_count == 2
    assert publisher.publisher_relative_rate == pytest.approx(2 / 3)
