"""Synthetic source and controlled faults for the local Docker MVP verification."""
import argparse
import hashlib
import json
import os
import threading
import time
from collections.abc import Iterator
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from ai.consumer import EmbeddingClient, PendingConsumer
from ai.contract import DIMENSION, PREPROCESSING, make_item, model_for
from analysis.event_catalog import CatalogStore, atomic_json
from analysis.events import Document, EmbeddingSpace, Policy
from analysis.industry_mapping import CLASSIFICATION
from collectors.nabi_collector.models import SourceRecord
from collectors.nabi_collector.runner import run_collection
from jobs.batch.gold import TABLES, publish, read_current
from jobs.batch.scoring import Settings
from jobs.embedding_pending import read_items
from jobs.event_detection import spark_records

ROOT = Path("/nabi/data")
TITLE = "합성 검증 별빛시 전기버스 도입"
MODEL = model_for("mock")
SPACE = EmbeddingSpace("mock", MODEL.model_id, MODEL.model_revision, PREPROCESSING, "mock", DIMENSION)
POLICY = Policy(.85, .85, 24)


def read(path: Path) -> dict:
    return json.loads(path.read_bytes())


def initialize() -> None:
    as_of = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) + timedelta(hours=2)
    atomic_json(ROOT / "experiment.json", {"as_of": as_of.isoformat(), "title": TITLE,
                                          "actor": "fixture-city", "place": "fixture-depot"})
    atomic_json(ROOT / "space.json", asdict(SPACE))
    atomic_json(ROOT / "policy.json", asdict(POLICY))
    atomic_json(ROOT / "settings.json", asdict(Settings("event_time", ("mock",), 3600, 3, 1, 1, 1, 2, 0, 100, 20)))
    with (ROOT / "coverage.jsonl").open("w") as file:
        for hour in range(1, 5):
            file.write(json.dumps({"source": "mock", "window_start": (as_of - timedelta(hours=hour)).isoformat(),
                                   "time_basis": "event_time", "coverage_kind": "synthetic_complete", "complete": True,
                                   "evidence_ref": "mvp-fixture:known-synthetic-coverage"}) + "\n")


class FixtureSource:
    source = "mock"

    def __init__(self, phase: str) -> None:
        self.phase = phase
        self.fixture = read(ROOT / "experiment.json")

    def collect(self) -> Iterator[SourceRecord]:
        as_of = datetime.fromisoformat(self.fixture["as_of"])
        moments = {"a": as_of - timedelta(hours=3, minutes=45), "b": as_of - timedelta(hours=2, minutes=45),
                   "c": as_of - timedelta(hours=2, minutes=25)}
        for key in "abc" if self.phase == "two" else "ab":
            event = moments[key]
            published = event + timedelta(minutes=10 if key == "b" and self.phase == "two" else 5)
            yield SourceRecord("news", {"title": TITLE, "actor": self.fixture["actor"], "place": self.fixture["place"]},
                               f"mvp-{key}", language="ko", event_region="KR", event_time=event, published_at=published)
            if self.phase == "fail":
                raise RuntimeError("controlled source failure")


def collect(phase: str) -> None:
    if phase == "fail":
        started = time.monotonic()
        try:
            run_collection(FixtureSource(phase), ROOT, "mvp-failed")
        except RuntimeError as error:
            assert str(error) == "controlled source failure"
        else:
            raise AssertionError("Expected the source to fail")
        assert not list((ROOT / "bronze").glob("**/*.jsonl"))
        print(json.dumps({"fault": "collector", "publication_count": 0, "seconds": time.monotonic() - started}))
        return
    result = run_collection(FixtureSource(phase), ROOT, f"mvp-{phase}")
    print(json.dumps({"collection": phase, "status": result.status, "completion": asdict(result.completion)}, default=str))


def events() -> None:
    # Reconstruct only fixture-provided event context from the cited Bronze file.
    # Silver keeps the trace and never invents actor/place for normal documents.
    store = CatalogStore(ROOT / "catalog", SPACE, POLICY)
    fixture = read(ROOT / "experiment.json")

    def verified_documents() -> Iterator[Document]:
        for document in spark_records(ROOT / "embeddings", ROOT / "silver", SPACE):
            path = Path(unquote(urlsplit(document.event_evidence_ref).path))
            assert path.is_relative_to(ROOT / "bronze")
            for line in path.read_text().splitlines():
                source = json.loads(line)
                payload = json.loads(source["payload"])
                identity = {key: source[key] for key in ("source", "source_record_id")}
                doc_id = hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()
                if (source["source"] == "mock" and doc_id == document.doc_id and payload["title"] == document.title
                        and datetime.fromisoformat(source["collected_at"]) == datetime.fromisoformat(document.observed_at)
                        and datetime.fromisoformat(source["event_time"]) == datetime.fromisoformat(document.event_time)):
                    assert payload["actor"] == fixture["actor"] and payload["place"] == fixture["place"]
                    yield replace(document, actor_id=payload["actor"], place_id=payload["place"])
                    break
            else:
                raise AssertionError("Fixture context could not be traced back to Bronze")

    print(json.dumps(store.ingest(verified_documents())))


