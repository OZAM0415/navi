import json
import sys
from datetime import UTC, datetime, timedelta

import pytest

from ai.contract import DIMENSION, PREPROCESSING, make_item, model_for
from ai.tests.test_real_preview import FixtureTransport, grants
from analysis.events import EmbeddingSpace
from analysis.source_rights import RightsStore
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


def test_real_pending_cli_reads_only_by_default_and_sends_current_eligible_silver_titles(tmp_path, monkeypatch, capsys):
    pyspark = pytest.importorskip("pyspark")
    from jobs import embedding_pending
    from jobs.batch import topic_input
    from jobs.streaming import bronze_to_silver

    bronze = publish_fixture_bronze(tmp_path, "fixture", [
        ("approved", "이전 제목", 0), ("approved", "현재 제목", 5), ("denied", "차단 제목", 0),
    ])
    silver, checkpoint, state = (tmp_path / name for name in ("silver", "checkpoint", "state"))
    target = silver / "v1" / "real"
    rights = RightsStore(tmp_path / "permissions" / "rights.json")
    monkeypatch.setattr(sys, "argv", ["bronze_to_silver", "--bronze-root", str(bronze), "--silver-root", str(silver),
                                     "--checkpoint-root", str(checkpoint), "--dataset", "real", "--available-now"])
    bronze_to_silver.main()

    spark = pyspark.sql.SparkSession.builder.getOrCreate()
    try:
        documents = spark.read.parquet(str(target / "batches" / "*" / "documents")).select("doc_id", "revision_id", "title")
        docs = {row.title: row for row in documents.collect()}
    finally:
        spark.stop()
    denied = docs["차단 제목"]
    policy = grants(permissions={"embed": ["title"], "persist_vector": ["vector"], "analyze": ["vector"]}, revoked=True)
    policy["policies"][1].update(doc_id=denied.doc_id, revision_id=denied.revision_id)
    rights.replace(policy)

    def bytes_by_path():
        return {p: p.read_bytes() for folder in (silver, checkpoint) for p in folder.rglob("*") if p.is_file()}

    before = bytes_by_path()
    client = FixtureTransport()
    endpoints = []

    def transport(endpoint, token):
        endpoints.append((endpoint, token))
        return client

    monkeypatch.setattr(embedding_pending, "EmbeddingClient", transport)
    monkeypatch.setenv("NABI_AI_REAL_PREVIEW_TOKEN", "synthetic-preview-token")
    arguments = ["embedding_pending", "--silver-root", str(silver), "--state-root", str(state), "--dataset", "real",
                 "--inference-mode", "cuda", "--endpoint", "http://synthetic.invalid"]
    monkeypatch.setattr(sys, "argv", arguments)
    embedding_pending.main()
    inspection = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert inspection["blocked_source_rights"] == 3
    assert not endpoints and not state.exists()

    monkeypatch.setattr(sys, "argv", [*arguments, "--enable-real-preview", "--rights", str(rights.path)])
    embedding_pending.main()
    delivered = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert delivered["blocked_source_rights"] == 3
    assert delivered["delivery_blocked_source_rights"] == 1
    assert delivered["embedded"] == 1
    assert len(endpoints) == 1
    assert [item["title"] for message in client.deliveries for item in message["items"]] == ["현재 제목"]
    assert bytes_by_path() == before

    model = model_for("cuda")
    space = EmbeddingSpace("real", model.model_id, model.model_revision, PREPROCESSING, "cuda", DIMENSION)
    space_file = tmp_path / "space.json"
    space_file.write_text(json.dumps(vars(space)))
    output = tmp_path / "topics"
    cutoff = (datetime.now(UTC) + timedelta(seconds=1)).isoformat()
    monkeypatch.setattr(sys, "argv", ["topic_input", "--silver-root", str(silver), "--embedding-state", str(state),
                                     "--rights", str(rights.path), "--space", str(space_file), "--as-of", cutoff,
                                     "--output", str(output)])
    topic_input.main()
    publication = json.loads(capsys.readouterr().out.splitlines()[-1])
    store = topic_input.TopicInputs(output, rights, space)
    _, members = store._read(publication["generation"])
    latest = docs["현재 제목"]
    assert publication["documents"] == 1
    assert [row["embedding_key"] for row in members] == [
        make_item(model, "real", latest.doc_id, latest.revision_id, latest.title).embedding_key,
    ]
    assert bytes_by_path() == before
