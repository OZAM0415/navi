"""Synthetic provenance checks for the isolated Topic preview publications."""
from contextlib import nullcontext
from dataclasses import asdict, replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from ai.contract import DIMENSION, MODEL_ID, MODEL_REVISION, PREPROCESSING
from analysis.events import EmbeddingSpace
from analysis.topic_serving_inputs import Authority, feature_state
from analysis.topic_serving_store import CORE_KEYS, binding, publish, read_manifest, stage_table
from jobs.batch.topic_search_inputs import Scope

SPACE = EmbeddingSpace("real", MODEL_ID, MODEL_REVISION, PREPROCESSING, "cuda", DIMENSION)
SETTINGS = "a" * 64
GENERATION = "b" * 64


def inputs(space=SPACE):
    return SimpleNamespace(
        source=SimpleNamespace(space=space), catalog=SimpleNamespace(space=space),
    )


def parent(space=SPACE):
    return {"dataset": space.dataset, "settings_id": SETTINGS,
            "input_capture": {"embedding_space": asdict(space)}}


def test_real_search_refuses_g01_from_a_mismatched_profile(tmp_path):
    scope = Scope(inputs(), tmp_path / "v1/mock/active" / SETTINGS, GENERATION, "pit", True)
    with pytest.raises(ValueError, match="G01"):
        scope.output_profile(tmp_path / "search", parent())


def test_real_search_refuses_non_cuda_or_mixed_space(tmp_path):
    gold = tmp_path / "v1/real/active" / SETTINGS
    scope = Scope(inputs(), gold, GENERATION, "pit", True)
    assert scope.output_profile(tmp_path / "search", parent()).parts[-4:-1] == ("v1", "real", "active")
    cpu = replace(SPACE, inference_mode="cpu")
    with pytest.raises(ValueError, match="G01"):
        scope.output_profile(tmp_path / "search", parent(cpu))
    with pytest.raises(ValueError, match="CUDA"):
        replace(scope, inputs=inputs(cpu)).output_profile(tmp_path / "search", parent(cpu))


def test_real_serving_manifest_preserves_dataset_and_embedding_space(tmp_path):
    root = tmp_path / "serving/v1/real/active" / SETTINGS
    now = datetime.now(UTC).isoformat()
    common = {"dataset": "real", "namespace": "active", "g01_settings_id": SETTINGS,
              "topic_gold_generation": GENERATION, "analysis_mode": "pit",
              "analysis_as_of": now, "input_as_of": now, "embedding_space": asdict(SPACE)}
    features = {"industry": binding("unavailable"), "search": binding("not_ready")}
    writer = lambda stage: {name: stage_table(stage, name, []) for name in CORE_KEYS}
    publication = publish(root, common, features, writer, lambda _: nullcontext())
    _, manifest = read_manifest(root, publication["generation"], publication["publication"])
    assert manifest["identity"]["parent"] == common
    assert manifest["identity"]["features"] == features


def test_real_serving_marks_missing_industry_profiles_unavailable(tmp_path):
    authority = Authority(inputs(), tmp_path, "pit", True)
    status, result = feature_state(lambda: authority.industry(GENERATION, parent()))
    assert status == binding("unavailable")
    assert result is None


def profile_fixture():
    from analysis.events import digest
    from analysis.industry import Product, TradeTable
    from analysis.industry_mapping import CLASSIFICATION

    products = tuple(Product(f"P{i}", f"Synthetic product {i}") for i in range(33))
    table = TradeTable("c" * 64, products, ())
    vector = [1.0] + [0.0] * (DIMENSION - 1)
    timestamp = "2026-01-03T00:00:00+00:00"
    profiles = []
    for product in products:
        definition = "Synthetic definition for testing."
        scope = "Synthetic scope for testing."
        examples = ["Synthetic item A", "Synthetic item B"]
        description = "\n".join((product.name, definition, scope, *examples))
        profiles.append({
            "code": product.code, "official_name": product.name, "description": description,
            "definition": definition, "included_scope": scope,
            "representative_products": examples, "description_ref": "fixture:source",
            "source_references": {
                key: {"url": "https://example.invalid/source", "locator": "fixture:p.1", "sha256": "d" * 64}
                for key in ("official_name", "definition", "included_scope", "representative_products")
            },
            "reviewed_by": "fixture-reviewer", "review_ref": "fixture:review",
            "vector": vector[:], "inference": {
                "inferred_at": timestamp, "request_sha256": "e" * 64, "response_sha256": "f" * 64,
                "text_sha256": digest(description), "vector_sha256": digest(vector),
            },
        })
    return table, {
        "schema_version": 1, "classification": CLASSIFICATION, "space": asdict(SPACE),
        "profile_version": "preview-fixture", "generation_method": "approved_bok_cuda",
        "trade_table_sha256": table.source_sha256, "profiles": profiles,
    }


