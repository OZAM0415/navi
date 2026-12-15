"""Verify the existing synthetic S01 publication over real loopback Topic HTTP."""

import argparse
import json
import os
import platform
from dataclasses import asdict
from datetime import datetime
from importlib.util import find_spec
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter, sleep
from urllib.parse import urlencode

from ai.consumer import EmbeddingClient
from ai.contract import model_for
from ai.service import EmbeddingService, create_app as create_ai_app
from analysis.search_query import embed_query
from analysis.topic_serving_store import CORE_KEYS, INDUSTRY_KEYS, check_files, read_manifest
from api.app import Settings, create_app
from api.schemas import Page
from api.tests.http_runtime import event_openapi, request, running
from api.topic_schemas import TopicEnvelope, TopicOverview, TopicSearchResult
from api.topic_serving import TopicServingRepository
from benchmarks.topic_serving import actual as serving_metrics
from benchmarks.topic_serving import metrics
from tests.topic_serving_scenario import POLICY, SPACE, scenarios

TOPICS = "/api/v1/topics"
QUERY = "합성 산업 동향"
MOCK_TOKEN = "synthetic-topic-http-test"
ROOT = Path(__file__).resolve().parents[2]
UPSTREAM_FIELDS = ("topic_gold_generation", "topic_catalog_generation", "topic_input_generation", "silver_snapshot")
SERVING_FIELDS = ("serving_generation", "serving_publication")
INTERNAL_FIELDS = {
    "embedding_key", "embedding_space", "vector", "vector_sha256", "analysis_decision_id",
    "manifest_sha256", "proof_sha256", "input_capture", "rights_generation", "policy_id",
}


def public_fields(value) -> None:
    if isinstance(value, dict):
        assert INTERNAL_FIELDS.isdisjoint(value)
        for child in value.values():
            public_fields(child)
    elif isinstance(value, list):
        for child in value:
            public_fields(child)


def loopback(base: str, expect_event: bool) -> tuple[dict, dict[str, dict], dict]:
    examples = {}
    active = None

    def example(name: str, path: str, *, code: int = 200, error: str | None = None,
                body: dict | None = None) -> dict:
        status, response, headers = request(base, path, json_body=body)
        assert (status, headers["Cache-Control"]) == (code, "no-store"), (path, status, response)
        if status == 200:
            assert response["dataset"] == "mock" and not response["stale"]
            if active is not None:
                for key, value in active.items():
                    assert response[key] == value, (path, key)
            public_fields(response)
        else:
            assert response == {"error": {"code": error}}, (path, response)
        sent = {"method": "GET" if body is None else "POST", "path": path}
        if body is not None:
            sent["json"] = body
        examples[name] = {
            "request": sent, "response": {"status": status, "cache_control": headers["Cache-Control"], "json": response},
        }
        return response

    started = perf_counter()
    overview = example("list", TOPICS + "?limit=1")
    cold = {"list": (perf_counter() - started) * 1000}
    active = {key: overview[key] for key in (*SERVING_FIELDS, *UPSTREAM_FIELDS)}
    ref = {key: active[key] for key in SERVING_FIELDS if active[key] is not None}
    assert overview["features"] == {} and overview["data"]["total"] == 1
    topic, = overview["data"]["items"]
    detail = f"{TOPICS}/{topic['topic_id']}"
    assert topic["catalog_document_count"] == 3 and "title" not in topic

    first_followup = example("list_next", TOPICS + "?" + urlencode({**ref, "offset": 1, "limit": 1}))
    assert first_followup["data"]["items"] == [] and first_followup["data"]["total"] == 1
    selected = example("detail", detail + "?" + urlencode(ref))
    assert selected["data"]["topic_id"] == topic["topic_id"] and selected["features"]["industry"]["state"] == "ready"
    timeline = example("timeline", detail + "/timeline?source=mock")["data"]["items"]
    assert timeline and any(item["publisher_id"] is None for window in timeline for item in window["publishers"])
    documents = example("documents", detail + "/documents")["data"]["items"]
    assert len(documents) == 3 and documents == sorted(documents, key=lambda row: (row["source"], row["doc_id"], row["revision_id"]))
    assert all(set(row) == {"source", "doc_id", "revision_id", "title", "canonical_url"} for row in documents)
    articles = example("article_list", TOPICS + "/documents?limit=2")["data"]
    assert (articles["total"], articles["offset"], len(articles["items"])) == (5, 0, 2)
    events = example("events", detail + "/events")["data"]
    assert events["items"] == [] and events["event_links_status"] == "not_linked"

    started = perf_counter()
    industry = example("industries", detail + "/industries?max_hops=1&node_limit=2&edge_limit=5&path_limit=3")["data"]
    cold["industries"] = (perf_counter() - started) * 1000
    nodes = {node["industry_code"] for node in industry["nodes"]}
    edges = {edge["id"]: (edge["supplier_code"], edge["using_code"]) for edge in industry["edges"]}
    assert industry["status"]["mapping_status"] == "mapped" and industry["truncated"]
    assert industry["total_nodes"] > len(nodes) == 2 and len(edges) <= 5 and len(industry["paths"]) <= 3
    assert all(set(pair) <= nodes for pair in edges.values())
    for path in industry["paths"]:
        assert path["hop_count"] == 1
        assert [edges[edge_id] for edge_id in path["edge_ids"]] == list(pairwise(path["path_codes"]))

    started = perf_counter()
    query = {"query": QUERY, "target": "documents", "top_k": 2, "sources": ["mock"], "topic_id": topic["topic_id"]}
    latest = example("search_documents", TOPICS + "/search", body=query)
    cold["search_documents"] = (perf_counter() - started) * 1000
    assert set(latest["features"]) == {"search"} and latest["features"]["search"]["state"] == "ready"
    assert len(latest["data"]["matches"]) == 2
    assert all(hit["document"] in documents for hit in latest["data"]["matches"])
    match, = example("search_topics", TOPICS + "/search",
                     body={"query": QUERY, "target": "topics", "top_k": 1})["data"]["matches"]
    assert match["topic_id"] == topic["topic_id"]
    assert example("search_empty", TOPICS + "/search",
                   body={**query, "sources": ["absent-source"]})["data"]["matches"] == []
    example("unknown_topic", TOPICS + "/absent-topic", code=404, error="topic_not_found")
    other = "0" * 64 if ref["serving_generation"] != "0" * 64 else "1" * 64
    example("changed_snapshot", TOPICS + "?serving_generation=" + other, code=409, error="topic_snapshot_changed")
    example("missing_page_reference", TOPICS + "?offset=1", code=422, error="invalid_request")
    example("invalid_search_filter", TOPICS + "/search", body={**query, "industry_code": "A"},
            code=422, error="invalid_request")
    status, error, headers = request(base, TOPICS + "/search", json_body={"query": "x" * (32 * 1024)})
    assert (status, error, headers["Cache-Control"]) == (413, {"error": {"code": "search_body_too_large"}}, "no-store")

    assert request(base, "/health")[:2] == (200, {"status": "ok"})
    event_status, event, _ = request(base, "/api/v1/events?limit=1")
    assert event_status == (200 if expect_event else 503)
    if expect_event:
        assert event["dataset"] == "mock" and event["data"]["items"]
        event_status, result, _ = request(base, "/api/v1/search", json_body={
            "query": QUERY, "target": "documents", "sources": ["mock-b"], "top_k": 1,
        })
        assert event_status == 200 and result["data"]["matches"]
    status, spec, _ = request(base, "/openapi.json")
    assert status == 200
    event_openapi(spec)
    assert TOPICS + "/documents" in spec["paths"]
    return spec, examples, {name: round(elapsed, 3) for name, elapsed in cold.items()}


