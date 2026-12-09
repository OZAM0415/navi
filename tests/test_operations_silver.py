"""Check Spark v1 source/commit metadata without starting Spark."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from jobs.operations_pipeline import files_ref, process, verified_silver
from jobs.operations_runner import Runner


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def tracked_file(path: Path, offset: int) -> dict:
    return {"path": path.as_uri(), "timestamp": path.stat().st_mtime_ns // 1_000_000, "batchId": offset}


@pytest.fixture
def silver_state(tmp_path):
    config = SimpleNamespace(bronze=tmp_path / "bronze", silver_real=tmp_path / "silver/v1/real",
                             checkpoint=tmp_path / "checkpoints", silver=tmp_path / "silver",
                             workspace=tmp_path / "analysis", dataset="real")
    bronze = config.bronze / "source=policy-news/ingest_date=2026-12-09/fixture.jsonl"
    write(bronze, "{}\n")
    checkpoint = config.checkpoint / "silver-v1/real"
    batch = config.silver_real / "batches/00000000000000000000"
    write(checkpoint / ".writer.lock", "")
    write(config.silver_real / ".writer.lock", "")
    write(checkpoint / "metadata", json.dumps({"id": "example-query"}))
    write(checkpoint / "_silver_target", str(config.silver_real))
    write(checkpoint / "commits/0", 'v1\n{"nextBatchWatermarkMs":0}\n')
    write(checkpoint / "offsets/0", 'v1\n{}\n{"logOffset":0}\n')
    source_log = checkpoint / "sources/0/0"
    write(source_log, f"v1\n{json.dumps(tracked_file(bronze, 0))}\n")
    write(config.silver_real / "_stream.json", json.dumps({
        "bronze_path": str(config.bronze), "spark_query_id": "example-query",
        "dataset": "real", "processing_version": "bronze-to-silver-v1",
    }))
    write(batch / "metrics.json", json.dumps({
        "dataset": "real", "batch_id": 0, "input_count": 1, "document_revision_count": 1,
        "processing_version": "bronze-to-silver-v1", "processed_at": "2026-12-09T15:00:00+00:00",
    }))
    for name in ("documents", "lineage", "quarantine", "embedding_pending"):
        write(batch / name / "_SUCCESS", "")
        write(batch / name / "part-0000.parquet", "fixture")
    return config, bronze, checkpoint, batch


def bronze_inputs(config):
    return files_ref(config.bronze.glob("source=policy-news/ingest_date=*/*.jsonl"))


def test_existing_committed_bronze_can_be_adopted_without_spark(silver_state):
    config, _, _, _ = silver_state
    receipt = verified_silver(config, bronze_inputs(config))
    assert receipt["batches"] == 1 and receipt["offset"] == 0
    assert len(receipt["bronze_ref"]) == 64


def test_direct_silver_job_does_not_contact_spark_for_verified_input(silver_state):
    config, _, _, _ = silver_state
    # No Spark address is configured in this fixture.
    with Runner(config.workspace / "runs", "process", "real") as runner:
        assert process(config, runner, "silver") == 0
        assert runner.status()[0]["reason"] == "verified_existing_artifact"
        assert process(config, runner, "silver") == 0
        assert runner.status()[0]["status"] == "skipped"


def test_uncommitted_silver_does_not_start_new_downstream_analysis(silver_state, monkeypatch):
    config, _, checkpoint, _ = silver_state
    write(checkpoint / "offsets/1", 'v1\n{}\n{"logOffset":1}\n')
    monkeypatch.setattr("jobs.operations_pipeline.spark_probe", lambda _: "spark_unavailable")
    with Runner(config.workspace / "runs", "process", "real") as runner:
        assert process(config, runner, None) == 75
        assert [row["job"] for row in runner.status()] == ["silver"]


def test_new_bronze_is_not_marked_complete_by_existing_checkpoint(silver_state):
    config, existing, _, _ = silver_state
    previous = verified_silver(config, bronze_inputs(config))
    write(existing.with_name("new.jsonl"), "{}\n")
    assert verified_silver(config, bronze_inputs(config), previous) is None


def test_published_silver_without_checkpoint_commit_is_not_eligible(silver_state):
    config, _, checkpoint, _ = silver_state
    previous = verified_silver(config, bronze_inputs(config))
    write(checkpoint / "offsets/1", 'v1\n{}\n{"logOffset":1}\n')
    assert verified_silver(config, bronze_inputs(config), previous) is None


def test_mismatched_output_or_query_does_not_adopt_previous_receipt(silver_state):
    config, _, checkpoint, _ = silver_state
    previous = verified_silver(config, bronze_inputs(config))
    write(checkpoint / "metadata", json.dumps({"id": "another-query"}))
    assert verified_silver(config, bronze_inputs(config), previous) is None


def test_file_source_compact_log_is_recognized(silver_state):
    config, _, checkpoint, _ = silver_state
    source = checkpoint / "sources/0/0"
    source.rename(source.with_name("0.compact"))
    assert verified_silver(config, bronze_inputs(config))


def test_source_path_replacement_with_new_mtime_is_not_old_commit(silver_state):
    config, bronze, _, _ = silver_state
    before = bronze.stat()
    os.utime(bronze, ns=(before.st_atime_ns, before.st_mtime_ns + 2_000_000))
    assert verified_silver(config, bronze_inputs(config)) is None


def test_silver_incomplete_artifact_does_not_adopt_previous_receipt(silver_state):
    config, _, _, batch = silver_state
    previous = verified_silver(config, bronze_inputs(config))
    (batch / "embedding_pending/_SUCCESS").unlink()
    assert verified_silver(config, bronze_inputs(config), previous) is None
