"""Run the real-profile pipeline on synthetic Bronze and a local fixture encoder."""

import argparse
import json
import math
import subprocess
import sys
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic, sleep

from pyspark.sql import SparkSession

from ai.consumer import EmbeddingClient, PendingConsumer
from ai.contract import DIMENSION, model_for
from ai.service import EmbeddingService, create_app as create_ai_app
from analysis.industry import load_trade_table
from analysis.topic_catalog import TopicCatalog
from analysis.topic_serving_inputs import Authority, IndustryLocation, SearchLocation
from analysis.topic_singletons import TopicSingletonStore
from analysis.topics import load_policy
from api.app import Settings, create_app
from api.tests.http_runtime import request, running
from api.topic_serving import TopicServingRepository
from collectors.nabi_collector.models import BronzeRecord, SourceRecord
from collectors.nabi_collector.storage import CollectionStorage
from jobs.batch import topic_gold, topic_industry_embeddings, topic_industry_gold, topic_search, topic_search_snapshot, topic_serving, topic_singletons
from jobs.batch.topic_catalog import run_batch
from jobs.batch.topic_gold_inputs import Inputs, capture_inputs, read_capture
from jobs.batch.topic_input import TopicInputs, eligible_members, spark_rows
from jobs.batch.topic_search_inputs import Scope, profile_capture
from jobs.embedding_pending import read_items
from jobs.silver_snapshot import select_silver
from tests.test_d01_preview_publication import profile_fixture
from tests.test_real_preview_gold import POLICY, SPACE


