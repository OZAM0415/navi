import json
import math
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from analysis.events import digest, utc
from analysis.topic_inputs import locked_input
from jobs.batch.topic_catalog import run_batch
from jobs.batch.topic_input import eligible_members
from jobs.silver_snapshot import select_silver
from test_rights_input import SPACE, policy, row, rule
from test_topic_assignment import POLICY, make_source, vector


PERMISSIONS = {
    "analyze": ["vector"], "persist_vector": ["vector"],
    "persist_metadata": ["title", "canonical_url"],
    "display_evidence": ["source", "doc_id", "revision_id", "title", "canonical_url"],
}


@pytest.fixture
def candidate_case(tmp_path):
    from analysis.topic_candidates import TopicCandidateStore

    source, catalog = make_source(tmp_path)
    source.rights.replace(policy(rule(permissions=PERMISSIONS)))
    silver = tmp_path / "silver/v1/mock"
    batch = silver / "batches/0"
    batch.mkdir(parents=True)
    (silver / ".writer.lock").touch()
    (silver / "_stream.json").write_text(json.dumps({"dataset": "mock"}))
    now = datetime.now(UTC)
    cutoff = utc(now.isoformat())
    (batch / "metrics.json").write_text(json.dumps({"processed_at": cutoff}))
    ref = select_silver(silver, cutoff)[1]
    rows = [row(doc, observed_at=cutoff, vector=vector(math.cos(angle), math.sin(angle)))
            for doc, angle in (("a", 0), ("b", 0.7), ("c", 0.8), ("single", 2.4))]

    def publish_input(values=rows):
        rights = source.rights.load()
        members, vectors = eligible_members(values, SPACE, rights, now)
        return source.publish(ref, cutoff, rights, members, vectors)

    manifest = publish_input()
    store = TopicCandidateStore(root=tmp_path / "candidates", source=source, silver=silver)
    return store, source, catalog, manifest, publish_input, rows, now


def publish_fixture(store, source, threshold=0.60):
    from analysis.topic_candidates import discover_candidates

    with locked_input(source) as view:
        groups = discover_candidates(view, threshold, POLICY)
        for group in groups:
            for document in group["documents"]:
                document.update(title=f"Title {document['doc_id']}", canonical_url="https://example.test/news")
    return store.publish(view.generation, threshold, groups)


def test_single_source_candidates_reuse_current_input_without_confirming_topic(candidate_case):
    store, source, catalog, manifest, _, _, _ = candidate_case
    published = publish_fixture(store, source)
    assert not published["reused"]
    assert publish_fixture(store, source) == {**published, "reused": True}
    active = store.read_active()
    assert active["dataset"] == "mock"
    assert active["topic_input_generation"] == manifest["generation"]
    assert active["generation"] == published["generation"]
    candidate, = active["candidates"]
    assert candidate["document_count"] == 3
    assert candidate["min_similarity"] == pytest.approx(math.cos(0.8))
    assert candidate["max_similarity"] == pytest.approx(math.cos(0.1))
    assert [doc["doc_id"] for doc in candidate["documents"]] == ["a", "b", "c"]
    assert run_batch(source, catalog, unit="confirmed")["topics"] == 0


def test_threshold_and_complete_link_preserve_pairwise_compatibility(candidate_case):
    from analysis.topic_candidates import discover_candidates

    _, source, _, _, _, _, _ = candidate_case
    with locked_input(source) as view:
        group, = discover_candidates(view, 0.75, POLICY)
        assert [doc["doc_id"] for doc in group["documents"]] == ["a", "b"]
        assert discover_candidates(view, 1.0, POLICY) == []
        with pytest.raises(ValueError, match="budget"):
            discover_candidates(view, 0.6, replace(POLICY, max_pair_comparisons=3))


def test_current_display_rights_removes_only_restricted_fields_and_evidence(candidate_case):
    store, source, _, _, _, _, _ = candidate_case
    publish_fixture(store, source)
    source.rights.replace(policy(
        rule(permissions={**PERMISSIONS, "persist_metadata": ["title"]}),
        rule("no-ids", doc_id="b", revision_id="rev-1",
             permissions={**PERMISSIONS, "display_evidence": ["title", "canonical_url"]}),
        rule("no-title", doc_id="c", revision_id="rev-1",
             permissions={**PERMISSIONS, "display_evidence": ["source", "doc_id", "revision_id"]}),
    ))
    candidate, = store.read_active()["candidates"]
    assert candidate["document_count"] == 3
    assert [(doc["doc_id"], doc["title"], doc["canonical_url"]) for doc in candidate["documents"]] == [
        ("a", "Title a", None), (None, "Title b", None), ("c", None, None),
    ]


