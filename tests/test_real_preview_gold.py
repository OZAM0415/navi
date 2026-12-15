from dataclasses import replace
from pathlib import Path

import pytest

from ai.contract import DIMENSION, MODEL_ID, MODEL_REVISION, PREPROCESSING
from analysis.events import EmbeddingSpace
from analysis.topic_catalog import TopicCatalog
from analysis.topics import load_policy
from jobs.batch.topic_gold_inputs import scoring_settings


SPACE = EmbeddingSpace("real", MODEL_ID, MODEL_REVISION, PREPROCESSING, "cuda", DIMENSION)
POLICY = load_policy(Path(__file__).resolve().parents[1] / "analysis/topic_policy.synthetic.json")


def test_catalog_uses_pinned_real_namespace(tmp_path):
    catalog = TopicCatalog(tmp_path, SPACE, POLICY)
    assert catalog.root.relative_to(tmp_path).parts[:2] == ("v1", "real")
    with pytest.raises(ValueError):
        TopicCatalog(tmp_path, replace(SPACE, model_revision="unverified"), POLICY)


def test_real_gold_requires_collected_observations():
    profile = {
        "scoring": {
            "time_basis": "collected_at", "sources": ["policy-news"], "window_seconds": 86400,
            "report_windows": 1, "baseline_windows": 28, "min_baseline_windows": 28,
            "min_baseline_documents": 1, "persistence_windows": 1,
            "allowed_lateness_seconds": 0, "volume_cap": 100, "growth_prior": 4,
        },
        "collections": {"policy-news": {"scope": "approved-silver", "mode": "live"}},
    }
    assert scoring_settings(profile, "real").time_basis == "collected_at"
    with pytest.raises(ValueError):
        scoring_settings(profile)
    profile["scoring"]["time_basis"] = "published_at"
    with pytest.raises(ValueError):
        scoring_settings(profile, "real")
