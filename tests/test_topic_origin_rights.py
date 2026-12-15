"""Current independent-origin grants for real Topic derivations."""
import math
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from ai.contract import embedding_key, model_for
from analysis.events import digest
from analysis.source_rights import RightsStore
from analysis.topic_catalog import TopicCatalog
from jobs.batch.topic_catalog import run_batch
from jobs.batch.topic_gold_inputs import current_rights
from jobs.batch.topic_input import TopicInputs, eligible_members
from tests.test_real_preview_gold import POLICY, SPACE
from test_rights_input import policy, row, rule


@pytest.fixture
def catalog_case(tmp_path, request):
    now = datetime.now(UTC)
    observed = (now - timedelta(hours=1)).isoformat()
    store = RightsStore(tmp_path / "rights.json")
    base = rule(dataset="real", source="policy-news", effective_from=(now - timedelta(days=1)).isoformat(),
                permissions={"analyze": ["origin_ref", "vector", "collected_at"], "persist_vector": ["vector"]})
    granted = store.replace(policy(base))
    source = TopicInputs(tmp_path / "input", store, SPACE)
    catalog = TopicCatalog(tmp_path / "catalog", SPACE, POLICY)
    rows, evidence = [], []
    count = getattr(request, "param", 3)
    for index in range(count):
        document, revision = digest(["doc", index]), digest(["revision", index])
        angle = math.radians(2 * index)
        rows.append(row(document, revision, **vars(SPACE), source="policy-news", is_mock=False,
                        embedding_source="policy-news", observed_at=observed, bronze_sha256=digest(index),
                        embedding_key=embedding_key(model_for("cuda"), "real", document, revision),
                        vector=[math.cos(angle), math.sin(angle)] + [0.0] * 1022))
        evidence.append({"source": "policy-news", "doc_id": document, "revision_id": revision,
                         "origin_ref": f"fixture:origin:{index}"})

    def publish(snapshot):
        members, vectors = eligible_members(rows, SPACE, snapshot, now)
        assert len(members) == count
        return source.publish(digest("silver"), now.isoformat(), snapshot, members, vectors)

    first_input = publish(granted)
    first = run_batch(source, catalog, unit="first", corroboration=evidence)
    first_state = catalog.read(first["generation"])
    assert [topic["status"] for topic in first_state["topics"]] == ["active"]
    assert len({item["independent_group"] for item in first_state["members"]}) == count
    return source, catalog, base, first_input, first, evidence, publish, now


def narrow_origin_rights(source, base):
    return source.rights.replace(policy({
        **base, "permissions": {**base["permissions"], "analyze": ["vector", "collected_at"]},
    }))


def test_rebuild_releases_revoked_independent_groups_as_pending(catalog_case, tmp_path):
    source, catalog, base, _, _, evidence, publish, _ = catalog_case
    publish(narrow_origin_rights(source, base))
    rebuilt = catalog.read(run_batch(source, catalog, unit="updated", corroboration=evidence)["generation"])
    fresh = TopicCatalog(tmp_path / "fresh", SPACE, POLICY)
    new = fresh.read(run_batch(source, fresh, unit="fresh", corroboration=evidence)["generation"])
    assert new["topics"] == new["members"] == []
    assert not any(topic["status"] == "active" for topic in rebuilt["topics"])
    assert rebuilt["members"] == []
    assert rebuilt["pending"] == new["pending"]
    assert [row["reason"] for row in rebuilt["pending"]] == ["insufficient_independent_support"] * 3


def test_current_gold_guard_rejects_revoked_origin_even_when_exact_vectors_still_allowed(catalog_case):
    source, catalog, base, first_input, first, _, publish, now = catalog_case
    second_input = publish(narrow_origin_rights(source, base))
    snapshot = {
        "dataset": "real", "topic_input_generation": first_input["generation"],
        "topic_catalog_generation": first["generation"], "input_as_of": now.isoformat(), "rights": policy(base),
        "profile": {
            "scoring": {"time_basis": "collected_at", "sources": ["policy-news"], "window_seconds": 86400,
                        "report_windows": 1, "baseline_windows": 28, "min_baseline_windows": 28,
                        "min_baseline_documents": 1, "persistence_windows": 1, "allowed_lateness_seconds": 0,
                        "volume_cap": 100, "growth_prior": 4},
            "collections": {"policy-news": {"scope": "fixture", "mode": "live"}},
        },
    }
    _, current_members = source._read(second_input["generation"])
    inputs = SimpleNamespace(source=source, catalog=catalog,
                             stable_heads=lambda **_: nullcontext(),
                             current_input=lambda *_args, **_kwargs: (second_input, current_members, []))
    with pytest.raises(PermissionError, match="origin"):
        with current_rights(inputs, {"input_capture": snapshot}, serving_read=True):
            pytest.fail("Revoked origin remains eligible for Serving and F01")


@pytest.mark.parametrize("catalog_case", [4], indirect=True)
def test_revalidated_topic_retains_identity_when_three_independent_origins_remain(catalog_case):
    source, catalog, base, _, first, evidence, publish, _ = catalog_case
    revoked = evidence[0]
    changed = source.rights.replace(policy(base, rule(
        "narrowed-origin", dataset="real", source="policy-news",
        doc_id=revoked["doc_id"], revision_id=revoked["revision_id"], effective_from=base["effective_from"],
        permissions={"analyze": ["vector", "collected_at"], "persist_vector": ["vector"]},
    )))
    publish(changed)
    first_topic = catalog.read(first["generation"])["topics"][0]
    state = catalog.read(run_batch(source, catalog, unit="updated", corroboration=evidence)["generation"])
    assert [topic["topic_id"] for topic in state["topics"] if topic["status"] == "active"] == [first_topic["topic_id"]]
    assert {row["document"]["doc_id"] for row in state["members"] if row["independent_group"] is not None} == {
        row["doc_id"] for row in evidence[1:]
    }
    # An unrelated unit with unchanged rights and no new corroboration can use the existing verified proof.
    replay = catalog.read(run_batch(source, catalog, unit="another")["generation"])
    assert replay["members"] == state["members"]
    assert replay["topics"] == state["topics"]


def test_legacy_completed_real_unit_rederives_missing_origin_proof(catalog_case):
    source, catalog, _, _, first, evidence, _, now = catalog_case
    recorded = catalog.read(first["generation"])
    topic = recorded["topics"][0]
    topic.pop("discovery_evidence")
    with catalog.batch_writer():
        legacy = catalog.publish_locked(recorded, first["generation"], False)
    assert not catalog.origins_current(catalog.read(legacy), source.rights.load(), now)
    replay = run_batch(source, catalog, unit="first", corroboration=evidence)
    assert not replay["reused"]
    rebuilt = catalog.read(replay["generation"])
    assert [row["topic_id"] for row in rebuilt["topics"] if row["status"] == "active"] == [topic["topic_id"]]
    assert rebuilt["completed_units"] == recorded["completed_units"]
