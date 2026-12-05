"""Reproducible Silver -> existing event catalog -> Gold integration scenario."""
import argparse
import json
import subprocess
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from pyspark.sql import SparkSession, functions as F

from analysis.event_catalog import CatalogStore, atomic_json
from analysis.events import Document, EmbeddingSpace, Policy
from jobs.batch.gold import TABLES, publish, read_current
from jobs.batch.scoring import Settings

SPACE = EmbeddingSpace("mock", "fixture/gold", "test-v1", "fixture-v1", "fixture", 3)
POLICY = Policy(0.8, 0.85, 24)
SETTINGS = Settings("event_time", ("mock-a", "mock-b"), 3600, 2, 1, 1, 1, 2, 300, 100, 20)
SILVER_SCHEMA = """
    doc_id STRING, revision_id STRING, source STRING, is_mock BOOLEAN,
    event_time TIMESTAMP, published_at TIMESTAMP, collected_at TIMESTAMP, processed_at TIMESTAMP,
    event_time_basis STRING
"""
LINEAGE_SCHEMA = "doc_id STRING, revision_id STRING, collected_at TIMESTAMP, batch_id LONG, bronze_file STRING, bronze_sha256 STRING"


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 5, hour, minute, tzinfo=UTC)


def session(name: str) -> SparkSession:
    spark = SparkSession.builder.appName(name).getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    return spark


def prepare(root: Path, space: EmbeddingSpace = SPACE) -> None:
    silver = root / "silver/v1/mock"
    store = CatalogStore(root / "catalog", space, POLICY)
    first = [
        ("a", "v1", "mock-a", at(10, 10), at(10, 15)),
        ("b", "v1", "mock-b", at(10, 40), at(10, 45)),
    ]
    update = [
        ("b", "v2", "mock-b", at(11, 10), at(11, 15)),
        ("c", "v1", "mock-a", at(11, 40), at(11, 45)),
    ]
    late = [("late", "v1", "mock-b", at(10, 30), at(11, 50))]
    spark = session("prepare-gold-fixture")
    try:
        for batch_id, (records, processed) in enumerate(((first, at(10, 55)), (update, at(12)), (late, at(12, 11)))):
            batch = silver / "batches" / f"{batch_id:020d}"
            values = [(doc, rev, source, True, when, None, collected, processed, "source_event_time")
                      for doc, rev, source, when, collected in records]
            spark.createDataFrame(values, SILVER_SCHEMA).withColumns({
                "source_record_id": F.concat(F.lit("fixture-"), F.col("doc_id")),
                "collection_id": F.lit(f"fixture-batch-{batch_id}"),
                "bronze_sha256": F.sha2(F.concat_ws(":", "doc_id", "revision_id"), 256),
                "canonical_url": F.lit(None).cast("string"),
                "title": F.concat(F.lit("합성 정책 문서 "), F.col("doc_id")),
            }).write.parquet(str(batch / "documents"))
            lineage = [(doc, rev, collected, batch_id, f"file-{batch_id}", f"hash-{doc}-{rev}")
                       for doc, rev, _, _, collected in records]
            if batch_id == 1:
                lineage.append(("a", "v1", at(11, 55), batch_id, "repeat-file", "same-revision"))
            spark.createDataFrame(lineage, LINEAGE_SCHEMA).write.parquet(str(batch / "lineage"))
            atomic_json(batch / "metrics.json", {"batch_id": batch_id, "processed_at": processed.isoformat()})
    finally:
        spark.stop()
    atomic_json(silver / "_stream.json", {"spark_query_id": "fixture-gold", "dataset": "mock"})
    store.ingest(Document(
        space, doc, revision, collected.isoformat(), (1.0,) + (0.0,) * (space.dimension - 1), title="합성 표제",
        actor_id="fixture-actor", place_id="fixture-place", event_time=when.isoformat(),
        event_time_basis="source_event_time", event_evidence_ref=f"fixture:{doc}/{revision}",
    ) for doc, revision, _, when, collected in (*first, *update, *late))
    atomic_json(root / "space.json", asdict(space))
    atomic_json(root / "policy.json", asdict(POLICY))
    atomic_json(root / "settings.json", asdict(SETTINGS))
    with (root / "coverage.jsonl").open("w", encoding="utf-8") as file:
        for source in SETTINGS.sources:
            for hour in range(8, 12):
                row = {"source": source, "window_start": at(hour).isoformat(), "time_basis": "event_time",
                       "coverage_kind": "synthetic_complete", "complete": True, "evidence_ref": f"fixture-{hour}"}
                file.write(json.dumps(row) + "\n")


def run_job(root: Path, *, explain: bool = False) -> dict:
    command = [
        sys.executable, "-B", "-m", "jobs.batch.trends",
        "--silver-root", str(root / "silver"), "--catalog-root", str(root / "catalog"),
        "--gold-root", str(root / "gold"), "--space", str(root / "space.json"),
        "--settings", str(root / "settings.json"), "--coverage", str(root / "coverage.jsonl"),
        "--event-policy", str(root / "policy.json"), "--as-of", at(12, 5).isoformat(), "--discover-events",
    ]
    if explain:
        command.append("--explain")
    process = subprocess.run(command, capture_output=True, text=True)
    if process.returncode:
        print(process.stderr, file=sys.stderr)
        process.check_returncode()
    result = next(json.loads(line) for line in process.stdout.splitlines() if line.startswith("{"))
    if explain:
        (root / "spark-plan.log").write_text(process.stdout)
    print(json.dumps(result, sort_keys=True))
    return result


def verify(root: Path, result: dict) -> None:
    gold_root = Path(result["gold_path"])
    manifest = read_current(gold_root)
    assert manifest["generation"] == result["generation"]
    generation = gold_root / "generations" / result["generation"]
    spark = session("verify-gold-fixture")
    try:
        event, = spark.read.parquet(str(generation / "events")).collect()
        windows = spark.read.parquet(str(generation / "event_windows")).orderBy("window_start").collect()
        feeds = spark.read.parquet(str(generation / "event_window_sources"))
        assert [row.document_count for row in windows] == [1, 2], windows
        assert windows[1].baseline_mean == 1 and windows[1].analysis_status == "scored"
        assert {row.event_id for row in windows} == {event.event_id}
        assert len({row.event_window_id for row in windows}) == 2
        assert {row.generation_id for row in windows} == {result["generation"]}
        assert feeds.where("hour(window_start) = 11").count() == 2

        def fail_after_parquet(stage: Path, _: str) -> None:
            spark.read.parquet(str(generation / TABLES[0])).write.parquet(str(stage / TABLES[0]))
            raise OSError("controlled partial Gold write")

        identity = {**manifest["identity"], "analysis_as_of": at(13).isoformat(timespec="microseconds")}
        try:
            publish(gold_root, identity, fail_after_parquet)
        except OSError as error:
            assert str(error) == "controlled partial Gold write"
        else:
            raise AssertionError("Expected a failed Gold write")
        assert read_current(gold_root)["generation"] == result["generation"]
        print(json.dumps({"events": 1, "window_documents": [1, 2], "baseline": 1, "replay": "reused",
                          "failed_parquet_write": "prior_generation_retained", "trend_score": windows[1].trend_score}))
    finally:
        spark.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    args.root.mkdir(parents=True, exist_ok=True)
    prepare(args.root)
    first = run_job(args.root, explain=True)
    rerun = run_job(args.root)
    assert first["promoted"] and rerun["reused"] and not rerun["promoted"]
    verify(args.root, first)


if __name__ == "__main__":
    main()