def test_real_industry_profile_gate_requires_verified_complete_codes():
    from analysis.events import canonical
    from analysis.topic_industry_mapping import load_profile_set

    table, bundle = profile_fixture()
    profiles = load_profile_set(canonical(bundle), table, SPACE)
    assert profiles.profiles.keys() == profiles.verification.keys() == {item.code for item in table.products}
    bundle["profiles"].pop()
    with pytest.raises(ValueError, match="33"):
        load_profile_set(canonical(bundle), table, SPACE)


def test_real_industry_profile_gate_rejects_mixed_vector_evidence():
    from analysis.events import canonical
    from analysis.topic_industry_mapping import load_profile_set

    table, bundle = profile_fixture()
    bundle["profiles"][2]["vector"][0] = -1.0
    with pytest.raises(ValueError, match="inference evidence"):
        load_profile_set(canonical(bundle), table, SPACE)


def test_real_industry_capture_requires_scope_and_current_approval(tmp_path):
    from analysis.events import canonical
    from analysis.source_rights import RightsStore
    from analysis.topic_industry_mapping import IndustrySettings, load_profile_set
    from analysis.topic_industry_rights import APPROVED_BOK_SHA256, PROFILE_SOURCE, require_profile_rights
    from jobs.batch.topic_industry_gold import Assets, capture_assets

    table, bundle = profile_fixture()
    table = replace(table, source_sha256=APPROVED_BOK_SHA256)
    bundle["trade_table_sha256"] = table.source_sha256
    profiles = load_profile_set(canonical(bundle), table, SPACE)
    assets = Assets(table, profiles, IndustrySettings(0.8, 0.8, 3, 2))
    target = tmp_path / "industry-capture"
    with pytest.raises(PermissionError, match="rights store"):
        capture_assets(target, assets, SPACE)
    rights = RightsStore(tmp_path / "rights.json")
    policy = {
        "dataset": "real", "source": PROFILE_SOURCE, "policy_id": "fixture-source", "evidence_ref": "fixture:approval",
        "effective_from": "2026-01-02T00:00:00Z", "expires_at": None,
        "permissions": {
            "embed": ["description"],
            "persist_metadata": ["official_name", "definition", "included_scope", "representative_products", "description_ref"],
            "persist_vector": ["vector"], "analyze": ["vector"], "display_evidence": ["description_ref"],
        },
    }
    rights.replace({"schema_version": 1, "policies": []})
    with pytest.raises(PermissionError, match="historical rights"):
        capture_assets(target, assets, SPACE, rights)
    assert not target.exists()

    rights.replace({"schema_version": 1, "policies": [policy]})
    path = capture_assets(target, assets, SPACE, rights)
    assert path.is_file()
    revoked = {**policy, "policy_id": "fixture-revocation", "revoked": True, "doc_id": "P2",
               "revision_id": profiles.verification["P2"]["revision_id"]}
    changed = rights.replace({"schema_version": 1, "policies": [policy, revoked]})
    now = datetime.now(UTC)
    with pytest.raises(PermissionError, match="current"):
        require_profile_rights(assets.reference(), changed, now.isoformat(), now)


