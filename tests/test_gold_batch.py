import math
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from jobs.batch.gold import TABLES, publish, read_current

BASE = datetime(2026, 12, 5, tzinfo=UTC)


def timestamp(hour, minute=0):
    return BASE + timedelta(hours=hour, minutes=minute)


def test_gold_publication_failure_replay_and_fallback(tmp_path, monkeypatch):
    def manifest(hour, version):
        return {"analysis_as_of": timestamp(hour).isoformat(), "scoring_version": version}

    def write(stage, generation):
        for name in TABLES:
            (stage / name).mkdir()
            (stage / name / "_SUCCESS").write_text(generation)

    first = publish(tmp_path, manifest(10, "v1"), write)

    def interrupted(stage, generation):
        (stage / TABLES[0]).mkdir()
        raise OSError("injected Gold write failure")

    with pytest.raises(OSError, match="injected"):
        publish(tmp_path, manifest(11, "v1"), interrupted)
    assert read_current(tmp_path)["generation"] == first["generation"]
    from jobs.batch import gold
    atomically_write = gold.atomic_json

    def lost_pointer(path, payload):
        if path.name == "current.json":
            raise OSError("injected before switching pointer")
        atomically_write(path, payload)

    with monkeypatch.context() as patch:
        patch.setattr(gold, "atomic_json", lost_pointer)
        with pytest.raises(OSError, match="before switching"):
            publish(tmp_path, manifest(11, "v1"), write)
    assert read_current(tmp_path)["generation"] == first["generation"]
    second = publish(tmp_path, manifest(11, "v1"), interrupted)
    assert second["reused"]
    assert second["promoted"] and second["generation"] != first["generation"]
    duplicate = publish(tmp_path, manifest(11, "v1"), interrupted)
    assert duplicate["reused"] and not duplicate["promoted"]
    old = publish(tmp_path, manifest(10, "v1"), interrupted)
    assert old["reused"] and not old["promoted"]
    assert read_current(tmp_path)["generation"] == second["generation"]
    (tmp_path / "generations" / second["generation"] / "generation.json").write_text('{"invalid":true}')
    assert read_current(tmp_path)["generation"] == first["generation"]


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    from pyspark.sql import SparkSession

    session = (
        SparkSession.builder.master("local[2]").appName("gold-batch-tests")
        .config("spark.ui.enabled", "false").config("spark.sql.shuffle.partitions", "2")
        .config("spark.sql.session.timeZone", "UTC").getOrCreate()
    )
    try:
        yield session
    finally:
        session.stop()


@pytest.fixture(scope="module")
def experiment(spark):
    from jobs.batch.scoring import Settings

    counts = {
        "small": {10: 1, 11: 10}, "large": {10: 500, 11: 700},
        "decline": {10: 1000, 11: 500}, "new": {11: 12},
        "zero": {8: 1, 11: 30}, "spike": {8: 1, 11: 12},
        "persistent": {9: 12, 10: 12, 11: 12},
        "one_source": {10: 10, 11: 20}, "two_sources": {10: 10, 11: 20},
    }
    records, assignments = [], []
    for event, bins in counts.items():
        for hour, count in bins.items():
            for number in range(count):
                doc_id = f"{event}-{hour}-{number}"
                when = timestamp(hour, 45)
                source = "mock-b" if number % 2 and event != "one_source" else "mock-a"
                records.append((doc_id, "v1", source, True, when, "source_event_time", when, when))
                assignments.append((event, doc_id, "v1"))
    documents = spark.createDataFrame(records, """
        doc_id STRING, revision_id STRING, source STRING, is_mock BOOLEAN, event_time TIMESTAMP,
        event_time_basis STRING, published_at TIMESTAMP, collected_at TIMESTAMP
    """)
    membership = spark.createDataFrame(assignments, "event_id STRING, doc_id STRING, revision_id STRING")
    events = spark.createDataFrame([(name,) for name in counts], "event_id STRING")
    coverage = spark.createDataFrame([
        (source, timestamp(hour).isoformat(), "event_time", "synthetic_complete", True, f"fixture-{hour}")
        for source in ("mock-a", "mock-b") for hour in range(7, 12)
    ], "source STRING, window_start STRING, time_basis STRING, coverage_kind STRING, complete BOOLEAN, evidence_ref STRING")
    config = Settings("event_time", ("mock-a", "mock-b"), 3600, 3, 1, 1, 1, 3, 0, 1000, 20)
    return documents, events, membership, coverage, config


