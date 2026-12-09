"""Run the real-profile pipeline on synthetic Bronze and an injected test vector."""

import argparse
import json
import math
import subprocess
import sys
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pyspark.sql import SparkSession

from ai.contract import DIMENSION, embedding_key, model_for
from analysis.source_rights import RightsStore
from analysis.topic_catalog import TopicCatalog
from analysis.topic_serving_inputs import Authority, SearchLocation
from analysis.topics import load_policy
from api.real_preview import create_real_preview_app
from api.tests.http_runtime import request, running
from api.topic_serving import TopicServingRepository
from collectors.nabi_collector.models import BronzeRecord, SourceRecord
from collectors.nabi_collector.storage import CollectionStorage
from jobs.batch import topic_gold, topic_search, topic_search_snapshot, topic_serving
from jobs.batch.topic_catalog import run_batch
from jobs.batch.topic_gold_inputs import Inputs, capture_inputs, read_capture
from jobs.batch.topic_input import TopicInputs, eligible_members, spark_rows
from jobs.batch.topic_search_inputs import Scope, profile_capture
from jobs.silver_snapshot import select_silver
from tests.test_real_preview_gold import POLICY, SPACE


def scenario(root: Path) -> dict:
    collection = root / "collections"
    observed = datetime.now(UTC) - timedelta(days=1)
    store = CollectionStorage(collection, "policy-news", "synthetic-preview")
    records = []
    for index in range(3):
        record_id = f"fixture-{index}"
        row = SourceRecord("news", {
            "NewsItemId": record_id, "KoglType": "1", "provider": "대한민국 정책브리핑",
            "OriginalUrl": f"https://www.korea.kr/{record_id}", "Title": f"합성 정책 표본 {index}",
        }, record_id)
        records.append(BronzeRecord.from_source(
            row, source=store.source, collection_id=store.collection_id, collected_at=observed,
        ))
    store.publish_records(observed.date(), records)
    silver_root = root / "silver"
    subprocess.run([
        sys.executable, "-B", "-m", "jobs.streaming.bronze_to_silver",
        "--bronze-root", str(collection / "bronze/v1"), "--silver-root", str(silver_root),
        "--checkpoint-root", str(root / "checkpoint"), "--dataset", "real", "--available-now",
    ], check=True)

    silver = silver_root / "v1/real"
    rights_store = RightsStore(root / "rights.json")
    rights = rights_store.replace({"schema_version": 1, "policies": [{
        "dataset": "real", "source": "policy-news", "policy_id": "synthetic-preview",
        "evidence_ref": "fixture:preview", "effective_from": (observed - timedelta(days=1)).isoformat(),
        "expires_at": None, "permissions": {
            "persist_vector": ["vector"], "analyze": ["vector", "collected_at", "origin_ref"],
            "index_search": ["vector"], "persist_metadata": ["title"], "display_evidence": ["title"],
        },
    }]})
    source = TopicInputs(root / "input", rights_store, SPACE)
    catalog = TopicCatalog(root / "catalog", SPACE, POLICY)
    inputs = Inputs(silver, collection, source, catalog)
    state = root / "embeddings"
    completed = state / "v1/real/cuda"
    settings = {
        "scoring": {
            "time_basis": "collected_at", "sources": ["policy-news"], "window_seconds": 86400,
            "report_windows": 1, "baseline_windows": 28, "min_baseline_windows": 28,
            "min_baseline_documents": 1, "persistence_windows": 1,
            "allowed_lateness_seconds": 0, "volume_cap": 100, "growth_prior": 4,
        },
        "collections": {"policy-news": {"scope": "synthetic-preview", "mode": "live"}},
    }

    spark = SparkSession.builder.appName("nabi-d01-preview-fixture").getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        cutoff = datetime.now(UTC).isoformat()
        batches, reference = select_silver(silver, cutoff)
        revisions = spark.read.parquet(*(str(batch / "documents") for batch in batches)).select(
            "doc_id", "revision_id", "source_record_id",
        ).orderBy("source_record_id").collect()
        assert len(revisions) == 3
        vectors = []
        for row, angle in zip(revisions, (0, 5, 10), strict=True):
            key = embedding_key(model_for("cuda"), "real", row.doc_id, row.revision_id)
            vector = [math.cos(math.radians(angle)), math.sin(math.radians(angle)), *([0.0] * (DIMENSION - 2))]
            path = completed / key[:2] / f"{key}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({
                **asdict(SPACE), "doc_id": row.doc_id, "revision_id": row.revision_id,
                "status": "embedded", "source": "policy-news", "embedding_key": key, "vector": vector,
            }))
            vectors.append(vector)
        selected = spark_rows(spark, batches, silver, state, SPACE, cutoff, 1000)
        members, pinned_vectors = eligible_members(selected, SPACE, rights, datetime.now(UTC))
        assert len(members) == 3
        source.publish(reference, cutoff, rights, members, pinned_vectors)
        first = run_batch(source, catalog, unit="synthetic-no-corroboration", spark=spark)
        assert first["topics"] == 0 and first["pending"] == 3
        assert catalog.pointers()["current"] == first["generation"]

        evidence = [{
            "source": "policy-news", "doc_id": row.doc_id, "revision_id": row.revision_id,
            "origin_ref": f"fixture:{row.source_record_id}",
        } for row in revisions]
        discovered = run_batch(source, catalog, unit="synthetic-corroboration", corroboration=evidence, spark=spark)
        assert discovered["topics"] == 1 and discovered["members"] == 3

        search_settings = profile_capture(root / "search-settings")
        capture = read_capture(capture_inputs(inputs, settings, root / "captures"))
        assert capture["dataset"] == "real" and capture["coverage"] == []
        gold_root = root / "gold"
        gold = topic_gold.run(spark, inputs, capture, gold_root, mode="pit", active=True)
        gold_identity = topic_gold.generation_identity(capture, "pit", True)
        gold_profile = topic_gold.output_profile(gold_root, gold_identity, True)
        generation = gold["generation"]
        generation_path = gold_profile / "generations" / generation
        trend = spark.read.parquet(str(generation_path / "topic_windows")).first()
        assert trend.trend_score is None and trend.baseline_status == "observation_only"

        scope = Scope(inputs, gold_profile, generation, "pit", True)
        snapshot = root / "snapshots" / "synthetic"
        search_root = root / "search"
        topic_search_snapshot.export(spark, scope, search_settings, snapshot)
        search = topic_search.build(scope, snapshot, search_root)
        authority = Authority(inputs, gold_profile, "pit", True, search_location=SearchLocation(search_root, (snapshot,)))
        serving_root = root / "serving"
        serving = topic_serving.publish_read_model(
            spark, authority, serving_root, generation, search_publication=search["publication"],
        )
        assert serving["features"] == {"industry": "unavailable", "search": "ready"}
        repository = TopicServingRepository(serving_root, authority)
        view = repository.open_exact(serving["generation"], publication=serving["publication"])
        assert view is not None
        matches = view.search(SPACE, "documents", vectors[0], 3)["matches"]
        assert [row["reference"]["doc_id"] for row in matches] == [row.doc_id for row in revisions]
        assert matches[0]["reference"]["title"] == "합성 정책 표본 0"

        policy_path = root / "policy.json"
        policy_path.write_bytes(Path("analysis/topic_policy.synthetic.json").read_bytes())
        assert load_policy(policy_path) == POLICY
        space_path = root / "space.json"
        space_path.write_text(json.dumps(asdict(SPACE)))
        (root / "topic-profile.json").write_text(json.dumps({
            "serving_root": str(serving_root), "topic_gold_profile": str(gold_profile), "silver": str(silver),
            "collections": str(collection), "input": str(root / "input"), "catalog": str(root / "catalog"),
            "rights": str(rights_store.path), "space": str(space_path), "policy": str(policy_path),
            "search_root": str(search_root), "search_snapshots": [str(snapshot)],
        }))
        with running(create_real_preview_app(root)) as base:
            status, payload, headers = request(base, "/api/v1/topics")
            assert status == 200 and headers["cache-control"] == "no-store", payload
            assert payload["dataset"] == "real" and payload["serving_publication"] == serving["publication"]
            items = payload["data"]["items"]
            assert len(items) == 1
            topic = f"/api/v1/topics/{items[0]['topic_id']}"
            reference = f"serving_generation={serving['generation']}&serving_publication={serving['publication']}"
            status, timeline, _ = request(base, f"{topic}/timeline?{reference}")
            assert status == 200 and timeline["data"]["items"][0]["trend_score"] is None
            status, documents, _ = request(base, f"{topic}/documents?{reference}")
            assert status == 200 and len(documents["data"]["items"]) == 3
            assert all(row["canonical_url"] is None for row in documents["data"]["items"])
            assert request(base, f"{topic}?serving_generation={'f' * 64}")[0] == 409
            assert request(base, topic + "/industries")[0] == 503
            assert request(base, "/api/v1/topics/search", json_body={"query": "합성 테스트"})[0] == 503
            initial_policy, = rights.policies
            narrower = {**initial_policy["permissions"], "analyze": ["vector", "collected_at"]}
            rights_store.replace({"schema_version": 1, "policies": [{**initial_policy, "permissions": narrower}]})
            try:
                assert request(base, "/api/v1/topics")[0] == 503
                assert repository.open_exact(serving["generation"], publication=serving["publication"]) is None
                assert topic_search.open_search(scope, search_root, publication=search["publication"]) is None
            finally:
                rights_store.replace({"schema_version": 1, "policies": [initial_policy]})
        return {"topic_count": 1, "eligible_documents": len(members), "search_hits": len(matches),
                "industry": "unavailable", "baseline": trend.baseline_status, "http": 200,
                "origin_revocation": "blocked"}
    finally:
        spark.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    args.root.mkdir(mode=0o700, parents=True, exist_ok=False)
    print(json.dumps(scenario(args.root.resolve())))
