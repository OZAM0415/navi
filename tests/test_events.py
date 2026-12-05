import json
import math
from dataclasses import asdict, replace

import pytest

from analysis import events
from analysis.event_catalog import CatalogStore, atomic_json
from analysis.events import Catalog, Document, EmbeddingSpace, Policy, assign_existing, rebuild

SPACE = EmbeddingSpace("mock", "fixture/dense", "test-v1", "fixture-v1", "fixture", 3)
POLICY = Policy(0.8, 0.85, 24)
NOW = "2026-12-05T08:00:00+00:00"


def doc(name, vector=(1, 0, 0), **fields):
    defaults = {"title": f"합성 문서 {name}", "observed_at": NOW, "place_id": "p1", "actor_id": "a1"}
    return Document(SPACE, name, fields.pop("revision_id", "r1"), **{**defaults, **fields}, vector=vector)


def initial_catalog():
    return rebuild(Catalog(SPACE, POLICY), [doc("a"), doc("b", (0.9, 0.435889894354, 0))])


def test_existing_assignment_inclusive_threshold_and_context():
    catalog = rebuild(Catalog(SPACE, POLICY), [doc("a"), doc("b")])
    event, = catalog.events
    assert assign_existing(catalog, doc("at-boundary", (0.8, 0.6, 0))) == (event.event_id, 0.8)
    assert assign_existing(catalog, doc("below", (0.7999, 0.600133, 0))) == (None, None)
    assert assign_existing(catalog, doc("other-place", place_id="p2")) == (None, None)
    assert assign_existing(catalog, doc("other-actor", actor_id="a2")) == (None, None)
    assert assign_existing(catalog, doc("unknown-place", place_id=None)) == (None, None)
    assert assign_existing(catalog, doc("later", observed_at="2026-12-06T09:00:00Z")) == (None, None)


def test_distinct_observations_form_two_events_and_leave_pending():
    first = [doc("a"), doc("b", (0.95, 0.3122498999, 0))]
    second = [doc("c", (0, 0, 1)), doc("d", (0.1, 0, 0.995))]
    missing = doc("none", actor_id=None)
    catalog = rebuild(Catalog(SPACE, POLICY), [*first, *second, missing])
    assert {frozenset(row.document.doc_id for row in event.members) for event in catalog.events} == {
        frozenset(("a", "b")), frozenset(("c", "d")),
    }
    assert catalog.pending == (missing,)
    assert catalog == rebuild(Catalog(SPACE, POLICY), reversed([*first, *second, missing]))


def test_discovery_requires_pairwise_compatibility():
    def angle(d):
        return (math.cos(math.radians(d)), math.sin(math.radians(d)), 0)

    catalog = rebuild(Catalog(SPACE, POLICY), [doc("a", angle(0)), doc("b", angle(24)), doc("c", angle(48))])
    event, = catalog.events
    assert event.document_count == 2
    assert [pending.doc_id for pending in catalog.pending] == ["c"]


def test_pending_is_reconsidered_on_later_input():
    initial = rebuild(Catalog(SPACE, POLICY), [doc("a")])
    assert not initial.events and len(initial.pending) == 1
    updated = rebuild(initial, [doc("b", (0.9, 0.435889894354, 0))])
    assert len(updated.events) == 1 and not updated.pending


@pytest.mark.parametrize("vector", [(1, 0), (math.nan, 1, 0), (math.inf, 1, 0), (0, 0, 0), (True, 0, 0)])
def test_invalid_vectors(vector):
    with pytest.raises(ValueError):
        doc("bad", vector)


@pytest.mark.parametrize("attribute", ["model_id", "model_revision", "preprocessing_version", "inference_mode"])
def test_mixed_space_is_rejected_without_publishing(tmp_path, attribute):
    value = "cpu" if attribute == "inference_mode" else "different"
    wrong_space = replace(SPACE, **{attribute: value})
    store = CatalogStore(tmp_path, SPACE, POLICY)
    with pytest.raises(ValueError, match="embedding spaces"):
        store.ingest([doc("ok"), replace(doc("different"), space=wrong_space)])
    assert not list((store.root / "inbox").glob("*.json"))


def test_revisions_and_stale_replay_keep_event_id():
    catalog = initial_catalog()
    prior, = catalog.events
    changed = doc("a", (0.99, 0.1, 0), revision_id="r2", observed_at="2026-12-05T09:00:00Z")
    updated = rebuild(catalog, [doc("a"), changed, changed])
    event, = updated.events
    assert event.event_id == prior.event_id
    assert event.document_count == 2 and event.centroid != prior.centroid
    assert event.first_observed_at == prior.first_observed_at and event.last_observed_at == changed.observed_at
    assert {member.document.revision_id for member in event.members if member.document.doc_id == "a"} == {"r2"}
    assert rebuild(updated, [doc("a"), changed]) == updated


