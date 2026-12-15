import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Condition, Event, Lock

import pytest

from ai.consumer import DeliveryError, EmbeddingClient
from ai.contract import vector_norm
from ai.model import mock_encode
from ai.service import EmbeddingService
from ai.tests.http_peer import TOKEN, peer
from analysis.events import digest
from analysis.search_query import SemanticUnavailable
from analysis.topic_search import DocumentRef, TopicRef, build_indexes
from api import topic_serving
from api.app import MAX_SEARCH_BYTES, Settings, create_app
from api.tests.fixture import stage
from api.tests.http_runtime import request, running
from api.tests.topic_fixture import DOC_B, PERMISSIONS, SPACE, display_rights, topic_fixture

QUERY = "합성 반도체 동향"
TOPICS = "/api/v1/topics"
TOPIC_SEARCH = f"{TOPICS}/search"
EVENT_SEARCH = "/api/v1/search"
SEARCH_GENERATION = digest("topic-search-test")
SEARCH_REFERENCE = {"generation": SEARCH_GENERATION, "publication": f"{SEARCH_GENERATION}-1234abcd"}


def query_vector():
    encoded, = mock_encode([QUERY])
    norm = vector_norm(encoded)
    return [value / norm for value in encoded]


def test_embed_query_matches_internal_mock_embedding_contract():
    from analysis.search_query import embed_query

    with peer() as (origin, calls):
        result = embed_query(SPACE, EmbeddingClient(origin, TOKEN), QUERY)
    assert result == query_vector()
    assert len(calls) == 1 and calls[0]["items"][0]["text"] == QUERY
    assert all(calls[0][key] == getattr(SPACE, key)
               for key in ("dataset", "model_id", "model_revision", "preprocessing_version"))


@pytest.mark.parametrize("values", [
    {"dimension": 768}, {"model_revision": "different"}, {"preprocessing_version": "different"},
    {"inference_mode": "fixture"},
])
def test_embed_query_rejects_incompatible_pinned_space_before_transport(values):
    from analysis.search_query import embed_query

    with pytest.raises(SemanticUnavailable, match="semantic_search_space_unavailable"):
        embed_query(replace(SPACE, **values), None, QUERY)


@pytest.fixture
def searchable(tmp_path, monkeypatch):
    """Use real FAISS ranking behind a controlled S01 artifact authority."""
    root = tmp_path / "topic"
    root.mkdir(mode=0o700)
    fixture = topic_fixture(root, search_reference=SEARCH_REFERENCE)
    query = query_vector()
    opposite = [-value for value in query]
    fields = ("dataset", "source", "doc_id", "revision_id", "embedding_key", "vector_sha256")
    doc_a, doc_b, doc_c = [DocumentRef(**{key: row[key] for key in fields}) for row in fixture.rows["documents"]]
    links = [tuple(row[key] for key in ("topic_id", "dataset", "source", "doc_id", "revision_id"))
             for row in fixture.rows["topic_documents"]]
    indexes = build_indexes(SPACE, [(TopicRef("topic-a"), query), (TopicRef("topic-b"), query)],
                            [(doc_a, query), (doc_b, opposite), (doc_c, query)], links)
    monkeypatch.setattr(topic_serving.LoadedGeneration, "indexes", lambda *_: indexes)
    monkeypatch.setattr(topic_serving, "validate_search_rights", lambda *_: None)
    return fixture


def application(root, repository, origin=None, *, token=TOKEN, timeout=1.0):
    settings = Settings(root / "serving", root / "index", 0.05, origin, token if origin else None, timeout)
    return create_app(settings, topic_repository=repository)


def search(base, **values):
    status, body, headers = request(base, TOPIC_SEARCH, json_body={"query": QUERY, **values})
    assert headers["Cache-Control"] == "no-store"
    return status, body


def test_search_preserves_exact_rank_score_and_intersects_filters_before_top_k(tmp_path, searchable):
    pinned = searchable.repository.open_active()
    cases = [
        ({"top_k": 3}, ["doc-a", "doc-c", "doc-b"]),
        ({"top_k": 1, "sources": ["mock-b"]}, ["doc-c"]),
        ({"top_k": 1, "sources": ["mock-b"], "topic_id": "topic-a"}, ["doc-b"]),
        ({"top_k": 1, "topic_id": "missing"}, []),
        ({"top_k": 1, "sources": ["none"]}, []),
        ({"top_k": 1, "sources": []}, ["doc-a"]),
    ]
    with peer() as (origin, calls), running(application(tmp_path, searchable.repository, origin)) as base:
        for filters, ids in cases:
            expected = pinned.search(
                SPACE, "documents", query_vector(), filters["top_k"],
                sources=frozenset(filters["sources"]) if filters.get("sources") else None,
                topic_id=filters.get("topic_id"),
            )["matches"]
            code, body = search(base, **filters)
            assert code == 200
            assert body["serving_generation"] == searchable.generation
            assert body["serving_publication"] == searchable.publication
            assert body["features"] == {"search": {"state": "ready", **SEARCH_REFERENCE}}
            assert body["data"]["target"] == "documents" and body["data"]["policy"] == "cosine_similarity"
            matches = body["data"]["matches"]
            assert [row["document"]["doc_id"] for row in matches] == ids
            for actual, hit in zip(matches, expected, strict=True):
                document = hit["reference"]
                assert actual == {"rank": hit["rank"], "cosine_similarity": hit["score"], "document": {
                    key: document[key] for key in ("source", "doc_id", "revision_id", "title", "canonical_url")
                }}
        code, body = search(base, target="topics", top_k=1)
        assert code == 200
        hit, = pinned.search(SPACE, "topics", query_vector(), 1)["matches"]
        assert body["data"] == {"target": "topics", "policy": "cosine_similarity", "matches": [
            {"rank": hit["rank"], "cosine_similarity": hit["score"], "topic_id": "topic-a"}
        ]}
        assert len(calls) == len(cases) + 1


