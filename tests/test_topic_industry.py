import json
import math
from dataclasses import asdict
from pathlib import Path

import pytest

from analysis.events import EmbeddingSpace
from analysis.industry import Product, TradeTable, Transaction
from analysis.industry_mapping import CLASSIFICATION, path_rows
from analysis.topic_industry_mapping import IndustrySettings, shortlist, load_profile_set

FIXTURES = Path(__file__).parent / "fixtures/topic_industry"
SPACE = EmbeddingSpace("mock", "fixture/industry", "v1", "title-v1", "fixture", 3)
RAW = json.loads((FIXTURES / "meaning.json").read_text())
PATHS = json.loads((FIXTURES / "paths.json").read_text())
TABLE = TradeTable("0" * 64, tuple(Product(code, code) for code in PATHS["products"]),
                   tuple(Transaction(*row) for row in PATHS["transactions"]))
SETTINGS = IndustrySettings(0.8, 0.9, 3, 2)


def profile_payload():
    return {
        "schema_version": 1, "classification": CLASSIFICATION, "space": asdict(SPACE),
        "profile_version": "fixture-v1", "generation_method": "synthetic_fixture",
        "profiles": [{"code": code, "description": f"합성 설명 {code}", "description_ref": f"fixture:{code}",
                      "vector": vector.copy()} for code, vector in RAW["profiles"].items()],
    }


@pytest.mark.parametrize("case", RAW["cases"], ids=lambda case: case["topic"])
def test_shortlist_matches_hand_calculated_fixture(case):
    payload = profile_payload()
    if case.get("axial_profiles_only"):
        payload["profiles"] = [row for row in payload["profiles"] if row["code"] != "B"]
        assert case["expected_axis_scores"] == [round(1 / math.sqrt(2), 12)] * 2
    profiles = load_profile_set(json.dumps(payload).encode(), TABLE, SPACE)
    assert shortlist(case["centroid"], profiles.profiles, SETTINGS) == [tuple(row) for row in case["candidates"]]


def test_minor_industry_can_be_missed_and_inactive_has_no_candidate():
    data = profile_payload()
    data["profiles"] = [item for item in data["profiles"] if item["code"] != "B"]
    profiles = load_profile_set(json.dumps(data).encode(), TABLE, SPACE)
    assert shortlist([3 / math.sqrt(10), 1 / math.sqrt(10), 0], profiles.profiles, SETTINGS) == [
        ("A", round(3 / math.sqrt(10), 12)),
    ]
    assert shortlist(None, profiles.profiles, SETTINGS) == []


@pytest.mark.parametrize(("key", "value"), [
    ("dataset", "real"), ("model_id", "other"), ("model_revision", "other"),
    ("preprocessing_version", "other"), ("inference_mode", "mock"), ("dimension", 4),
])
def test_exact_profile_space_required(key, value):
    data = profile_payload()
    data["space"][key] = value
    with pytest.raises(ValueError):
        load_profile_set(json.dumps(data).encode(), TABLE, SPACE)


@pytest.mark.parametrize("vector", [[0, 0, 0], [float("nan"), 0, 0], [float("inf"), 0, 0], [1, 0]])
def test_invalid_profile_vectors(vector):
    data = profile_payload()
    data["profiles"][0]["vector"] = vector
    with pytest.raises(ValueError):
        load_profile_set(json.dumps(data).encode(), TABLE, SPACE)


@pytest.mark.parametrize("code", ["B", "Z"])
def test_duplicate_or_unknown_profile(code):
    data = profile_payload()
    data["profiles"][0]["code"] = code
    with pytest.raises(ValueError, match="Unknown or duplicate"):
        load_profile_set(json.dumps(data).encode(), TABLE, SPACE)


def test_official_path_rules_on_hand_calculated_fixture():
    routes = list(path_rows(TABLE, {PATHS["anchor"]}, 2))
    actual = {(row["direction"], tuple(row["path_codes"]), tuple(link["cell"] for link in row["links"]))
              for row in routes}
    for row in PATHS["examples"]:
        assert (row["direction"], tuple(row["codes"]), tuple(row["cells"])) in actual
    assert not {tuple(path) for path in PATHS["absent"]["path_codes"]} & {codes for _, codes, _ in actual}
    assert not set(PATHS["absent"]["edge_cells"]) & {cell for _, _, cells in actual for cell in cells}