def profiles() -> None:
    # Also pass the control description through the real local Mock HTTP endpoint.
    item = make_item(MODEL, "mock", "fixture-profile", "v1", TITLE)
    outcomes = EmbeddingClient("http://mock-ai:8000", os.environ["NABI_AI_TOKEN"]).send(MODEL, "mock", [item])
    atomic_json(ROOT / "profiles.json", {"schema_version": 1, "space": asdict(SPACE), "classification": CLASSIFICATION,
                "profiles": [{"code": "A", "description": TITLE, "description_ref": "mvp-fixture:exact-control",
                              "vector": outcomes[item.embedding_key]["vector"]}]})


def timeout() -> None:
    from pyspark.sql import SparkSession

    received = threading.Event()

    class SlowHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            received.set()
            time.sleep(2)

    spark = SparkSession.builder.appName("nabi-mvp-delayed-peer").getOrCreate()
    try:
        with ThreadingHTTPServer(("127.0.0.1", 0), SlowHandler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            start = time.monotonic()
            try:
                counts = PendingConsumer(ROOT / "embeddings", MODEL, EmbeddingClient(
                    f"http://127.0.0.1:{server.server_port}", os.environ["NABI_AI_TOKEN"], .2,
                )).run(read_items(spark, ROOT / "silver/v1/mock", MODEL, {}))
            finally:
                server.shutdown()
                thread.join()
        assert received.is_set() and counts.get("retryable_error") == 2, counts
        print(json.dumps({"fault": "http_timeout", "retryable": 2, "job_seconds": time.monotonic() - start}))
    finally:
        spark.stop()


def gold_fault() -> None:
    from pyspark.sql import SparkSession

    gold_root, = (ROOT / "gold/v1").glob("*/")
    current = read_current(gold_root)
    spark = SparkSession.builder.appName("nabi-mvp-partial-gold").getOrCreate()

    def fail(stage: Path, _: str) -> None:
        source = gold_root / "generations" / current["generation"] / TABLES[0]
        spark.read.parquet(str(source)).write.parquet(str(stage / TABLES[0]))
        raise OSError("controlled partial Gold write")

    start = time.monotonic()
    try:
        try:
            publish(gold_root, {**current["identity"], "verification_fault": "partial"}, fail)
        except OSError as error:
            assert str(error) == "controlled partial Gold write"
        else:
            raise AssertionError("Expected the staged Parquet write to fail")
        assert read_current(gold_root) == current
        print(json.dumps({"fault": "gold_partial", "preserved": current["generation"], "seconds": time.monotonic() - start}))
    finally:
        spark.stop()


def inspect() -> None:
    from pyspark.sql import SparkSession
    from jobs.streaming.bronze_to_silver import batch_directories, read_current_documents

    spark = SparkSession.builder.appName("nabi-mvp-lineage").getOrCreate()
    target = ROOT / "silver/v1/mock"
    try:
        batches = batch_directories(target)
        revisions = spark.read.parquet(*(str(batch / "documents") for batch in batches))
        versions = [row.asDict() for row in revisions.select(
            "source_record_id", "doc_id", "revision_id", "collection_id", "bronze_sha256", "bronze_file",
        ).orderBy("source_record_id", "collection_id").collect()]
        lineage = spark.read.parquet(*(str(batch / "lineage") for batch in batches)).count()
        docs = [row.asDict() for row in read_current_documents(spark, target).select("doc_id", "revision_id").collect()]
        embeddings = [read(path) for path in (ROOT / "embeddings/v1/mock/mock").glob("*/*.json")]
        generation, catalog = CatalogStore(ROOT / "catalog", SPACE, POLICY).read()
        assert len(versions) == len(embeddings) == lineage - (1 if len(docs) == 3 else 0)
        assert all(row["status"] == "embedded" for row in embeddings)
        assert {(doc["doc_id"], doc["revision_id"]) for doc in versions} == {
            (row["doc_id"], row["revision_id"]) for row in embeddings}
        event, = catalog.events
        assert {(row["doc_id"], row["revision_id"]) for row in docs} == {
            (member.document.doc_id, member.document.revision_id) for member in event.members}
        print(json.dumps({"documents": sorted(docs, key=lambda row: row["doc_id"]), "revisions": versions, "lineage": lineage,
                          "embedding_keys": sorted(row["embedding_key"] for row in embeddings),
                          "catalog_generation": generation, "event_id": event.event_id}))
    finally:
        spark.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("init", "fail", "one", "two", "events", "profiles", "timeout", "gold-fault", "inspect"))
    step = parser.parse_args().step
    if step in {"fail", "one", "two"}:
        collect(step)
    else:
        {"init": initialize, "events": events, "profiles": profiles, "timeout": timeout,
         "gold-fault": gold_fault, "inspect": inspect}[step]()


if __name__ == "__main__":
    main()
