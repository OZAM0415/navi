"""Exercise server-selected real Topic publications on a local synthetic fixture."""
from dataclasses import asdict

import pytest

from ai.contract import DIMENSION, MODEL_ID, MODEL_REVISION, PREPROCESSING, model_for
from ai.service import EmbeddingService, create_app as create_ai_app
from analysis.event_catalog import atomic_json
from analysis.events import EmbeddingSpace, digest
from analysis.source_rights import RightsSnapshot
from analysis.topic_search import build_indexes
from api import topic_serving
from api.app import create_app
from api.tests.http_runtime import request, running
from api.tests.test_real_preview_http import preview_profile
from api.tests.topic_fixture import topic_fixture
from api.topic_profile import TopicProfile

REAL_SPACE = EmbeddingSpace("real", MODEL_ID, MODEL_REVISION, PREPROCESSING, "cuda", DIMENSION)
TOPICS = "/api/v1/topics"


def real_topic_fixture(root, *, search_reference=None):
    mock = topic_fixture(root / "mock", empty=True, industry=False, search_reference=search_reference)
    authority = mock.authority
    authority.common.update(dataset="real", embedding_space=asdict(REAL_SPACE))
    authority.path = root / "serving/v1/real/active" / authority.common["g01_settings_id"]
    authority.rights = RightsSnapshot.parse({"schema_version": 1, "policies": []})
    mock.repository.root = authority.path
    mock.republish()
    return mock