def test_search_enforces_request_limits_and_exact_reference_before_embedding(tmp_path, searchable):
    with peer() as (origin, calls), running(application(tmp_path, searchable.repository, origin)) as base:
        for payload in ({"industry_code": "A"}, {"target": "topics", "sources": []},
                        {"target": "topics", "topic_id": "topic-a"}, {"top_k": True}, {"top_k": 51},
                        {"sources": ["mock-a"] * 11}, {"query": "a" * 2001},
                        {"serving_publication": searchable.publication}, {"serving_generation": "bad"}):
            assert search(base, **payload) == (422, {"error": {"code": "invalid_request"}})
        assert search(base, serving_generation=searchable.generation) == (
            409, {"error": {"code": "topic_snapshot_changed"}},
        )
        code, body, headers = request(base, TOPIC_SEARCH, payload=json.dumps({"query": "a" * MAX_SEARCH_BYTES}).encode(),
                                      headers={"Content-Type": "application/json"})
        assert (code, body, headers["Cache-Control"]) == (413, {"error": {"code": "search_body_too_large"}}, "no-store")
        assert calls == []
        assert search(base, query="a " * 511) == (422, {"error": {"code": "invalid_search_query"}})
        assert len(calls) == 1
        assert search(base, serving_generation=searchable.generation,
                      serving_publication=searchable.publication)[0] == 200


@pytest.mark.parametrize("fault", ["unconfigured", "unauthorized", "unavailable", "timeout", "model_mismatch"])
def test_embedding_failure_has_one_attempt_and_leaves_topic_reads_available(tmp_path, searchable, fault):
    peer_settings = {
        "unavailable": {"first_failure": 503}, "timeout": {"first_delay": 0.4},
        "model_mismatch": {"model_revision": "wrong-model"},
    }.get(fault, {})
    with peer(**peer_settings) as (origin, calls), running(application(
        tmp_path, searchable.repository, None if fault == "unconfigured" else origin,
        token="wrong-token" if fault == "unauthorized" else TOKEN, timeout=0.1 if fault == "timeout" else 1.0,
    )) as base:
        assert search(base) == (503, {"error": {"code": "embedding_unavailable"}})
        assert len(calls) == (0 if fault in {"unauthorized", "unconfigured"} else 1)
        assert request(base, TOPICS)[0] == request(base, f"{TOPICS}/topic-a/industries")[0] == 200


@pytest.mark.parametrize(("coordinates", "eligible"), [
    pytest.param((0.99999001,), False, id="below_float32_tolerance"),
    pytest.param((0.99999004,), True, id="inside_lower_float32_tolerance"),
    pytest.param((1.00000544, 0.003), True, id="inside_upper_float32_tolerance"),
    pytest.param((1.00000996,), False, id="above_float32_tolerance"),
])
def test_topic_embedding_is_validated_after_float32_conversion(tmp_path, searchable, monkeypatch,
                                                              coordinates, eligible):
    stage(tmp_path)
    vector = list(coordinates) + [0.0] * (SPACE.dimension - len(coordinates))
    embed = EmbeddingService.embed
    boundary_attempts = iter([vector] * (1 if eligible else 4))

    async def embed_with_boundary(service, body):
        response = await embed(service, body)
        replacement = next(boundary_attempts, None)
        if replacement is not None:
            response["results"][0]["vector"] = replacement
        return response

    monkeypatch.setattr(EmbeddingService, "embed", embed_with_boundary)
    with peer() as (origin, calls), running(application(tmp_path, searchable.repository, origin)) as base:
        if eligible:
            code, boundary = search(base, top_k=3)
            assert code == 200
            view = searchable.repository.open_active()
            expected = view.search(SPACE, "documents", vector, 3)["matches"]
            assert [(hit["rank"], hit["document"]["doc_id"], hit["cosine_similarity"])
                    for hit in boundary["data"]["matches"]] == [
                        (hit["rank"], hit["reference"]["doc_id"], hit["score"]) for hit in expected
                    ]
            assert len(calls) == 1
        else:
            # A leaked slot on each failure would exhaust all slots before the next success.
            for _ in range(4):
                assert search(base) == (503, {"error": {"code": "embedding_unavailable"}})
            assert len(calls) == 4
        assert request(base, TOPICS)[0] == request(base, "/api/v1/events")[0] == 200
        assert search(base, top_k=1)[0] == 200
        assert request(base, EVENT_SEARCH, json_body={"query": QUERY})[0] == 200


