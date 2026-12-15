import json
import sys
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest

from ai.contract import DIMENSION, PREPROCESSING, make_item, model_for
from ai.tests.test_real_preview import FixtureTransport
from analysis.events import EmbeddingSpace
from silver_scenario import record


def publish_fixture_bronze(root, collection, records):
    bronze = root / "bronze" / "v1"
    path = bronze / "source=policy-news" / "ingest_date=2026-12-05" / f"{collection}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for source_id, title, minute in records:
        fixture = record(collection, source_id, title, minute)
        fixture.update(source="policy-news", payload=json.dumps({
            "NewsItemId": source_id, "KoglType": "1", "provider": "대한민국 정책브리핑",
            "OriginalUrl": f"https://www.korea.kr/{source_id}", "Title": title,
        }))
        rows.append(fixture)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return bronze


@contextmanager
def legacy_queue_format(contents, *args, **kwargs):
    from pyspark.sql import functions as F

    with contents(*args, **kwargs) as (metrics, tables):
        yield metrics, [
            (name, table.withColumn("status", F.lit("blocked_source_rights"))
             .withColumn("reason", F.lit("embedding_permission_unverified")) if name == "embedding_pending" else table)
            for name, table in tables
        ]


def test_real_pending_cli_dry_run_and_delivery_without_a_policy_file(tmp_path, monkeypatch, capsys):
    pyspark = pytest.importorskip("pyspark")
    from jobs import embedding_pending
    from jobs.batch import topic_input
    from jobs.streaming import bronze_to_silver

    bronze = publish_fixture_bronze(tmp_path, "legacy", [("revisioned", "이전 제목", 0), ("legacy", "기존 제목", 1)])
    silver, checkpoint, state = (tmp_path / name for name in ("silver", "checkpoint", "state"))
    target = silver / "v1" / "real"
    monkeypatch.setattr(sys, "argv", ["bronze_to_silver", "--bronze-root", str(bronze), "--silver-root", str(silver),
                                     "--checkpoint-root", str(checkpoint), "--dataset", "real", "--available-now"])
    with monkeypatch.context() as old_release:
        contents = bronze_to_silver.SilverWriter._batch_contents
        old_release.setattr(bronze_to_silver.SilverWriter, "_batch_contents",
                            lambda self, *a, **kw: legacy_queue_format(contents, self, *a, **kw))
        bronze_to_silver.main()
    publish_fixture_bronze(tmp_path, "current", [("revisioned", "현재 제목", 5), ("new", "새 기사", 4)])
    bronze_to_silver.main()

    spark = pyspark.sql.SparkSession.builder.getOrCreate()
    try:
        documents = spark.read.parquet(str(target / "batches" / "*" / "documents")).select("doc_id", "revision_id", "title")
        docs = {row.title: row for row in documents.collect()}
        latest = sorted((target / "batches").iterdir())[-1]
        queue = spark.read.parquet(str(latest / "embedding_pending"))
        assert {row.status for row in queue.select("status").distinct().collect()} == {"pending"}
    finally:
        spark.stop()
    def bytes_by_path():
        return {p: p.read_bytes() for folder in (silver, checkpoint) for p in folder.rglob("*") if p.is_file()}

    before = bytes_by_path()
    client = FixtureTransport()
    endpoints = []

    def transport(endpoint, token):
        endpoints.append((endpoint, token))
        return client

    monkeypatch.setattr(embedding_pending, "EmbeddingClient", transport)
    monkeypatch.delenv("NABI_AI_REAL_DOCUMENT_TOKEN", raising=False)
    monkeypatch.delenv("NABI_AI_REAL_PREVIEW_TOKEN", raising=False)
    arguments = ["embedding_pending", "--silver-root", str(silver), "--state-root", str(state), "--dataset", "real"]
    monkeypatch.setattr(sys, "argv", [*arguments, "--dry-run"])
    embedding_pending.main()
    inspection = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert inspection["queue_candidates"] == 3 and inspection["legacy_queue_count"] == 1
    assert inspection["would_embed"] == 3
    assert not endpoints and not state.exists()

    monkeypatch.setenv("NABI_AI_REAL_DOCUMENT_TOKEN", "synthetic-document-token")
    monkeypatch.setattr(sys, "argv", [*arguments, "--endpoint", "http://synthetic.invalid"])
    from ai.consumer import DeliveryError

    def rejected(model):
        raise DeliveryError("http_401", False)

    with monkeypatch.context() as invalid_auth:
        invalid_auth.setattr(client, "verify_document_access", rejected)
        with pytest.raises(SystemExit) as blocked:
            embedding_pending.main()
        assert blocked.value.code == 75
        assert json.loads(capsys.readouterr().err)["reason"] == "http_401"
        assert not client.deliveries and not state.exists()
    embedding_pending.main()
    delivered = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert delivered["queue_candidates"] == 3 and delivered["legacy_queue_count"] == 1
    assert "delivery_blocked_source_rights" not in delivered
    assert delivered["embedded"] == 3
    assert len(endpoints) == 2
    assert {item["title"] for message in client.deliveries for item in message["items"]} == {"현재 제목", "기존 제목", "새 기사"}
    assert bytes_by_path() == before
    embedding_pending.main()
    repeated = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert repeated["already_embedded"] == 3 and repeated["embedded"] == 0
    assert repeated["embedding_state_ref"] == delivered["embedding_state_ref"]
    assert len(client.deliveries) == 1

    model = model_for("cuda")
    space = EmbeddingSpace("real", model.model_id, model.model_revision, PREPROCESSING, "cuda", DIMENSION)
    space_file = tmp_path / "space.json"
    space_file.write_text(json.dumps(vars(space)))
    output = tmp_path / "topics"
    cutoff = (datetime.now(UTC) + timedelta(seconds=1)).isoformat()
    monkeypatch.setattr(sys, "argv", ["topic_input", "--silver-root", str(silver), "--embedding-state", str(state),
                                     "--space", str(space_file), "--as-of", cutoff,
                                     "--output", str(output)])
    topic_input.main()
    publication = json.loads(capsys.readouterr().out.splitlines()[-1])
    store = topic_input.TopicInputs(output, None, space)
    _, members = store._read(publication["generation"])
    assert publication["documents"] == 3
    assert all(row["scope_generation"] == store.scope.generation and "decisions" not in row for row in members)
    assert {row["embedding_key"] for row in members} == {
        make_item(model, "real", entry.doc_id, entry.revision_id, entry.title).embedding_key
        for title, entry in docs.items() if title in {"현재 제목", "기존 제목", "새 기사"}
    }
    assert bytes_by_path() == before
