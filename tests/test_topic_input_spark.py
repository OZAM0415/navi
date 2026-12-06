"""Run the actual input CLI against local Silver and completed synthetic state."""

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from analysis.events import digest
from analysis.source_rights import RightsStore
from jobs.batch import topic_input
from jobs.streaming import bronze_to_silver
from silver_scenario import publish, record
from test_rights_input import SPACE, policy, row, rule


def bytes_by_path(root: Path):
    return {path: digest(path.read_bytes().hex()) for path in root.rglob("*") if path.is_file()}


def test_spark_cli_selects_latest_without_falling_back_to_previous_revision(tmp_path, monkeypatch, capsys):
    pyspark = pytest.importorskip("pyspark")
    publish(tmp_path, "first", [record("first", "a", "old title"), record("first", "b", "other")])
    publish(tmp_path, "second", [record("second", "a", "new title", minute=5)])
    silver = tmp_path / "silver"
    checkpoints = tmp_path / "checkpoints"
    monkeypatch.setattr(sys, "argv", [
        "bronze_to_silver", "--bronze-root", str(tmp_path / "bronze" / "v1"), "--silver-root", str(silver),
        "--checkpoint-root", str(checkpoints), "--dataset", "mock", "--available-now",
    ])
    bronze_to_silver.main()

    state = tmp_path / "embedding-state"
    files = state / "v1" / "mock" / "mock" / "00"
    files.mkdir(parents=True)
    spark = pyspark.sql.SparkSession.builder.getOrCreate()
    try:
        docs = spark.read.parquet(str(silver / "v1" / "mock" / "batches" / "*" / "documents")).collect()
        assert len(docs) == 3
        for doc in docs:
            result = row(doc.doc_id, doc.revision_id)
            (files / f"{result['embedding_key']}.json").write_text(json.dumps(result))
        latest = next(doc for doc in docs if doc.title == "new title")
    finally:
        spark.stop()

    rights = RightsStore(tmp_path / "rights.json")
    rights.replace(policy(rule()))
    space_file = tmp_path / "space.json"
    space_file.write_text(json.dumps(vars(SPACE)))
    output = tmp_path / "topic-input"
    cutoff = (datetime.now(UTC) + timedelta(seconds=1)).isoformat()
    arguments = ["topic_input", "--silver-root", str(silver), "--embedding-state", str(state),
                 "--rights", str(rights.path), "--space", str(space_file), "--as-of", cutoff, "--output", str(output)]
    before = {**bytes_by_path(silver), **bytes_by_path(checkpoints), **bytes_by_path(state)}
    monkeypatch.setattr(sys, "argv", arguments)
    topic_input.main()
    published = json.loads(capsys.readouterr().out.splitlines()[-1])
    store = topic_input.TopicInputs(output, rights, SPACE)
    assert published["documents"] == 2
    first = store.read_current()
    assert first["generation"] == published["generation"]
    _, members = store._read(first["generation"])
    assert {m["revision_id"] for m in members if m["doc_id"] == latest.doc_id} == {latest.revision_id}

    rights.replace(policy(rule(), rule("latest-revoked", doc_id=latest.doc_id, revision_id=latest.revision_id,
                                      revoked=True)))
    assert store.read_current() is None
    topic_input.main()
    second = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert second["documents"] == 1
    _, members = store._read(second["generation"])
    assert latest.doc_id not in {m["doc_id"] for m in members}
    assert before == {**bytes_by_path(silver), **bytes_by_path(checkpoints), **bytes_by_path(state)}