def test_configured_real_topic_preserves_event_routes_and_exact_refs(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    fixture = real_topic_fixture(root)
    monkeypatch.setenv("NABI_API_TOPIC_REAL_ROOT", str(root))
    monkeypatch.setenv("NABI_API_SERVING_ROOT", str(root / "event"))
    with running(create_app(topic_repository=fixture.repository)) as base:
        assert request(base, "/health")[0] == 200
        assert request(base, "/api/v1/events")[0] == 503
        code, body, headers = request(base, TOPICS)
        assert code == 200 and headers["Cache-Control"] == "no-store"
        assert body["dataset"] == "real" and body["data"]["items"] == []
        assert body["serving_publication"] == fixture.publication
        assert request(base, TOPICS + f"?serving_generation={fixture.generation}")[0] == 409
        assert request(base, TOPICS + "?dataset=mock")[0] == 422

    monkeypatch.delenv("NABI_API_TOPIC_REAL_ROOT")
    with running(create_app(topic_repository=fixture.repository)) as base:
        assert request(base, TOPICS)[0] == 503


def test_real_profile_configuration_does_not_fall_back_to_mock(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    preview_profile(root, REAL_SPACE)
    mock_root = root / "mock"
    mock_root.mkdir()
    preview_profile(mock_root, EmbeddingSpace(
        "mock", "nabi/mock-embedding", "mock-v1", PREPROCESSING, "mock", DIMENSION,
    ))
    monkeypatch.setenv("NABI_API_TOPIC_REAL_ROOT", str(root))
    monkeypatch.setenv("NABI_API_TOPIC_PROFILE", str(mock_root / "topic-profile.json"))

    def forbidden_mock_profile(*_args, **_kwargs):
        pytest.fail("a real profile must never parse the separate Mock file")

    real_validate = TopicProfile.model_validate_json

    def validate(data):
        if b'"dataset": "mock"' in data or str(mock_root).encode() in data:
            forbidden_mock_profile()
        return real_validate(data)

    monkeypatch.setattr(TopicProfile, "model_validate_json", validate)
    with running(create_app()) as base:
        status, response, _ = request(base, TOPICS)
        assert status == 503 and response["error"]["code"] == "topic_serving_not_ready"
        assert request(base, "/health")[0] == 200


def test_running_backend_observes_atomic_real_profile_changes(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    profile = preview_profile(root, REAL_SPACE)
    profile_path = root / "topic-profile.json"
    profile_path.rename(root / "waiting.json")
    fixture = real_topic_fixture(root / "first")
    replacement = real_topic_fixture(root / "second")
    monkeypatch.setenv("NABI_API_TOPIC_REAL_ROOT", str(root))

    repositories = {
        root / "first": fixture.repository, root / "second": replacement.repository,
    }
    monkeypatch.setattr(TopicProfile, "repository", lambda self, **_: repositories[self.serving_root])
    with running(create_app()) as base:
        assert request(base, TOPICS)[0] == 503
        atomic_json(profile_path, {**profile, "serving_root": str(root / "first")})
        assert request(base, TOPICS)[1]["serving_publication"] == fixture.publication
        atomic_json(profile_path, {**profile, "serving_root": str(root / "second")})
        assert request(base, TOPICS)[1]["serving_publication"] == replacement.publication
        assert request(base, f"{TOPICS}?serving_generation={fixture.generation}&"
                             f"serving_publication={fixture.publication}")[0] == 409
        profile_path.rename(root / "withdrawn.json")
        assert request(base, TOPICS)[0] == 503
        assert request(base, "/health")[0] == 200


def test_real_collection_root_can_hold_the_preexisting_collection_journal(tmp_path):
    root = tmp_path.resolve()
    profile = preview_profile(root, REAL_SPACE) | {"collections": str(root)}
    repository = TopicProfile.model_validate(profile).repository(real_preview_root=root)
    assert repository.authority.inputs.collections == root
    with pytest.raises(ValueError):
        TopicProfile.model_validate(profile | {"serving_root": str(root)}).repository(real_preview_root=root)


SEARCH_GENERATION = digest("real-query-test")
SEARCH_REFERENCE = {"generation": SEARCH_GENERATION, "publication": f"{SEARCH_GENERATION}-1234abcd"}


def test_real_topic_only_sends_approved_query_to_the_separate_cuda_peer(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    fixture = real_topic_fixture(root, search_reference=SEARCH_REFERENCE)
    indexes = build_indexes(REAL_SPACE, [], [], [])
    monkeypatch.setattr(topic_serving.LoadedGeneration, "indexes", lambda *_: indexes)
    monkeypatch.setattr(topic_serving, "validate_search_rights", lambda *_: None)
    monkeypatch.setenv("NABI_API_TOPIC_REAL_ROOT", str(root))
    monkeypatch.setenv("NABI_API_SERVING_ROOT", str(root / "event"))
    calls = []

    def encode(texts):
        calls.extend(texts)
        return [[1.0, *([0.0] * (DIMENSION - 1))] for _ in texts]

    query_token = "synthetic-topic-query"
    event_token = "synthetic-event-query"
    ai = create_ai_app(EmbeddingService(model_for("cuda"), event_token, loader=lambda _: encode,
                                       real_query_token=query_token))
    term = {"query": "합성 질문"}
    with running(ai) as origin:
        monkeypatch.setenv("NABI_API_AI_ORIGIN", origin)
        monkeypatch.setenv("NABI_AI_TOKEN", event_token)
        with running(create_app(topic_repository=fixture.repository)) as base:
            status, response, _ = request(base, TOPICS + "/search", json_body=term)
            assert status == 503 and response["error"]["code"] == "embedding_unavailable"
            assert calls == []

        monkeypatch.setenv("NABI_API_REAL_QUERY_AI_ORIGIN", origin)
        monkeypatch.setenv("NABI_AI_REAL_QUERY_TOKEN", query_token)
        with running(create_app(topic_repository=fixture.repository)) as base:
            status, response, headers = request(base, TOPICS + "/search", json_body=term)
            assert status == 200 and headers["Cache-Control"] == "no-store"
            assert response["dataset"] == "real"
            assert response["data"]["matches"] == []
            assert calls == ["합성 질문"]
            assert request(base, TOPICS + "/search", json_body=term | {"serving_generation": "f" * 64})[0] == 409
            fixture.authority.common_available = False
            assert request(base, TOPICS + "/search", json_body=term)[0] == 503
            assert calls == ["합성 질문"]