def test_revoked_analyze_cannot_leave_stale_group(candidate_case):
    store, source, _, _, publish_input, _, _ = candidate_case
    publish_fixture(store, source)
    source.rights.replace(policy(rule(permissions=PERMISSIONS),
                                 rule("revoked", doc_id="a", revision_id="rev-1", revoked=True)))
    with pytest.raises(PermissionError):
        store.read_active()
    publish_input()
    publish_fixture(store, source)
    candidate, = store.read_active()["candidates"]
    assert [doc["doc_id"] for doc in candidate["documents"]] == ["b", "c"]


def test_same_policy_expiry_invalidates_active_candidate(candidate_case, monkeypatch):
    from analysis import topic_candidates

    store, source, _, _, publish_input, _, now = candidate_case
    ends = now + timedelta(hours=1)
    source.rights.replace(policy(rule(expires_at=ends.isoformat(), permissions=PERMISSIONS)))
    publish_input()
    publish_fixture(store, source)
    initial = source.rights.load().generation

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return ends.astimezone(tz)

    monkeypatch.setattr(topic_candidates, "datetime", Clock)
    assert source.rights.load().generation == initial
    with pytest.raises(PermissionError):
        store.read_active()


def test_expiry_during_projection_cannot_return_captured_evidence(candidate_case, monkeypatch):
    from analysis import topic_candidates

    store, source, _, _, publish_input, _, now = candidate_case
    ends = now + timedelta(hours=1)
    source.rights.replace(policy(rule(expires_at=ends.isoformat(), permissions=PERMISSIONS)))
    publish_input()
    publish_fixture(store, source)
    clock = [now + timedelta(seconds=1)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return clock[0].astimezone(tz)

    display_allowed = topic_candidates.display_allowed

    def display_then_expire(*args):
        permitted = display_allowed(*args)
        clock[0] = ends
        return permitted

    monkeypatch.setattr(topic_candidates, "datetime", Clock)
    monkeypatch.setattr(topic_candidates, "display_allowed", display_then_expire)
    with pytest.raises(PermissionError, match="during"):
        store.read_active()


def test_new_input_revision_and_new_silver_head_invalidate_active_candidate(candidate_case):
    store, source, _, _, publish_input, rows, now = candidate_case
    publish_fixture(store, source)
    publish_input([{**rows[0], "revision_id": "rev-2", "embedding_key": digest(["a", "rev-2"])}, *rows[1:]])
    with pytest.raises(ValueError, match="Topic Input"):
        store.read_active()
    publish_fixture(store, source)
    assert store.read_active()["candidates"][0]["documents"][0]["revision_id"] == "rev-2"
    batch = store.silver / "batches/1"
    batch.mkdir()
    (batch / "metrics.json").write_text(json.dumps({"processed_at": (now + timedelta(seconds=1)).isoformat()}))
    with pytest.raises(ValueError, match="Silver"):
        store.read_active()


def test_corrupt_generation_cannot_be_read_or_reused(candidate_case):
    store, source, _, _, _, _, _ = candidate_case
    generation = publish_fixture(store, source)["generation"]
    pointer = store.pointer.read_bytes()
    target = store.generations / (generation + ".json")
    body = json.loads(target.read_bytes())
    body["candidates"][0]["max_similarity"] = 1.0
    target.write_text(json.dumps(body))
    with pytest.raises(ValueError, match="generation"):
        store.read_active()
    with pytest.raises(ValueError, match="generation"):
        publish_fixture(store, source)
    assert store.pointer.read_bytes() == pointer


@pytest.mark.parametrize("threshold", [0.60, 0.70])
def test_expiry_between_candidate_artifact_sync_and_active_commit_preserves_pointer(candidate_case, monkeypatch,
                                                                                     threshold):
    from analysis import topic_candidates

    store, source, _, _, publish_input, _, now = candidate_case
    ends = now + timedelta(hours=1)
    source.rights.replace(policy(rule(expires_at=ends.isoformat(), permissions=PERMISSIONS)))
    publish_input()
    publish_fixture(store, source)
    pointer = store.pointer.read_bytes()

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return cls.current.astimezone(tz)

    Clock.current = now

    def fsync(path):
        sync(path)
        if path == store.generations:
            Clock.current = ends

    sync = topic_candidates.fsync_directory
    monkeypatch.setattr(topic_candidates, "datetime", Clock)
    monkeypatch.setattr(topic_candidates, "fsync_directory", fsync)
    with pytest.raises(PermissionError):
        publish_fixture(store, source, threshold)
    assert store.pointer.read_bytes() == pointer
