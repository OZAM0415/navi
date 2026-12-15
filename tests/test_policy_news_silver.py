"""DF03 Collector output through the existing Silver v1 decoder and Spark writer."""
import json
import sys
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest

from collectors.nabi_collector.models import BronzeRecord
from collectors.nabi_collector.policy_news import _records
from collectors.nabi_collector.storage import bronze_line
from jobs.streaming import bronze_to_silver
from jobs.streaming.bronze_decode import decode_bronze


FIXTURE = json.loads((Path(__file__).parent / "fixtures/policy_news_subtitles.json").read_text("utf-8"))


def observation(case: dict) -> BronzeRecord:
    slots = case["slots"]
    tags = "".join(f"<{k}><![CDATA[{v}]]></{k}>" for k, v in slots.items() if v is not None)
    xml = f"""<response><header><resultCode>00</resultCode></header><body><totalCount>1</totalCount>
        <NewsItem><NewsItemId>demo-01</NewsItemId><Title>가상 소식</Title><KoglType>1</KoglType>
        <OriginalUrl>https://www.korea.kr/example/demo-01</OriginalUrl>{tags}
        <DataContents>omit-body</DataContents><ModifyId>omit-editor</ModifyId>
        <Image src="omit-image"/></NewsItem></body></response>"""
    record, = _records(xml.encode())
    if len(slots) != 3:  # Simulate old or incomplete payloads only at the input boundary.
        base = {k: v for k, v in record.payload.items() if not k.startswith("SubTitle")}
        record = replace(record, payload={**base, **slots})
    assert {k: v for k, v in record.payload.items() if k.startswith("SubTitle")} == slots
    return BronzeRecord.from_source(
        record, source="policy-news", collection_id=case["case"], collected_at=datetime(2026, 12, 14, 1, tzinfo=UTC),
    )


def fingerprint(**fields: object) -> str:
    return sha256(json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def test_df05_expected_hashes_and_silver_v1_projection() -> None:
    baseline = None
    for case in FIXTURE["observations"]:
        record = observation(case)
        line = bronze_line(record)
        assert "omit-" not in line and record.schema_version == 1 and isinstance(record.payload, str)
        path = f"/source=policy-news/ingest_date=2026-12-14/{record.collection_id}.jsonl"
        decoded = decode_bronze(line, path, "real")
        assert decoded.pop("collection_id") == case["case"]
        if baseline is None:
            baseline = decoded
        assert decoded == baseline
        doc = fingerprint(source=decoded["source"], source_record_id=decoded["source_record_id"])
        assert doc == FIXTURE["doc_id"]
        fields = {name: decoded[name] for name in bronze_to_silver.CONTENT_FIELDS}
        assert len(fields) == 12 and fingerprint(**fields) == FIXTURE["hashes"]["C"]["content_hash"]
        # Verify the contract examples only. DF05 owns selection across observations.
        if case["projection"] is None:
            assert 0 < len(case["slots"]) < 3 and case["current"] == "X1"
            continue
        expected = FIXTURE["hashes"][case["projection"]]
        slots = [case["slots"].get(f"SubTitle{i}") for i in (1, 2, 3)]
        subtitle = "\n".join(v for v in slots if v) or None
        assert subtitle == expected["subtitle"]
        if subtitle:
            fields.update(subtitle=subtitle, description=None)
        content = fingerprint(**fields)
        assert content == expected["content_hash"]
        assert fingerprint(doc_id=doc, content_hash=content) == expected["revision_id"]
        assert case["current"] == ("X1" if case["case"] == "replay-legacy" else case["projection"])


def test_spark_v1_keeps_one_revision_all_observations_and_safe_quarantine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    pyspark = pytest.importorskip("pyspark")
    bronze = tmp_path / "bronze/v1"
    source = bronze / "source=policy-news/ingest_date=2026-12-14"
    source.mkdir(parents=True)
    cases = FIXTURE["observations"]
    for case in cases:
        record = observation(case)
        (source / f"{record.collection_id}.jsonl").write_text(bronze_line(record), encoding="utf-8")
        if case["case"] in {"legacy", "add"}:
            bad = replace(record, source_record_id="other", collection_id="bad-" + record.collection_id)
            (source / f"{bad.collection_id}.jsonl").write_text(bronze_line(bad), encoding="utf-8")

    silver = tmp_path / "silver"
    monkeypatch.setattr(sys, "argv", [
        "bronze_to_silver", "--bronze-root", str(bronze), "--silver-root", str(silver),
        "--checkpoint-root", str(tmp_path / "checkpoints"), "--dataset", "real", "--available-now",
    ])
    bronze_to_silver.main()
    batch, = bronze_to_silver.batch_directories(silver / "v1/real")
    metrics = json.loads((batch / "metrics.json").read_bytes())
    assert metrics["input_count"] == len(cases) + 2
    assert metrics["document_revision_count"] == metrics["embedding_queue_count"] == 1
    assert metrics["duplicate_count"] == len(cases) - 1
    assert metrics["quarantine_count"] == 2 and metrics["error_counts"] == {"source_record_id_mismatch": 2}
    spark = pyspark.sql.SparkSession.builder.getOrCreate()
    try:
        doc, = spark.read.parquet(str(batch / "documents")).collect()
        assert doc.doc_id == FIXTURE["doc_id"]
        assert doc.content_hash == FIXTURE["hashes"]["C"]["content_hash"]
        assert doc.revision_id == FIXTURE["hashes"]["C"]["revision_id"]
        lineage = spark.read.parquet(str(batch / "lineage")).collect()
        assert {r.collection_id for r in lineage} == {c["case"] for c in cases}
        assert sum(r.is_duplicate for r in lineage) == len(cases) - 1
        assert {(r.doc_id, r.revision_id) for r in lineage} == {(doc.doc_id, doc.revision_id)}
        quarantine = spark.read.parquet(str(batch / "quarantine")).collect()
        assert len(quarantine) == 2 and "omit-" not in repr(quarantine)
        assert all("payload" not in row.asDict() for row in quarantine)
    finally:
        spark.stop()
