"""Reproduce Collector → Silver → Topic Input → Catalog → Gold with synthetic documents."""
import argparse
import json
import math
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pyspark.sql import SparkSession

from analysis.events import EmbeddingSpace, digest
from analysis.source_rights import RightsStore
from analysis.topic_catalog import TopicCatalog
from analysis.topics import load_policy
from collectors.nabi_collector.collection_runs import Window
from collectors.nabi_collector.models import SourceRecord
from collectors.nabi_collector.runner import run_collection
from collectors.nabi_collector.sources import MockCollector
from jobs.batch import topic_gold_publication as publication
from jobs.batch.topic_catalog import run_batch
from jobs.batch.topic_gold import current_rights, generation_identity, output_profile, run
from jobs.batch.topic_gold_inputs import Inputs, capture_inputs, read_capture
from jobs.batch.topic_input import TopicInputs, eligible_members, spark_rows
from jobs.batch.trends import select_silver


def run_scenario(root: Path, *, explain: bool = False, verify_downstream=None, search_rights: bool = False, display_rights: bool = False):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    epoch = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    start = epoch - timedelta(hours=1)
    window = Window("mock", "mock", "g01-fixture", "published_at", start.isoformat(), epoch.isoformat(), "backfill")

    def receive(audit):
        audit.declared_count = audit.returned_count = 6
        rows = [SourceRecord("news", {"title": f"Synthetic fixture {index}"}, f"article-{index}",
                             published_at=start + timedelta(minutes=index + 1)) for index in range(4)]
        return [*rows, rows[0], SourceRecord("news", {"title": ""}, "quarantine", published_at=start)]

    kwargs = {"window": window, "receive": receive, "completeness_ref": "g01/closed-window"}
    collection = root / "collection"
    assert run_collection(MockCollector(), collection, "g01-fixture", **kwargs).status == "published"
    assert run_collection(MockCollector(), collection, "g01-fixture", **kwargs).status == "already_completed"
    other_window = Window("mock", "mock", "other-scope", "published_at", start.isoformat(), epoch.isoformat(), "backfill")

    def other(audit):
        audit.declared_count = audit.returned_count = 1
        return [SourceRecord("news", {"title": "Other scope"}, "foreign", published_at=start)]

    run_collection(MockCollector(), collection, "other-scope", window=other_window, receive=other,
                   completeness_ref="g01/other-scope")
    # Run the actual streaming entrypoint in its own Spark application.
    subprocess.run([
        sys.executable, "-B", "-m", "jobs.streaming.bronze_to_silver",
        "--bronze-root", str(collection / "bronze" / "v1"), "--silver-root", str(root / "silver"),
        "--checkpoint-root", str(root / "checkpoints"), "--dataset", "mock", "--available-now",
    ], check=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})

    store = RightsStore(root / "rights.json")
    rule = {
        "dataset": "mock", "source": "mock", "policy_id": "g01-base", "evidence_ref": "g01/fixture-rights",
        "effective_from": (start - timedelta(days=1)).isoformat(), "expires_at": None,
        "permissions": {"persist_vector": ["vector"], "analyze": ["vector", "published_at", "publisher", "origin_ref"]},
    }
    if search_rights:
        rule["permissions"]["index_search"] = ["vector"]
    if display_rights:
        rule["permissions"].update(persist_metadata=["title", "canonical_url"], display_evidence=["title", "canonical_url"])
    rights = store.replace({"schema_version": 1, "policies": [rule]})
    space = EmbeddingSpace("mock", "nabi/mock-embedding", "mock-v1", "title-v1", "mock", 1024)
    source = TopicInputs(root / "topic-input", store, space)
    policy = load_policy(Path(__file__).resolve().parents[1] / "analysis" / "topic_policy.synthetic.json")
    catalog = TopicCatalog(root / "catalog", space, policy)
    silver = root / "silver" / "v1" / "mock"
    inputs = Inputs(silver, collection, source, catalog)
    state = root / "embeddings"
    entries = state / "v1" / "mock" / "mock" / "00"
    entries.mkdir(parents=True, exist_ok=True)
    profile = {
        "scoring": {"time_basis": "published_at", "sources": ["mock"], "window_seconds": 3600, "report_windows": 1,
                    "baseline_windows": 1, "min_baseline_windows": 1, "min_baseline_documents": 1,
                    "persistence_windows": 1, "allowed_lateness_seconds": 0, "volume_cap": 100, "growth_prior": 4},
        "collections": {"mock": {"scope": "g01-fixture", "mode": "backfill"}},
        "publishers": {"p1": {"mock": ["Unseen fixture publisher"]}},
    }
    spark = SparkSession.builder.appName("topic-gold-synthetic-scenario").getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        cutoff = datetime.now(UTC).isoformat(timespec="microseconds")
        batches, reference = select_silver(silver, cutoff)
        docs = spark.read.parquet(*(str(batch / "documents") for batch in batches)).select(
            "source_record_id", "doc_id", "revision_id").orderBy("source_record_id").collect()
        assert len(docs) == 5
        for index, doc in enumerate(docs):
            angle = math.radians((0, 2, 4, 90, 180)[index])
            item = {
                **vars(space), "doc_id": doc.doc_id, "revision_id": doc.revision_id, "status": "embedded",
                "embedding_key": digest([doc.doc_id, doc.revision_id]),
                "vector": [math.cos(angle), math.sin(angle), *([0.0] * 1022)],
            }
            (entries / f"{index}.json").write_text(json.dumps(item))
        selected = spark_rows(spark, batches, silver, state, space, cutoff, 1000)
        members, vectors = eligible_members(selected, space, rights, datetime.now(UTC))
        source.publish(reference, cutoff, rights, members, vectors)
        result = run_batch(source, catalog, spark=spark, unit="g01-fixture", corroboration=[
            {"source": "mock", "doc_id": doc.doc_id, "revision_id": doc.revision_id,
             "origin_ref": f"fixture/{doc.source_record_id}"} for doc in docs
        ])
        assert (result["topics"], result["members"], result["pending"]) == (1, 3, 2)
        snapshot = read_capture(capture_inputs(inputs, profile, root / "captures"))
        gold = root / "gold"
        started = datetime.now(UTC)
        result = run(spark, inputs, snapshot, gold, mode="pit", active=True, explain=explain)
        identity = generation_identity(snapshot, "pit", True)
        directory = output_profile(gold, identity, True)
        manifest = publication.read_generation(directory, result["generation"])
        path = directory / "generations" / result["generation"]
        corpus = spark.read.parquet(str(path / "corpus_windows")).first()
        assert (corpus.eligible_document_count, corpus.assigned_document_count, corpus.unassigned_document_count) == (4, 3, 1)
        coverage = spark.read.parquet(str(path / "corpus_window_sources")).first()
        assert coverage.coverage_status == "complete" and coverage.processing_status == "complete"
        assert (coverage.collected_rows, coverage.silver_rows, coverage.quarantined_rows) == (6, 5, 1)
        topic = spark.read.parquet(str(path / "topic_windows")).first()
        assert topic.trend_score is None and topic.publisher_participation_rate is None
        replay = run(spark, inputs, snapshot, gold, mode="pit", active=True)
        assert replay["generation"] == result["generation"] and replay["reused"] and not replay["promoted"]
        proof = {
            "gold": result["generation"], "source_coverage": coverage.coverage_status,
            "eligible": corpus.eligible_document_count, "assigned": corpus.assigned_document_count,
            "unassigned": corpus.unassigned_document_count, "membership_rows": len(catalog.read(
                snapshot["topic_catalog_generation"])["members"]), "topic_input_documents": len(members),
            "artifact_verification_seconds": result["artifact_verification_seconds"],
            "publish_commit_seconds": result["publish_commit_seconds"],
            "elapsed_seconds_with_readback": (datetime.now(UTC) - started).total_seconds(),
            "tables": {name: {"rows": row["row_count"],
                              "parquet_files": sum(file.endswith(".parquet") for file in row["files"]),
                              "parquet_bytes": sum((path / name / file).stat().st_size for file in row["files"]
                                                   if file.endswith(".parquet"))}
                       for name, row in manifest["tables"].items()},
        }
        active_pointer = (directory / "current.json").read_bytes()
        backfill = read_capture(capture_inputs(inputs, profile, root / "captures", snapshot["analysis_as_of"]))
        try:
            generation_identity(backfill, "pit", False)
        except ValueError as error:
            assert "PIT evidence" in str(error)
        else:
            raise AssertionError("Later capture was admitted as prior PIT evidence")
        backfilled = run(spark, inputs, backfill, gold, mode="backfill")
        assert backfilled["generation"] != result["generation"]
        assert (directory / "current.json").read_bytes() == active_pointer
        proof["backfill"] = backfilled["generation"]
        on_revoked = None
        if verify_downstream is not None:
            on_revoked = verify_downstream(
                spark, inputs, gold, (result["generation"], snapshot, identity),
                (backfilled["generation"], backfill, generation_identity(backfill, "backfill", False)),
            )
        store.replace({"schema_version": 1, "policies": [{**rule, "revoked": True}]})
        if on_revoked is not None:
            on_revoked()
        assert publication.read_current(directory, lambda item: current_rights(inputs, item)) is None
        proof["revoked_read_blocked"] = True
        if search_rights:
            store.replace({"schema_version": 1, "policies": [rule]})
        print(json.dumps(proof, sort_keys=True), flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--explain", action="store_true")
    args = parser.parse_args()
    run_scenario(args.root.resolve(), explain=args.explain)