def test_search_preserves_unexpected_error_after_valid_embedding(tmp_path, searchable, monkeypatch):
    original = topic_serving.TopicServingView.search_part

    def unexpected(*_args, **_kwargs):
        raise ValueError("Synthetic internal error after query embedding")

    monkeypatch.setattr(topic_serving.TopicServingView, "search_part", unexpected)
    with peer() as (origin, calls), running(application(tmp_path, searchable.repository, origin)) as base:
        assert search(base) == (500, {"error": {"code": "internal_error"}})
        assert len(calls) == 1
        monkeypatch.setattr(topic_serving.TopicServingView, "search_part", original)
        assert search(base)[0] == request(base, TOPICS)[0] == 200


@pytest.mark.parametrize("failure", ["search", "common"])
def test_search_precheck_does_not_embed_when_required_inputs_are_ineligible(tmp_path, searchable, failure):
    setattr(searchable.authority, f"{failure}_available", False)
    expected = "search_index_not_ready" if failure == "search" else "topic_serving_not_ready"
    with peer() as (origin, calls), running(application(tmp_path, searchable.repository, origin)) as base:
        assert search(base) == (503, {"error": {"code": expected}})
        assert calls == []
        expected_read = 200 if failure == "search" else 503
        assert request(base, f"{TOPICS}/topic-a")[0] == expected_read


@pytest.mark.parametrize("changed", ["display", "search", "common"])
def test_search_finalizes_capture_against_current_rights(tmp_path, searchable, monkeypatch, changed):
    original = topic_serving.TopicServingView.finalize_response

    def changed_before_finalize(view, parts):
        if "search" in parts:
            if changed == "display":
                searchable.authority.rights = display_rights({
                    **DOC_B, "policy_id": "hide-b-display", "permissions": {**PERMISSIONS, "display_evidence": None},
                })
            else:
                setattr(searchable.authority, f"{changed}_available", False)
        return original(view, parts)

    monkeypatch.setattr(topic_serving.TopicServingView, "finalize_response", changed_before_finalize)
    with peer() as (origin, calls), running(application(tmp_path, searchable.repository, origin)) as base:
        code, body = search(base, top_k=1, topic_id="topic-a", sources=["mock-b"])
        assert len(calls) == 1
        if changed == "display":
            assert code == 200
            match, = body["data"]["matches"]
            document = match["document"]
            assert document["doc_id"] == DOC_B["doc_id"] and document["revision_id"] == DOC_B["revision_id"]
            assert document["title"] is None and document["canonical_url"] is None
        else:
            expected = "search_index_not_ready" if changed == "search" else "topic_serving_not_ready"
            assert (code, body) == (503, {"error": {"code": expected}})


@pytest.mark.parametrize("failure_index", [0, 1], ids=["event_error", "topic_error"])
def test_event_and_topic_share_four_slots_and_release_after_failure(tmp_path, searchable, monkeypatch, failure_index):
    stage(tmp_path)
    entered = Condition()
    gate = Event()
    peer_slot = Lock()
    arrivals = 0
    send = EmbeddingClient.send
    failure_query = "Synthetic embedding failure"

    def blocked_send(client, model, dataset, items):
        nonlocal arrivals
        with entered:
            arrivals += 1
            entered.notify_all()
        assert gate.wait(3), "Search slot test did not release the first four requests"
        if items[0].text == failure_query:
            raise DeliveryError("test_failure", False)
        # The existing mock peer admits one embedding operation at a time.
        with peer_slot:
            return send(client, model, dataset, items)

    monkeypatch.setattr(EmbeddingClient, "send", blocked_send)
    with peer() as (origin, calls), running(application(tmp_path, searchable.repository, origin)) as base:
        paths = (EVENT_SEARCH, TOPIC_SEARCH, EVENT_SEARCH, TOPIC_SEARCH)
        with ThreadPoolExecutor(max_workers=4) as pool:
            for expected_arrivals, codes in ((4, [200, 200, 200, 503]), (8, [200, 200, 200, 200])):
                gate.clear()
                queries = [QUERY] * len(paths)
                if expected_arrivals == 4:
                    queries[failure_index] = failure_query
                pending = [pool.submit(request, base, path, json_body={"query": query})
                           for path, query in zip(paths, queries, strict=True)]
                try:
                    with entered:
                        assert entered.wait_for(lambda: arrivals == expected_arrivals, timeout=2)
                    assert request(base, EVENT_SEARCH, json_body={"query": QUERY})[:2] == (
                        503, {"error": {"code": "search_busy"}},
                    )
                    assert search(base) == (503, {"error": {"code": "search_busy"}})
                    assert search(base, serving_generation="f" * 64) == (
                        409, {"error": {"code": "topic_snapshot_changed"}},
                    )
                    assert request(base, "/api/v1/events")[0] == request(base, TOPICS)[0] == 200
                finally:
                    gate.set()
                assert sorted(future.result(timeout=3)[0] for future in pending) == codes
        assert len(calls) == 7
