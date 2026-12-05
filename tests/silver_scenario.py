"""Publish and verify isolated Bronze fixtures for the Standalone Silver test."""

import json
import os
import sys
from pathlib import Path


def record(collection_id: str, source_record_id: str, title: str, minute: int = 0) -> dict:
    return {
        "schema_version": 1, "source": "mock", "source_record_id": source_record_id,
        "collection_id": collection_id, "record_type": "news", "title": title,
        "payload": json.dumps({"title": title}),
        "collected_at": f"2026-12-05T12:{minute:02d}:00+09:00",
        "published_at": "2026-12-04T10:00:00+09:00", "event_time": None,
        "language": "ko", "target_region": "KR", "event_region": None,
    }


def publish(root: Path, collection_id: str, rows: list[dict | str]) -> None:
    staging = root / "staging"
    destination = root / "bronze" / "v1" / "source=mock" / "ingest_date=2026-12-05"
    staging.mkdir(parents=True, exist_ok=True)
    destination.mkdir(parents=True, exist_ok=True)
    temporary = staging / f"{collection_id}.tmp"
    final = destination / f"{collection_id}.jsonl"
    assert not final.exists()
    with temporary.open("x", encoding="utf-8") as output:
        for row in rows:
            output.write((row if isinstance(row, str) else json.dumps(row, ensure_ascii=False)) + "\n")
    os.rename(temporary, final)


def first_fixtures(root: Path) -> None:
    publish(root, "first", [record("first", "a", "first"), record("first", "b", "second")])
    publish(root, "other-file", [record("other-file", "a", "first", minute=1)])
    publish(root, "bad", [
        '{"broken":',
        {**record("bad", "e", "bad version"), "schema_version": "1"},
        {**record("bad", "f", "missing ID"), "source_record_id": None},
        {**record("bad", "g", "foreign source"), "source": "policy-news"},
        {**record("bad", "c", "correctable"), "collected_at": "2026-12-05T12:00:00"},
    ])


def second_fixtures(root: Path) -> None:
    publish(root, "second", [
        record("second", "a", "first", minute=2),
        record("second", "a", "revised", minute=3),
        record("second", "c", "correctable", minute=4),
        record("second", "d", "new", minute=5),
    ])


def fail_after_publish(root: Path) -> None:
    from jobs.streaming import bronze_to_silver

    publish = bronze_to_silver.SilverWriter.publish

    def interrupted(writer, batch, batch_id):
        publish(writer, batch, batch_id)
        raise RuntimeError("silver verification fault after publication")

    bronze_to_silver.SilverWriter.publish = interrupted
    sys.argv = [
        "bronze_to_silver", "--bronze-root", str(root / "bronze" / "v1"),
        "--silver-root", str(root / "silver"), "--checkpoint-root", str(root / "checkpoints"),
        "--dataset", "mock", "--available-now",
    ]
    bronze_to_silver.main()


def verify(root: Path, phase: str) -> None:
    from pyspark.sql import SparkSession

    from jobs.streaming.bronze_to_silver import batch_directories, read_current_documents

    target = root / "silver" / "v1" / "mock"
    checkpoint = root / "checkpoints" / "silver-v1" / "mock"
    batches = batch_directories(target)
    assert len(batches) == (1 if phase == "first" else 2), batches
    totals = [json.loads((batch / "metrics.json").read_text()) for batch in batches]
    assert (totals[0]["input_count"], totals[0]["document_revision_count"],
            totals[0]["duplicate_count"], totals[0]["quarantine_count"]) == (8, 2, 1, 5)
    assert totals[0]["error_counts"] == {
        "invalid_bronze_json": 1, "invalid_collected_at": 1,
        "invalid_source_record_id": 1, "dataset_mismatch": 1, "unsupported_schema_version": 1,
    }
    if phase != "first":
        assert (totals[1]["input_count"], totals[1]["document_revision_count"],
                totals[1]["duplicate_count"], totals[1]["quarantine_count"]) == (4, 3, 1, 0)
    assert all((checkpoint / "commits" / str(item["batch_id"])).is_file() for item in totals)

    session = SparkSession.builder.appName("nabi-silver-verification").getOrCreate()
    session.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        current = read_current_documents(session, target)
        records = current.selectExpr("*", "date_format(published_at, 'HH:mm') as publication_utc").collect()
        observed = {row.source_record_id: row for row in records}
        assert len(records) == len(observed) == len({row.doc_id for row in records}) == (2 if phase == "first" else 4)
        assert observed["a"].title == ("first" if phase == "first" else "revised")
        assert observed["a"].publication_utc == "01:00" and observed["a"].event_time is None
        assert observed["a"].event_time_basis == "unavailable" and observed["a"].processed_at is not None
        assert all(row.is_mock for row in observed.values())
        pending = session.read.parquet(*(str(batch / "embedding_pending") for batch in batches))
        assert {(row.status, row.reason, row.is_mock) for row in pending.select("status", "reason", "is_mock").distinct().collect()} == {
            ("pending", "ai_endpoint_unconfigured", True)
        }
        revisions = session.read.parquet(*(str(batch / "documents") for batch in batches))
        expected_revisions = 2 if phase == "first" else 5
        assert revisions.count() == revisions.select("revision_id").distinct().count() == expected_revisions
        assert pending.count() == pending.select("pending_id").distinct().count() == expected_revisions
        quarantine = session.read.parquet(*(str(batch / "quarantine") for batch in batches))
        assert quarantine.count() == 5 and "value" not in quarantine.columns and "payload" not in quarantine.columns
        lineage = session.read.parquet(*(str(batch / "lineage") for batch in batches))
        assert lineage.count() == (3 if phase == "first" else 7)
        assert lineage.filter("source_record_id = 'a'").select("doc_id").distinct().count() == 1
        if phase != "first":
            assert observed["c"].title == "correctable"
            assert lineage.filter("source_record_id = 'a'").select("revision_id").distinct().count() == 2
        summary = {
            "phase": phase, "batches": len(batches), "documents": len(observed),
            "ids": {key: row.doc_id for key, row in sorted(observed.items())},
            "quarantined": 5, "revisions": expected_revisions,
        }
        (root / f"verification-{phase}.json").write_text(json.dumps(summary, sort_keys=True) + "\n")
    finally:
        session.stop()


if __name__ == "__main__":
    action, data_path, *options = sys.argv[1:]
    root_path = Path(data_path)
    if action == "first":
        first_fixtures(root_path)
    elif action == "second":
        second_fixtures(root_path)
    elif action == "fail-after-publish":
        fail_after_publish(root_path)
    else:
        assert action == "verify"
        verify(root_path, options[0])
