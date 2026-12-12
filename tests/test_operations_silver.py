"""Check Spark v1 source/commit metadata without starting Spark."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from jobs.operations_pipeline import files_ref, process, verified_silver
from jobs.operations_runner import Runner
from jobs.silver_snapshot import ARTIFACTS, batch_inventory, batch_proof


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
    binding = {
        "bronze_path": str(config.bronze), "spark_query_id": "example-query",
        "dataset": "real", "processing_version": "bronze-to-silver-v1",
    }
    write(config.silver_real / "_stream.json", json.dumps(binding))
    write(batch / "metrics.json", json.dumps({
        "dataset": "real", "batch_id": 0, "input_count": 1, "document_revision_count": 1,
        "processing_version": "bronze-to-silver-v1", "processed_at": "2026-12-09T15:00:00+00:00",
    }))
    for name in ("documents", "lineage", "quarantine", "embedding_pending"):
        write(batch / name / "_SUCCESS", "")
        # This unit fixture tests the journal and byte proof. The Silver scenario reads real Spark Parquet.
        (batch / name / "part-0000.parquet").write_bytes(b"PAR1fixture\x01\x00\x00\x00PAR1")
    write(batch / ARTIFACTS, json.dumps(batch_proof(binding, 0, batch_inventory(batch))))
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


def test_manual_embedding_reuses_verified_silver_after_source_log_housekeeping(silver_state, monkeypatch):
    from analysis.events import digest
    from jobs import operations_pipeline as pipeline

    config, bronze, checkpoint, batch = silver_state
    older = bronze.with_name("older.jsonl")
    write(older, "{}\n")
    logs = checkpoint / "sources/0"
    write(logs / "0", f"v1\n{json.dumps(tracked_file(older, 0))}\n")
    write(logs / "1", f"v1\n{json.dumps(tracked_file(bronze, 1))}\n")
    write(checkpoint / "offsets/0", 'v1\n{}\n{"logOffset":1}\n')
    config.enable_document_embedding = False
    monkeypatch.setattr(pipeline, "model_inputs", lambda _: (
        SimpleNamespace(scope=SimpleNamespace(generation="source-scope")), None,
    ))
    config.space = config.workspace / "space.json"
    write(config.space, "{}")

    with Runner(config.workspace / "runs", "process", "real", emit=lambda _: None) as runner:
        assert process(config, runner, "silver") == 0
        # The current checkpoint and log stay intact while older source evidence is missing.
        (logs / "0").unlink()
        assert verified_silver(config, bronze_inputs(config)) is None
        assert process(config, runner, "embedding") == 78
        assert {row["job"]: row["reason"] for row in runner.status()}["embedding"] == "document_embedding_disabled"
        assert (runner.root / "silver/inputs" / f"{digest(bronze_inputs(config))}.json").is_file()
        (batch / "documents/_SUCCESS").unlink()
        assert process(config, runner, "embedding") == 75
        assert {row["job"]: row["reason"] for row in runner.status()}["embedding"] == "silver_not_ready"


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


@pytest.mark.parametrize("table", ("documents", "lineage", "embedding_pending"))
def test_damaged_silver_is_not_readopted_from_bronze_logs(silver_state, table):
    config, _, _, batch = silver_state
    previous = verified_silver(config, bronze_inputs(config))
    assert previous is not None
    artifact = batch / table / "part-0000.parquet"
    artifact.write_bytes(b"PAR1damaged\x01\x00\x00\x00PAR1")
    assert verified_silver(config, bronze_inputs(config), previous) is None
    assert artifact.read_bytes() == b"PAR1damaged\x01\x00\x00\x00PAR1"


def test_embedding_supersedes_legacy_receipts_and_repairs_missing_state(silver_state, monkeypatch):
    from ai.consumer import embedding_state_ref
    from analysis.events import digest
    from jobs import operations_pipeline as pipeline

    config, _, _, _ = silver_state
    config.space = config.workspace / "space.json"
    config.scoring = config.workspace / "scoring.json"
    write(config.space, Path("infra/ops/space.example.json").read_text())
    write(config.scoring, Path("infra/ops/topic-scoring.example.json").read_text())
    config.policy = Path("analysis/topic_policy.synthetic.json")
    config.enable_document_embedding = True
    config.ai_origin = "http://synthetic.invalid"
    directory = config.workspace / "embeddings/v1/real/cuda"
    vector = directory / "aa" / f"{'a' * 64}.json"
    attempts = []

    def invoke(self, job, started):
        self._record(started, attempt=True)
        attempts.append(job.input_ref)
        assert "--rights" not in job.command and "--enable-real-preview" not in job.command
        assert not vector.exists()
        write(vector, '{"status":"embedded"}')
        return 0, "child_exit", {"queue_candidates": 1, "legacy_queue_count": 1, "embedded": 1,
                                 "embedding_state_ref": embedding_state_ref(directory)}

    monkeypatch.setattr(pipeline, "gpu_ready", lambda *_: True)
    monkeypatch.setattr(pipeline, "spark_probe", lambda *_: None)
    monkeypatch.setattr(Runner, "_invoke", invoke)
    with Runner(config.workspace / "runs", "process", "real", emit=lambda _: None) as runner:
        silver = verified_silver(config, bronze_inputs(config))["silver_ref"]
        old_ref = digest(["silver-pending-and-legacy-v2", silver, ["old-policy", [], pipeline.checksum(config.space)], []])
        runner._record({**runner._identity("embedding", old_ref), "status": "succeeded", "attempt": 1,
                        "attempt_id": None,
                        "receipt": {"queue_candidates": 1, "delivery_blocked_source_rights": 1}}, attempt=True)
        legacy = runner.root / "embedding" / "inputs" / f"{old_ref}.json"
        before = legacy.read_bytes()
        assert process(config, runner, "embedding") == 0
        assert len(attempts) == 1 and attempts[0] != old_ref and vector.is_file()
        write(config.workspace / "rights.json", "an old unreadable policy file")
        assert process(config, runner, "embedding") == 0 and len(attempts) == 1

        vector.rename(config.workspace / "synthetic-lost-state.json")
        assert process(config, runner, "embedding") == 0 and len(attempts) == 2
        assert vector.is_file() and attempts[0] == attempts[1]
        assert process(config, runner, "embedding") == 0 and len(attempts) == 2
        assert legacy.read_bytes() == before


@pytest.mark.parametrize("damage", (False, True))
def test_last_interrupted_topic_input_attempt_reconciles_only_intact_output(silver_state, monkeypatch, damage):
    from datetime import UTC, datetime, timedelta

    from analysis.events import utc
    from jobs.operations_pipeline import model_inputs
    from jobs.silver_snapshot import select_silver

    config, _, _, _ = silver_state
    config.space = config.workspace / "space.json"
    config.scoring = config.workspace / "scoring.json"
    config.policy = Path("analysis/topic_policy.synthetic.json")
    config.collections = config.bronze
    write(config.space, Path("infra/ops/space.example.json").read_text())
    write(config.scoring, Path("infra/ops/topic-scoring.example.json").read_text())
    inputs, _ = model_inputs(config)
    assert inputs.read_current() is None
    clock = datetime(2026, 12, 10, tzinfo=UTC)
    attempts = 0

    def finish(self, job, started):
        self._record(started, attempt=True)
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return 1, "child_exit", None
        if attempts > 3:
            pytest.fail("An exhausted job must not start a new child")
        cutoff = utc(job.command[job.command.index("--as-of") + 1])
        _, snapshot = select_silver(config.silver_real, cutoff)
        options = {}
        if "--operation-input-ref" in job.command:
            options["operation_input_ref"] = job.command[job.command.index("--operation-input-ref") + 1]
        manifest = inputs.publish(snapshot, cutoff, inputs.scope, [], [], **options)
        if damage:
            (inputs.root / "generations" / manifest["generation"] / "vectors.jsonl").write_text("corrupt")
        # Interrupt after the child published, before there was any output/receipt in the journal.
        raise KeyboardInterrupt

    monkeypatch.setattr(Runner, "_invoke", finish)
    monkeypatch.setattr("jobs.operations_pipeline.spark_probe", lambda _: None)
    runs = config.workspace / "runs"
    for attempt in range(3):
        with Runner(runs, "process", "real", clock=lambda: clock) as runner:
            if attempt == 2:
                with pytest.raises(KeyboardInterrupt):
                    process(config, runner, "topic_input")
            else:
                assert process(config, runner, "topic_input") == 1
        clock += timedelta(minutes=10)
    with Runner(runs, "process", "real", clock=lambda: clock) as runner:
        result = process(config, runner, "topic_input")
        row, = runner.status()
    assert attempts == row["attempt"] == 3
    if damage:
        assert row["status"] == "blocked" and row["reason"] == "attempts_exhausted"
    else:
        assert result == 0 and row["status"] == "succeeded"
        assert row["reason"] == "recovered_artifact"


def test_legacy_silver_attestation_replays_bronze_and_preserves_batches(tmp_path, monkeypatch):
    import sys

    pyspark = pytest.importorskip("pyspark")
    from jobs.streaming import bronze_to_silver
    from test_real_preview_pending import legacy_queue_format, publish_fixture_bronze

    bronze = publish_fixture_bronze(tmp_path, "fixture", [("article", "원본 제목", 0)])
    silver, checkpoint, verification = (tmp_path / name for name in ("silver", "checkpoint", "verification"))
    arguments = ["bronze_to_silver", "--bronze-root", str(bronze), "--silver-root", str(silver),
                 "--checkpoint-root", str(checkpoint), "--dataset", "real", "--available-now"]
    monkeypatch.setattr(sys, "argv", arguments)
    with monkeypatch.context() as old_release:
        contents = bronze_to_silver.SilverWriter._batch_contents
        old_release.setattr(bronze_to_silver.SilverWriter, "_batch_contents",
                            lambda self, *a, **kw: legacy_queue_format(contents, self, *a, **kw))
        bronze_to_silver.main()

    batch, = (silver / "v1/real/batches").iterdir()
    (batch / ARTIFACTS).rename(tmp_path / "fixture-original-proof.json")
    before = batch_inventory(batch)
    monkeypatch.setattr(sys, "argv", [*arguments, "--verification-root", str(verification)])
    bronze_to_silver.main()
    assert batch_inventory(batch) == before and not (batch / ARTIFACTS).exists()
    attestation, = verification.glob("*/*.json")
    assert json.loads(attestation.read_bytes())["files"] == before

    # The candidate replacement is readable Parquet with the same schema and row count.
    attestation.rename(tmp_path / "fixture-previous-attestation.json")
    original = tmp_path / "fixture-original-documents"
    (batch / "documents").rename(original)
    spark = pyspark.sql.SparkSession.builder.getOrCreate()
    try:
        spark.read.parquet(str(original)).withColumn(
            "title", pyspark.sql.functions.lit("다른 제목"),
        ).write.parquet(str(batch / "documents"))
    finally:
        spark.stop()
    damaged = batch_inventory(batch)
    with pytest.raises(ValueError, match="documents differs from committed Bronze"):
        bronze_to_silver.main()
    assert not attestation.exists() and batch_inventory(batch) == damaged