def latest_rows(experiment, *, settings=None, coverage=None):
    from jobs.batch.trends import build_gold

    docs, events, members, defaults, config = experiment
    selected = build_gold(docs, events, members, defaults if coverage is None else coverage,
                          config if settings is None else settings, int(timestamp(12).timestamp()))
    window = selected[1].where("hour(window_start) = 11")
    return {row.event_id: row for row in window.collect()}, selected


def test_score_balances_growth_volume_diversity_persistence_and_samples(experiment):
    rows, outputs = latest_rows(experiment)
    small, large, decline = (rows[name] for name in ("small", "large", "decline"))
    assert (small.baseline_mean, small.document_count) == (1, 10)
    assert (large.baseline_mean, large.document_count) == (500, 700)
    assert (decline.baseline_mean, decline.document_count) == (1000, 500)
    assert small.growth_raw_ratio > large.growth_raw_ratio
    assert small.growth_score == pytest.approx(0.5 + 0.5 * 9 / 21)
    assert large.trend_score > small.trend_score
    assert decline.volume_score > small.volume_score and decline.growth_score < 0.5
    assert small.confidence < large.confidence
    assert rows["new"].baseline_status == "insufficient_baseline" and rows["new"].trend_score is None
    assert rows["zero"].baseline_status == "observed_zero" and rows["zero"].growth_raw_ratio is None
    assert rows["zero"].baseline_mean == 0 and rows["zero"].growth_score > 0.5
    assert rows["one_source"].diversity_status == "one_observed_source"
    assert rows["one_source"].diversity_score == 0 < rows["two_sources"].diversity_score
    assert rows["spike"].persistence_score == pytest.approx(1 / 3)
    assert rows["persistent"].persistence_score == 1
    assert rows["persistent"].recency_score == pytest.approx(0.75)
    assert all(row.trend_score is None or 0 <= row.trend_score <= 100 for row in rows.values())

    breakdown = outputs[2].where("event_id = 'two_sources' AND hour(window_start) = 11").collect()
    assert sum(record.source_document_count for record in breakdown) == rows["two_sources"].document_count
    assert {record.event_window_id for record in breakdown} == {rows["two_sources"].event_window_id}
    assert all(record.source_feed_documents >= record.source_document_count for record in breakdown)
    assert not math.isclose(breakdown[0].source_relative_rate, breakdown[1].source_relative_rate)


def test_missing_current_coverage_single_source_and_observation_only(experiment):
    from pyspark.sql import functions as F

    _, _, _, coverage, config = experiment
    incomplete = coverage.where("NOT (source = 'mock-b' AND hour(try_to_timestamp(window_start)) = 11)")
    rows, _ = latest_rows(experiment, coverage=incomplete)
    assert rows["large"].document_count == 700 and rows["large"].covered_sources == 1
    assert rows["large"].analysis_status == "coverage_incomplete" and rows["large"].trend_score is None
    mono, _ = latest_rows(experiment, settings=replace(config, sources=("mock-a",)))
    assert mono["one_source"].diversity_status == "single_source_cohort"
    assert mono["one_source"].diversity_score is None and mono["one_source"].trend_score is None
    observed, _ = latest_rows(
        experiment, settings=replace(config, time_basis="collected_at"),
        coverage=coverage.withColumn("time_basis", F.lit("collected_at")),
    )
    assert observed["large"].document_count == 700
    assert observed["large"].baseline_status == "observation_only"
    assert observed["large"].baseline_mean is None and observed["large"].trend_score is None


def test_explicit_weights_and_minimum_positive_baseline(experiment):
    config = experiment[-1]
    weights = {"volume": 0.8, "growth": 0.1, "diversity": 0.04, "persistence": 0.03, "recency": 0.03}
    rows, _ = latest_rows(experiment, settings=replace(config, weights=weights, min_baseline_documents=5))
    assert rows["small"].baseline_status == "insufficient_baseline" and rows["small"].trend_score is None
    assert rows["zero"].baseline_status == "observed_zero"
    large = rows["large"]
    assert large.trend_score == pytest.approx(sum(100 * weight * large[f"{name}_score"] for name, weight in weights.items()))
