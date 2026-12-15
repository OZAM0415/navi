import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Event

import pytest

from ai.tests.http_peer import TOKEN, peer
from api.app import Settings, create_app
from api import serving
from api.serving import candidates
from api.tests.fixture import stage
from api.tests.http_runtime import await_ready_generation, event_openapi, request, running

API = "/api/v1"
SEARCH = f"{API}/search"


def application(root: Path, upstream=None, timeout=1, cors=()):
    return create_app(Settings(root / "serving", root / "index", 0.05, upstream, TOKEN if upstream else None, timeout, cors))


@pytest.fixture
def ready_api(tmp_path):
    generation = stage(tmp_path)
    with running(application(tmp_path)) as base:
        await_ready_generation(base, generation)
        yield base, generation


def test_health_and_data_not_yet_published(tmp_path):
    with running(application(tmp_path)) as base:
        assert request(base, "/health")[:2] == (200, {"status": "ok"})
        status, body, _ = request(base, "/ready")
        assert status == 503 and body["data_state"] == "unavailable" and body["active"] is None
        assert request(base, f"{API}/status")[1]["data_state"] == "unavailable"
        assert request(base, f"{API}/events")[:2] == (503, {"error": {"code": "serving_not_ready"}})


def test_published_empty_state_and_empty_index(tmp_path):
    generation = stage(tmp_path, empty=True)
    with running(application(tmp_path)) as base:
        await_ready_generation(base, generation, "empty")
        assert request(base, f"{API}/events")[1]["data"]["items"] == []
        assert request(base, SEARCH, json_body={"query": "합성"})[1]["data"]["matches"] == []


def test_partial_snapshot_keeps_event_queries_available(tmp_path):
    generation = stage(tmp_path, partial=True)
    with running(application(tmp_path)) as base:
        status = await_ready_generation(base, generation)
        assert not status["industry_available"] and status["search_state"] == "index_unavailable"
        assert request(base, f"{API}/events")[0] == 200
        assert request(base, f"{API}/industries")[:2] == (503, {"error": {"code": "industry_not_ready"}})
        assert request(base, SEARCH, json_body={"query": "합성"})[:2] == (503, {"error": {"code": "search_index_not_ready"}})


def test_interrupted_serving_publication_preserves_pointer(tmp_path):
    oldest = stage(tmp_path, partial=True)
    root = tmp_path / "serving"
    existing, identity = serving.open_generation(root, oldest)
    tables = {name: serving.rows(existing, name) for name in identity.tables}

    def interrupted():
        yield from serving.rows(existing, "documents")
        raise OSError("injected Serving writer interruption")

    tables["documents"] = interrupted()
    with pytest.raises(OSError, match="interruption"):
        serving.publish(root, replace(identity, analysis_as_of="2026-12-05T13:00:00.000000+00:00"), tables)
    assert serving.candidates(root) == (oldest,)
    with running(application(tmp_path)) as base:
        assert await_ready_generation(base, oldest)["loading_failed"] is False


def test_openapi_and_events_pagination(ready_api):
    base, generation = ready_api
    status, envelope, headers = request(base, f"{API}/events?limit=1&offset=1")
    assert status == 200 and headers["X-NABI-Serving-Generation"] == generation and envelope["dataset"] == "mock"
    assert envelope["data"]["items"][0]["event_id"] == "event-b" and envelope["data"]["total"] == 3
    spec = event_openapi(request(base, "/openapi.json")[1])
    assert "requestBody" in spec["paths"][SEARCH]["post"]
    assert spec["paths"][f"{API}/events"]["get"]["responses"]["422"]["content"]["application/json"]["schema"]["$ref"].endswith("ErrorBody")
    assert request(base, f"{API}/events?limit=101")[0] == 422


def test_events_detail_unknown_documents_and_sources(ready_api):
    base, _ = ready_api
    assert request(base, f"{API}/events/missing")[:2] == (404, {"error": {"code": "event_not_found"}})
    event = request(base, f"{API}/events/event-a")[1]["data"]
    assert event["title"].startswith("합성 사건 a") and event["weights"]["volume"] == 0.4
    docs = request(base, f"{API}/events/event-c/documents")[1]["data"]["items"]
    assert docs[0]["embedding_rights"] == "blocked_source_rights"
    assert docs[0]["source_record_id"] == "upstream-c" and docs[0]["bronze_sha256"] == "sha-c"
    sources = {row["source"]: row for row in request(base, f"{API}/sources")[1]["data"]}
    assert sources["policy-news"]["dataset"] == "real" and sources["policy-news"]["metadata_count"] == 125


def test_trends_filters_and_null_scores(ready_api):
    base, _ = ready_api
    score_order = request(base, f"{API}/trends")[1]["data"]["items"]
    assert [row["event_id"] for row in score_order] == ["event-b", "event-a", "event-c"]
    assert [row["latest_window"]["trend_score"] for row in score_order] == [40, None, None]
    filtered = request(base, f"{API}/events?status=active&source=mock-a&industry_code=A")[1]["data"]["items"]
    assert [row["event_id"] for row in filtered] == ["event-a"]


def test_timeline_window_and_timezone_validation(ready_api):
    base, _ = ready_api
    path = f"{API}/events/event-a/timeline"
    response = request(base, path + "?start=2026-12-05T10:00:00Z&end=2026-12-05T11:00:00Z")
    window, = response[1]["data"]["items"]
    assert window["baseline_status"] == "insufficient_baseline" and window["trend_score"] is None
    assert window["growth_score"] is None and window["sources"][0]["source"] == "mock-a"
    assert request(base, path + "?start=2026-12-05T10:00:00")[0] == 422
    assert request(base, path + "?start=2026-12-05T11:00:00Z")[1]["data"]["items"] == []