def test_profile_bundle_is_pinned_to_reviewed_text_and_current_rights(tmp_path):
    from datetime import timedelta

    from analysis.source_rights import RightsStore
    from analysis.topic_industry_rights import APPROVED_BOK_SHA256, PROFILE_FIELDS, PROFILE_SOURCE, profile_revision
    from jobs.batch.topic_industry_embeddings import build

    table, bundle = profile_fixture()
    table = replace(table, source_sha256=APPROVED_BOK_SHA256)
    bundle["trade_table_sha256"] = APPROVED_BOK_SHA256
    for row in bundle["profiles"]:
        row.pop("vector")
        row.pop("inference")
    rights = RightsStore(tmp_path / "rights.json")
    output = tmp_path / "profiles.json"
    now = datetime.now(UTC)
    source_policy = {
        "dataset": "real", "source": PROFILE_SOURCE, "policy_id": "fixture-profiles", "evidence_ref": "fixture:review",
        "effective_from": (now - timedelta(days=1)).isoformat(), "expires_at": None,
        "permissions": {
            "embed": ["description"], "persist_vector": ["vector"],
            "persist_metadata": [*PROFILE_FIELDS, "description_ref"],
        },
    }

    def update(*policies):
        return rights.replace({"schema_version": 1, "policies": list(policies)})

    class Encoder:
        calls = 0
        revoke = False

        def send_profiles(self, model, items, *, before_send):
            with before_send():
                self.calls += 1
            item, = items
            row = bundle["profiles"][self.calls - 1]
            revision = profile_revision(bundle["profile_version"], APPROVED_BOK_SHA256, row)
            assert item.revision_id == revision and item.text == row["description"]
            if self.revoke:
                update()
            return {item.embedding_key: {
                "status": "embedded", "embedded_at": datetime.now(UTC).isoformat(),
                "vector": [1.0] + [0.0] * (DIMENSION - 1),
            }}, "e" * 64, "f" * 64

    client = Encoder()
    update()
    with pytest.raises(PermissionError):
        build(bundle, table, SPACE, rights, client, output)
    assert client.calls == 0 and not output.exists()

    update(source_policy)
    client.revoke = True
    with pytest.raises(PermissionError):
        build(bundle, table, SPACE, rights, client, output)
    assert client.calls == 1 and not output.exists()

    update(source_policy)
    client.calls = 0
    client.revoke = False
    assert build(bundle, table, SPACE, rights, client, output)["profile_count"] == 33
    before = output.read_bytes()
    assert build(bundle, table, SPACE, rights, client, output)["status"] == "reused"
    assert client.calls == 33 and output.read_bytes() == before


def test_profile_transmission_blocks_revocation_committed_during_connect(tmp_path, monkeypatch):
    from datetime import timedelta

    from ai.consumer import EmbeddingClient
    from ai.tests.test_real_preview import TOKEN, revoke_before_request_write
    from analysis.source_rights import RightsStore
    from analysis.topic_industry_rights import APPROVED_BOK_SHA256, PROFILE_FIELDS, PROFILE_SOURCE
    from jobs.batch.topic_industry_embeddings import build

    table, bundle = profile_fixture()
    table = replace(table, source_sha256=APPROVED_BOK_SHA256)
    bundle["trade_table_sha256"] = APPROVED_BOK_SHA256
    for row in bundle["profiles"]:
        row.pop("vector")
        row.pop("inference")
    rights = RightsStore(tmp_path / "rights.json")
    policy = {
        "dataset": "real", "source": PROFILE_SOURCE, "policy_id": "fixture-profiles", "evidence_ref": "fixture:review",
        "effective_from": (datetime.now(UTC) - timedelta(days=1)).isoformat(), "expires_at": None,
        "permissions": {
            "embed": ["description"], "persist_vector": ["vector"],
            "persist_metadata": [*PROFILE_FIELDS, "description_ref"],
        },
    }
    rights.replace({"schema_version": 1, "policies": [policy]})
    writes = revoke_before_request_write(
        monkeypatch, lambda: rights.replace({"schema_version": 1, "policies": [{**policy, "revoked": True}]}),
    )

    output = tmp_path / "profiles.json"
    try:
        with pytest.raises(PermissionError, match="profile_rights_unavailable"):
            build(bundle, table, SPACE, rights, EmbeddingClient("http://synthetic.invalid", TOKEN), output)
    finally:
        assert writes == []
        assert not output.exists()