def scenario(root: Path, workbook: Path | None = None) -> dict:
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
    source = TopicInputs(root / "input", None, SPACE)
    catalog = TopicCatalog(root / "catalog", SPACE, POLICY)
    inputs = Inputs(silver, collection, source, catalog)
    state = root / "embeddings"
    settings = {
        "scoring": {
            "time_basis": "collected_at", "sources": ["policy-news"], "window_seconds": 86400,
            "report_windows": 1, "baseline_windows": 28, "min_baseline_windows": 28,
            "min_baseline_documents": 1, "persistence_windows": 1,
            "allowed_lateness_seconds": 0, "volume_cap": 100, "growth_prior": 4,
        },
        "collections": {"policy-news": {"scope": "synthetic-preview", "mode": "live"}},
    }

    spark = SparkSession.builder.appName("nabi-source-scope-fixture").getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        cutoff = datetime.now(UTC).isoformat()
        batches, reference = select_silver(silver, cutoff)
        revisions = spark.read.parquet(*(str(batch / "documents") for batch in batches)).select(
            "doc_id", "revision_id", "source_record_id",
        ).orderBy("source_record_id").collect()
        assert len(revisions) == 3
        vectors = [[math.cos(math.radians(angle)), math.sin(math.radians(angle)), *([0.0] * (DIMENSION - 2))]
                   for angle in (0, 5, 10)]
        by_title = {f"합성 정책 표본 {index}": vector for index, vector in enumerate(vectors)}
        query = "합성 테스트"
        by_title[query] = vectors[0]
        profile_texts = assets = industry_capture = None
        if workbook is not None:
            table, profile_texts = profile_fixture(load_trade_table(workbook))
            for item in profile_texts["profiles"]:
                by_title[item["description"]] = item.pop("vector")
                item.pop("inference")
            industry_settings = root / "industry-settings.json"
            industry_settings.write_text(json.dumps({"candidate_min_score": 0.8, "evidence_min_score": 0.79,
                                                     "max_candidates": 3, "max_hops": 2}))
        model = model_for("cuda")
        token = "synthetic-real-documents"
        profile_token = "synthetic-real-profiles"
        query_token = "synthetic-real-query"
        service = EmbeddingService(model, "synthetic-mock", real_document_token=token, real_profile_token=profile_token,
                                   loader=lambda _: lambda titles: [by_title[title] for title in titles])
        with running(create_ai_app(service)) as origin:
            deadline = monotonic() + 6
            while request(origin, "/ready")[0] != 200:
                assert monotonic() < deadline, "Synthetic encoder did not become ready"
                sleep(0.05)
            consumer = PendingConsumer(state, model, EmbeddingClient(origin, token), dataset="real")
            queue = {}
            first_delivery = consumer.run(read_items(spark, silver, model, queue), with_receipt=True)
            assert queue["queue_candidates"] == first_delivery["embedded"] == 3
            second_delivery = consumer.run(read_items(spark, silver, model, {}), with_receipt=True)
            assert second_delivery["already_embedded"] == 3 and "embedded" not in second_delivery
            assert first_delivery["embedding_state_ref"] == second_delivery["embedding_state_ref"]
            if profile_texts is not None:
                bundle = root / "profiles.json"
                result = topic_industry_embeddings.build(
                    profile_texts, table, SPACE, EmbeddingClient(origin, profile_token), bundle,
                )
                assert result["profile_count"] == 33
                assets = topic_industry_gold.load_assets(workbook, bundle, industry_settings, SPACE)
                industry_capture = topic_industry_gold.capture_assets(root / "industry-captures", assets, SPACE)
        selected = spark_rows(spark, batches, silver, state, SPACE, cutoff, 1000)
        members, pinned_vectors = eligible_members(selected, SPACE, source.scope, datetime.now(UTC))
        assert len(members) == 3
        assert all("decisions" not in row and row["scope_generation"] == source.scope.generation for row in members)
        source.publish(reference, cutoff, source.scope, members, pinned_vectors)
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
        assert capture["source_scope"] == source.scope.record() and "rights" not in capture
        gold_root = root / "gold"
        gold = topic_gold.run(spark, inputs, capture, gold_root, mode="pit", active=True)
        gold_identity = topic_gold.generation_identity(capture, "pit", True)
        gold_profile = topic_gold.output_profile(gold_root, gold_identity, True)
        generation = gold["generation"]
        generation_path = gold_profile / "generations" / generation
        trend = spark.read.parquet(str(generation_path / "topic_windows")).first()
        assert trend.trend_score is None and trend.baseline_status == "observation_only"

        industry_location = industry_generation = None
        if assets is not None:
            industry_root = root / "industry"
            industry_result = topic_industry_gold.run(
                spark, inputs, assets, industry_capture, gold_profile, generation, industry_root, mode="pit", active=True,
            )
            industry_identity = topic_industry_gold.generation_identity_for(
                gold_identity, generation, topic_industry_gold.read_asset_capture(industry_capture, assets, SPACE), True,
            )
            industry_location = IndustryLocation(
                topic_industry_gold.output_profile(industry_root, industry_identity), industry_capture.parent,
            )
            industry_generation = industry_result["generation"]
        scope = Scope(inputs, gold_profile, generation, "pit", True)
        snapshot = root / "snapshots" / "synthetic"
        search_root = root / "search"
        topic_search_snapshot.export(spark, scope, search_settings, snapshot)
        search = topic_search.build(scope, snapshot, search_root)
        authority = Authority(inputs, gold_profile, "pit", True, industry_location, SearchLocation(search_root, (snapshot,)))
        serving_root = root / "serving"
        serving = topic_serving.publish_read_model(
            spark, authority, serving_root, generation, industry_generation=industry_generation,
            search_publication=search["publication"],
        )
        assert serving["features"] == {"industry": "ready" if assets else "unavailable", "search": "ready"}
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
        profile = {
            "serving_root": str(serving_root), "topic_gold_profile": str(gold_profile), "silver": str(silver),
            "collections": str(collection), "input": str(root / "input"), "catalog": str(root / "catalog"),
            "space": str(space_path), "policy": str(policy_path),
            "search_root": str(search_root), "search_snapshots": [str(snapshot)],
        }
        if industry_location is not None:
            profile.update(industry_profile=str(industry_location.profile), industry_captures=str(industry_location.captures))
        (root / "topic-profile.json").write_text(json.dumps(profile))
        (root / "topic-candidate-profile.json").write_text(json.dumps({
            field: profile[field] for field in ("input", "silver", "space")
        }))
        singleton = topic_singletons.run_batch(spark, TopicSingletonStore(root / "revision", source, silver))
        assert singleton["topics"] == 3
        queries = EmbeddingService(model, "synthetic-mock", real_query_token=query_token,
                                   loader=lambda _: lambda titles: [by_title[title] for title in titles])
        with running(create_ai_app(queries)) as query_origin:
            deadline = monotonic() + 6
            while request(query_origin, "/ready")[0] != 200:
                assert monotonic() < deadline
                sleep(0.05)
            with running(create_app(Settings(root / "event", topic_real_root=root,
                                             real_query_origin=query_origin, real_query_token=query_token))) as base:
                verify_http(base, serving, query, industry_location is not None, revisions)
        assert not list(root.rglob("*rights*.json"))
        return {"topic_count": 1, "singleton_topic_count": singleton["topics"],
                "eligible_documents": len(members), "search_hits": len(matches),
                "embedded": first_delivery["embedded"], "reused_embeddings": second_delivery["already_embedded"],
                "industry": serving["features"]["industry"], "baseline": trend.baseline_status, "http": 200,
                "scope": "policy-news"}
    finally:
        spark.stop()


def verify_http(base, serving, query, industry_ready, revisions):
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
    assert {row["canonical_url"] for row in documents["data"]["items"]} == {
        f"https://www.korea.kr/{row.source_record_id}" for row in revisions
    }
    assert request(base, f"{topic}?serving_generation={'f' * 64}")[0] == 409
    status, graph, _ = request(base, topic + "/industries")
    assert status == (200 if industry_ready else 503)
    if industry_ready:
        assert graph["data"]["nodes"] and graph["data"]["edges"]
    status, results, _ = request(base, "/api/v1/topics/search", json_body={"query": query, "target": "documents"})
    assert status == 200 and len(results["data"]["matches"]) == 3
    status, singleton, _ = request(base, "/api/v2/topics")
    assert status == 200 and singleton["data"]["total"] == 3


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--workbook", type=Path)
    args = parser.parse_args()
    args.root.mkdir(mode=0o700, parents=True, exist_ok=False)
    print(json.dumps(scenario(args.root.resolve(), args.workbook)))