def exact_search(repository: TopicServingRepository, client: EmbeddingClient, examples: dict[str, dict]) -> None:
    view = repository.open_active()
    assert view is not None
    vector = embed_query(SPACE, client, QUERY)
    for name in ("search_documents", "search_topics"):
        captured = examples[name]
        search = captured["request"]["json"]
        part = view.search_part(SPACE, search["target"], vector, search["top_k"],
                                sources=frozenset(search.get("sources", ())) or None, topic_id=search.get("topic_id"))
        actual = view.finalize_response({"search": part})["parts"]["search"]
        response = captured["response"]["json"]
        assert all(response["features"]["search"][key] == actual[key] for key in ("generation", "publication"))
        returned = response["data"]["matches"]
        assert len(returned) == len(actual["matches"])
        for public, exact in zip(returned, actual["matches"], strict=True):
            assert (public["rank"], public["cosine_similarity"]) == (exact["rank"], exact["score"])
            if search["target"] == "documents":
                assert all(exact["reference"][key] == value for key, value in public["document"].items())
            else:
                assert public["topic_id"] == exact["reference"]["topic_id"]


def warm_metrics(base: str, examples: dict[str, dict], client: EmbeddingClient, repetitions: int) -> dict:
    def replay(name: str) -> dict:
        sent = examples[name]["request"]
        status, body, _ = request(base, sent["path"], json_body=sent.get("json"))
        assert status == 200 and body == examples[name]["response"]["json"]
        return body

    timings = {name: metrics(lambda: replay(name), repetitions) for name in ("list", "industries", "search_documents")}
    list_response = TopicEnvelope[Page[TopicOverview]].model_validate(examples["list"]["response"]["json"])
    search_response = TopicEnvelope[TopicSearchResult].model_validate(examples["search_documents"]["response"]["json"])
    return {
        "http_ms": timings,
        "mock_embedding_roundtrip_ms": metrics(lambda: embed_query(SPACE, client, QUERY), repetitions),
        "list_json_encode_ms": metrics(list_response.model_dump_json, repetitions),
        "search_json_encode_ms": metrics(search_response.model_dump_json, repetitions),
    }


