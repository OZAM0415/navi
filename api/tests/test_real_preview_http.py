"""Verify the isolated Topic preview with local, synthetic settings."""

import importlib.util
import json
from dataclasses import asdict
from pathlib import Path

import pytest

from ai.contract import DIMENSION, MODEL_ID, MODEL_REVISION, PREPROCESSING
from analysis.events import EmbeddingSpace
from api.app import create_app
from api.tests.http_runtime import request, running
from api.tests.topic_fixture import SPACE, topic_fixture
from api.topic_profile import TopicProfile

TOPICS = "/api/v1/topics"


def preview_profile(root: Path, space: EmbeddingSpace) -> dict:
    profile = {name: str(root / name) for name in (
        "serving_root", "collections", "input", "catalog", "rights", "space", "policy",
    )}
    profile.update(silver=str(root / "silver/v1" / space.dataset),
                   topic_gold_profile=str(root / "gold/v1" / space.dataset / "active" / ("a" * 64)))
    Path(profile["space"]).write_text(json.dumps(asdict(space)))
    Path(profile["policy"]).write_text(json.dumps({
        "version": "synthetic", "anchor_min": 0.75, "centroid_min": 0.75, "discovery_min": 0.8,
        "duplicate_min": 0.99, "min_independent": 2, "max_memberships": 2, "pending_days": 2,
        "max_candidates": 10, "max_pair_comparisons": 45,
    }))
    (root / "topic-profile.json").write_text(json.dumps(profile))
    return profile


def test_preview_selects_real_only_and_fails_closed_without_publication(tmp_path, monkeypatch):
    assert importlib.util.find_spec("api.real_preview") is not None
    from api.real_preview import create_real_preview_app

    root = tmp_path.resolve()
    real = EmbeddingSpace("real", MODEL_ID, MODEL_REVISION, PREPROCESSING, "cuda", DIMENSION)
    profile = preview_profile(root, real)
    repository = TopicProfile.model_validate(profile).repository(real_preview_root=root)
    assert repository.root == root / "serving_root/v1/real/active" / ("a" * 64)
    monkeypatch.setenv("NABI_REAL_PREVIEW_ROOT", str(root))
    monkeypatch.setenv("NABI_API_TOPIC_PROFILE", str(root / "topic-profile.json"))
    monkeypatch.setenv("NABI_API_AI_ORIGIN", "invalid-test-origin")
    monkeypatch.setenv("NABI_AI_TOKEN", "synthetic-test-token")
    with running(create_real_preview_app(root)) as base:
        assert request(base, "/health")[0] == 200
        assert request(base, "/api/v1/events")[0] == 404
        assert request(base, TOPICS, headers={"Host": "untrusted.invalid"})[0] == 400
        status, body, headers = request(base, TOPICS)
        assert status == 503 and body == {"error": {"code": "topic_serving_not_ready"}}
        assert headers["Cache-Control"] == "no-store"
        assert request(base, TOPICS + "?dataset=mock")[0] == 422
        assert request(base, TOPICS + "/search", json_body={"query": "synthetic", "dataset": "real"})[0] == 422
        assert request(base, TOPICS + "/search", json_body={"query": "synthetic"})[0] == 503

    monkeypatch.delenv("NABI_API_AI_ORIGIN")
    with running(create_app()) as base:
        assert request(base, TOPICS)[0] == 503
        assert request(base, "/api/v1/events")[0] == 503


def test_real_preview_rejects_mixed_storage_and_non_cuda_space(tmp_path):
    root = tmp_path.resolve() / "preview"
    root.mkdir()
    real = EmbeddingSpace("real", MODEL_ID, MODEL_REVISION, PREPROCESSING, "cuda", DIMENSION)
    profile = preview_profile(root, real)
    symlink = root / "link"
    symlink.symlink_to(tmp_path.resolve(), target_is_directory=True)

    for changed in ({"input": str(tmp_path.resolve() / "foreign")}, {"rights": str(symlink / "rights")},
                    {"silver": str(root / "silver/v1/mock")}):
        with pytest.raises(ValueError):
            TopicProfile.model_validate(profile | changed).repository(real_preview_root=root)

    for space in (SPACE, EmbeddingSpace("real", MODEL_ID, MODEL_REVISION, PREPROCESSING, "cpu", DIMENSION)):
        with pytest.raises(ValueError):
            TopicProfile.model_validate(preview_profile(root, space)).repository(real_preview_root=root)


def test_real_preview_never_serves_a_mock_repository(tmp_path):
    from api.real_preview import create_real_preview_app

    fixture = topic_fixture(tmp_path.resolve() / "mock")
    with running(create_real_preview_app(tmp_path.resolve())) as base:
        assert request(base, TOPICS)[0] == 503
    from api.app import Settings

    with running(create_app(Settings(tmp_path), topic_repository=fixture.repository, topic_preview=True)) as base:
        assert request(base, TOPICS)[0] == 503