def test_graph_caps_edges_with_valid_endpoints_and_original_amount(ready_api):
    base, _ = ready_api
    data = request(base, f"{API}/events/event-a/industries?max_hops=1&edge_limit=1&node_limit=2")[1]["data"]
    assert data["truncated"] and (data["total_nodes"], data["total_edges"], data["total_paths"]) == (3, 2, 2)
    edge, = data["edges"]
    assert (edge["source"], edge["target"], edge["amount_million_krw"], edge["unit"], edge["cell"]) == ("A", "C01", -10, "million_KRW", "E7")
    assert {node["id"] for node in data["nodes"]} == {"A", "C01"}
    assert data["paths"][0]["hop_count"] == 1 and data["mappings"][0]["relevance_score"] == 0.91
    assert request(base, f"{API}/industries")[1]["data"]["total"] == 3


def test_search_calls_private_peer_and_filters_before_topk(tmp_path):
    stage(tmp_path)
    with peer() as (origin, calls), running(application(tmp_path, origin)) as base:
        status, payload, _ = request(base, SEARCH, json_body={"query": "합성 문장", "target": "events", "top_k": 1, "industry_code": "A"})
        assert status == 200 and payload["data"]["policy"] == "cosine_similarity"
        assert [row["event_id"] for row in payload["data"]["matches"]] == ["event-a"]
        assert request(base, SEARCH, json_body={"query": "합성", "sources": ["mock-b"], "top_k": 1})[1]["data"]["matches"][0]["document"]["doc_id"] == "doc-b"
        assert len(calls) == 2 and calls[0]["items"][0]["text"] == "합성 문장"
        ge = request(base, SEARCH, json_body={"query": "합성", "sources": ["not-present"]})
        assert ge[0] == 200 and ge[1]["data"]["matches"] == []


@pytest.mark.parametrize("fault", ["503", "timeout", "wrong-model"])
def test_ai_failure_only_degrades_search(tmp_path, fault):
    stage(tmp_path)
    settings = {"503": {"first_failure": 503}, "timeout": {"first_delay": 0.3},
                "wrong-model": {"model_revision": "invalid-revision"}}[fault]
    with peer(**settings) as (origin, calls), running(application(tmp_path, origin, 0.08)) as base:
        outcome = request(base, SEARCH, json_body={"query": "합성"})
        assert outcome[:2] == (503, {"error": {"code": "semantic_embedding_unavailable"}})
        assert len(calls) == 1
        assert request(base, f"{API}/events")[0] == request(base, f"{API}/trends")[0] == 200
        assert request(base, f"{API}/events/event-a/industries")[0] == 200 and request(base, "/ready")[0] == 200


@pytest.mark.parametrize("failure", ["generation", "truncated", "blocked"])
def test_previous_generation_retained_on_refresh_and_restart(tmp_path, failure, monkeypatch):
    original = stage(tmp_path)
    with running(application(tmp_path)) as base:
        if failure == "truncated":
            write_json = serving.atomic_json

            def corrupt_before_pointer(path, data, **options):
                if path.name == "current.json":
                    (path.parent / "generations" / data["current"] / "events.jsonl").write_text("")
                write_json(path, data, **options)

            monkeypatch.setattr(serving, "atomic_json", corrupt_before_pointer)
        stage(tmp_path, 2, bad_ref=failure == "generation", index_blocked=failure == "blocked")
        readiness = await_ready_generation(base, original, "previous")
        assert readiness["loading_failed"] and request(base, f"{API}/events/event-a")[1]["stale"]
    with running(application(tmp_path)) as restarted:
        await_ready_generation(restarted, original, "previous")
        assert request(restarted, f"{API}/status")[1]["active"]["serving_generation"] == original


def test_inflight_search_pins_generation_across_publication(tmp_path):
    original = stage(tmp_path)
    gate = Event()
    with peer(first_gate=gate) as (origin, calls), running(application(tmp_path, origin, 4)) as base:
        with ThreadPoolExecutor(max_workers=1) as worker:
            search = worker.submit(request, base, SEARCH, json_body={"query": "합성", "event_id": "event-a"})
            try:
                deadline = time.monotonic() + 2
                while not calls and time.monotonic() < deadline:
                    time.sleep(0.01)
                assert calls
                replacement = stage(tmp_path, 2)
                await_ready_generation(base, replacement)
                assert request(base, f"{API}/events/event-a")[1]["data"]["title"].endswith("/ 2")
            finally:
                gate.set()
            code, payload, headers = search.result(timeout=3)
            assert code == 200 and headers["X-NABI-Serving-Generation"] == original
            assert payload["serving_generation"] == original and payload["data"]["matches"][0]["event_title"].endswith("/ 1")


def test_body_limit_and_cors(tmp_path):
    stage(tmp_path)
    with running(application(tmp_path, cors=("http://127.0.0.1:5173",))) as base:
        assert request(base, SEARCH, json_body={"query": " "})[0] == 422
        big = request(base, SEARCH, payload=json.dumps({"query": "a" * 33000}).encode(), headers={"Content-Type": "application/json"})
        assert big[:2] == (413, {"error": {"code": "search_body_too_large"}})
        valid = request(base, f"{API}/events", headers={"Origin": "http://127.0.0.1:5173"})
        denied = request(base, f"{API}/events", headers={"Origin": "http://127.0.0.1:9999"})
        assert valid[2]["Access-Control-Allow-Origin"] == "http://127.0.0.1:5173"
        assert denied[2]["Access-Control-Allow-Origin"] is None
        assert len(candidates(tmp_path / "serving")) == 1