def test_anchor_blocks_centroid_drift():
    catalog = initial_catalog()
    event, = catalog.events
    candidate = doc("drift", (0.79, 0.613107, 0))
    assert events.cosine(candidate.vector, event.centroid) >= POLICY.assignment_min
    assert events.cosine(candidate.vector, event.anchor.vector) < POLICY.assignment_min
    assert assign_existing(catalog, candidate) == (None, None)


def test_source_event_time_and_observed_time_stay_distinct():
    first = doc("a", event_time="2026-12-01T08:00:00Z", event_time_basis="source_event_time", event_evidence_ref="ref-1")
    later = doc("later", event_time="2026-12-03T08:00:00Z", event_time_basis="source_event_time", event_evidence_ref="ref-2")
    assert not events.context_matches(first, later, POLICY)
    assert events.context_matches(first, doc("only-observed"), POLICY)
    with pytest.raises(ValueError, match="explicit source"):
        doc("bad", event_time=NOW)


def test_stream_and_batch_stable_generation(tmp_path):
    store = CatalogStore(tmp_path, SPACE, POLICY)
    assert store.ingest([doc("a"), doc("b")])["unassigned"] == 2
    assert store.read()[0] is None
    first = store.publish()
    generation, catalog = store.read()
    assert first["catalog_generation"] == generation and first["event_count"] == 1
    assert store.ingest([doc("b"), doc("a")])["already_seen"] == 2
    assert store.publish()["changed"] is False
    provisional = store.ingest([doc("new")])
    assert provisional["assigned"] == 1 and provisional["catalog_generation"] == generation
    assert store.read() == (generation, catalog)
    updated = store.publish()
    assert updated["changed"] and updated["assigned_count"] == 3
    assert store.read()[1].events[0].event_id == catalog.events[0].event_id


def test_store_restart_orphan_and_valid_previous_generation(tmp_path, monkeypatch):
    store = CatalogStore(tmp_path, SPACE, POLICY)
    store.ingest([doc("a"), doc("b")])
    first = store.publish()["catalog_generation"]
    store.ingest([doc("c")])

    def interrupted(path, payload):
        if path.name == "current.json":
            raise OSError("injected before manifest publication")
        atomic_json(path, payload)

    with monkeypatch.context() as patch:
        patch.setattr("analysis.event_catalog.atomic_json", interrupted)
        with pytest.raises(OSError, match="injected"):
            store.publish()

    reopened = CatalogStore(tmp_path, SPACE, POLICY)
    assert reopened.read()[0] == first
    second = reopened.publish()["catalog_generation"]
    assert first != second
    (reopened.root / "generations" / f"{second}.json").write_text('{"broken":true}')
    assert reopened.read()[0] == first
    assert reopened.publish()["catalog_generation"] == second
    assert reopened.read()[0] == second


def test_stream_keeps_one_snapshot_during_concurrent_batch(tmp_path, monkeypatch):
    store = CatalogStore(tmp_path, SPACE, POLICY)
    store.ingest([doc("a"), doc("b")])
    first = store.publish()["catalog_generation"]
    store.ingest([doc("c", place_id="p2"), doc("d", place_id="p2")])
    new_generation = []

    def publish_while_assigning(catalog, document):
        if not new_generation:
            new_generation.append(store.publish()["catalog_generation"])
        return assign_existing(catalog, document)

    monkeypatch.setattr("analysis.event_catalog.assign_existing", publish_while_assigning)
    streamed = store.ingest([doc("e", place_id="p2"), doc("f", place_id="p2")])
    assert streamed["catalog_generation"] == first and streamed["unassigned"] == 2
    assert store.read()[0] == new_generation[0] != first
    assert store.publish()["assigned_count"] == 6


def test_same_revision_cannot_replace_immutable_observation(tmp_path):
    store = CatalogStore(tmp_path, SPACE, POLICY)
    store.ingest([doc("a")])
    with pytest.raises(ValueError, match="Conflicting content"):
        store.ingest([doc("b"), doc("a", title="changed")])
    assert len(list((store.root / "inbox").glob("*.json"))) == 1


def test_numpy_and_stdlib_equal_generation(tmp_path, monkeypatch):
    documents = [doc("a"), doc("b", (0.9, 0.435889894354, 0)), doc("c", (0, 0, 1))]
    store = CatalogStore(tmp_path / "normal", SPACE, POLICY)
    store.ingest(documents)
    first = store.publish()["catalog_generation"]
    monkeypatch.setattr(events, "numpy", None)
    fallback = CatalogStore(tmp_path / "fallback", SPACE, POLICY)
    fallback.ingest(reversed(documents))
    assert fallback.publish()["catalog_generation"] == first


def test_catalog_retains_time_evidence(tmp_path):
    store = CatalogStore(tmp_path, SPACE, POLICY)
    store.ingest([doc("a"), doc("b", event_time=NOW, event_time_basis="source_event_time", event_evidence_ref="ref")])
    generation = store.publish()["catalog_generation"]
    data = json.loads((store.root / "generations" / f"{generation}.json").read_bytes())
    assert data["space"] == asdict(SPACE)
    assert data["events"][0]["document_count"] == 2
    assert data["events"][0]["event_time_evidence"][0]["reference"] == "ref"