def write_profile(fixture: Path, scenario: dict, temporary: Path) -> Path:
    space = temporary / "embedding-space.json"
    space.write_text(json.dumps(asdict(SPACE)), encoding="utf-8")
    profile = temporary / "topic-profile.json"
    profile.write_text(json.dumps({
        "serving_root": str(fixture / "serving-out"), "topic_gold_profile": scenario["gold"],
        "silver": str(fixture / "silver/v1/mock"), "collections": str(fixture / "collection"),
        "input": str(fixture / "topic-input"), "catalog": str(fixture / "catalog"),
        "rights": str(fixture / "rights.json"), "space": str(space), "policy": str(POLICY),
        "industry_profile": scenario["industry"], "industry_captures": str(fixture / "industry-captures"),
        "search_root": str(fixture / "search-out"), "search_snapshots": [scenario["snapshot"]],
    }), encoding="utf-8")
    return profile


def verify(fixture: Path, event_fixture: Path | None, repetitions: int) -> tuple[dict, dict, dict]:
    scenario, authority = next((row, authority) for row, authority in scenarios(fixture) if row["active"])
    repository = TopicServingRepository(fixture / "serving-out", authority)
    embeddings = EmbeddingService(model_for("mock"), MOCK_TOKEN)
    with TemporaryDirectory(prefix="nabi-topic-http-config-") as temp, running(create_ai_app(embeddings)) as origin:
        deadline = monotonic() + 5
        while request(origin, "/ready")[0] != 200:
            if monotonic() >= deadline:
                raise RuntimeError("Mock AI did not become ready")
            sleep(0.01)
        client = EmbeddingClient(origin, MOCK_TOKEN)
        settings = Settings(event_fixture / "serving" if event_fixture else fixture / "no-event-serving",
                            event_fixture / "index" if event_fixture else None, ai_origin=origin, ai_token=MOCK_TOKEN,
                            topic_profile=write_profile(fixture, scenario, Path(temp).resolve()))
        app = create_app(settings)
        with running(app) as base:
            spec, examples, cold = loopback(base, event_fixture is not None)
            active = examples["list"]["response"]["json"]
            parent, reference = authority.parent(scenario["generation"])
            assert all(active[key] == reference[key] for key in UPSTREAM_FIELDS)
            for key in ("analysis_as_of", "input_as_of"):
                assert datetime.fromisoformat(active[key]) == datetime.fromisoformat(reference[key])
            industry_ref, _ = authority.industry(scenario["generation"], parent)
            assert examples["industries"]["response"]["json"]["features"]["industry"]["generation"] == industry_ref["generation"]
            exact_search(repository, client, examples)
            warm = warm_metrics(base, examples, client, repetitions)

    folder, manifest = read_manifest(repository.root, active["serving_generation"], active["serving_publication"])
    assert datetime.fromisoformat(active["published_at"]) == datetime.fromisoformat(manifest["published_at"])
    warm["serving_core_checksums_ms"] = metrics(lambda: check_files(folder, manifest, CORE_KEYS), repetitions)
    warm["serving_industry_checksums_ms"] = metrics(lambda: check_files(folder, manifest, INDUSTRY_KEYS), repetitions)

    perf = {
        "fixture": {"topics": 1, "documents": 5, "topic_document_links": 3},
        "environment": {"system": platform.system(), "machine": platform.machine(),
                        "python": platform.python_version(), "uid": os.getuid(), "gid": os.getgid(),
                        "pyspark_available": find_spec("pyspark") is not None},
        "repetitions": repetitions,
        "first_http_ms": cold,
        "warm": warm,
        "s01_internal": serving_metrics(fixture, repetitions),
    }
    return spec, examples, perf


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True, help="existing synthetic S01 run at its captured path")
    parser.add_argument("--event-fixture", type=Path, help="existing synthetic Event run with serving and index directories")
    parser.add_argument("--output", type=Path, help="separate output directory for OpenAPI, examples and metrics")
    parser.add_argument("--repetitions", type=int, default=40)
    parser.add_argument("--linux-read-only", action="store_true")
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    fixture = args.fixture.resolve(strict=True)
    event_fixture = args.event_fixture.resolve(strict=True) if args.event_fixture else None
    if args.linux_read_only:
        assert platform.system() == "Linux" and platform.machine() == "aarch64"
        assert (os.getuid(), os.getgid()) == (10001, 10001) and find_spec("pyspark") is None
        paths = (Path("/"), ROOT, fixture) + ((event_fixture,) if event_fixture else ())
        assert all(os.statvfs(path).f_flag & os.ST_RDONLY for path in paths)
    spec, examples, perf = verify(fixture, event_fixture, args.repetitions)
    perf["environment"]["linux_read_only_verified"] = args.linux_read_only
    if args.output:
        args.output.mkdir(parents=True, exist_ok=True)
        for name, artifact in (("openapi", spec), ("http", examples), ("timing", perf)):
            (args.output / f"{name}.json").write_text(json.dumps(artifact, ensure_ascii=False, indent=2) + "\n",
                                                      encoding="utf-8")
    print(json.dumps(perf, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
