import fcntl
from contextlib import contextmanager

import pytest

from analysis.events import digest
from analysis.topic_search import build_indexes
from analysis.topic_search_store import publish, select
from analysis.tests.test_topic_search import FIXTURE, SPACE, overlap, vector

PARENT = digest("parent")


def inputs(offset=1, parent=PARENT):
    capture = {"available_at": "2026-01-01T00:00:00+00:00"}
    identity = {"dataset": "mock", "analysis_as_of": f"2026-01-0{offset}T00:00:00+00:00",
                "input_as_of": f"2026-01-0{offset}T00:00:00+00:00", "topic_gold_generation": parent,
                "search_available_at": capture["available_at"], "search_capture_sha256": digest(capture),
                "embedding_space": vars(SPACE)}
    return identity, capture


@contextmanager
def allowed(item, capture, indexes):
    assert item["bindings"]["search_capture_sha256"] == digest(capture)
    yield


def build(root, offset=1, parent=PARENT):
    return publish(root, *inputs(offset, parent), build_indexes(SPACE, *overlap()), digest("snapshot"), allowed)


def test_archived_lookup_and_corrupt_candidate_isolated(tmp_path):
    root = tmp_path / "history"
    first, second, third = [build(root, offset) for offset in (1, 2, 3)]
    pointer = (root / "current.json").read_bytes()
    assert select(root, PARENT, allowed, publication=first["publication"]).publication == first["publication"]
    last_folder = root / "publications" / third["publication"]
    (last_folder / "capture.json").write_text("{")
    assert select(root, PARENT, allowed, publication=third["publication"]) is None
    latest = select(root, PARENT, allowed, active=True)
    assert latest.publication == second["publication"] and latest.fallback
    assert select(root, PARENT, allowed).publication == second["publication"]
    assert select(root, digest("different"), allowed) is None
    assert build(root)["publication"] == first["publication"]
    assert (root / "current.json").read_bytes() == pointer


@pytest.mark.parametrize("bad_file", ["manifest.json", "topics.faiss", "documents.jsonl", "topic_documents.jsonl"])
def test_corrupt_artifact_cannot_substitute_exact_and_can_rebuild(tmp_path, bad_file):
    root = tmp_path / "history"
    built = build(root)
    (root / "publications" / built["publication"] / bad_file).write_text("damaged")
    assert select(root, PARENT, allowed, publication=built["publication"]) is None
    assert select(root, PARENT, allowed, active=True) is None
    rebuilt = build(root)
    assert rebuilt["generation"] == built["generation"] and rebuilt["publication"] != built["publication"]
    assert select(root, PARENT, allowed, generation=built["generation"]).publication == rebuilt["publication"]


def test_active_pointer_failure_and_cross_parent_fallback(tmp_path):
    root = tmp_path / "history"
    prior = build(root, parent=digest("older"))
    current = build(root, 2)
    (root / "publications" / current["publication"] / "capture.json").write_text("{")
    assert select(root, PARENT, allowed, active=True) is None
    (root / "current.json").write_text("{")
    assert select(root, PARENT, allowed, active=True) is None
    assert select(root, digest("older"), allowed, publication=prior["publication"]) is not None


def test_lock_and_no_results_when_current_rights_are_lost(tmp_path):
    root = tmp_path / "history"
    built = build(root)
    selected = select(root, PARENT, allowed, active=True)

    @contextmanager
    def denied(item, capture, indexes):
        raise PermissionError("expired")
        yield

    assert selected.query(denied, SPACE, "documents", vector(FIXTURE["query"]), 3)["status"] == "unavailable"
    assert selected.query(allowed, SPACE, "documents", vector(FIXTURE["query"]), 3)["publication"] == built["publication"]
    with (root / ".writer.lock").open("a") as writer:
        fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            build(root, 2)


@pytest.mark.parametrize("fault_at", ["payload", "pointer"])
def test_interrupted_publish_reuses_complete_orphan_and_preserves_pointer(tmp_path, monkeypatch, fault_at):
    from analysis import topic_search_store as store

    root = tmp_path / "history"
    build(root)
    before = (root / "current.json").read_bytes()
    if fault_at == "payload":
        real = store.write_payloads

        def fail(stage, indexes, capture):
            real(stage, indexes, capture)
            raise OSError("after payload")

        monkeypatch.setattr(store, "write_payloads", fail)
    else:
        real = store.atomic_json

        def fail(path, value):
            if path.name == "current.json":
                raise OSError("before pointer")
            real(path, value)

        monkeypatch.setattr(store, "atomic_json", fail)
    with pytest.raises(OSError):
        build(root, 2)
    assert (root / "current.json").read_bytes() == before
    assert select(root, PARENT, allowed, active=True).manifest["generation"] == build(root)["generation"]
    monkeypatch.undo()
    retried = build(root, 2)
    assert retried["reused"] is (fault_at == "pointer")
    assert select(root, PARENT, allowed, active=True).publication == retried["publication"]


def test_rejects_symlink_even_when_it_has_a_valid_publication_name(tmp_path):
    root = tmp_path / "history"
    built = build(root)
    location = root / "publications"
    alias = f'{built["generation"]}-fakefake'
    (location / alias).symlink_to(location / built["publication"], target_is_directory=True)
    assert select(root, PARENT, allowed, publication=alias) is None


def test_recover_from_valid_json_with_malformed_files_mapping(tmp_path):
    import json

    root = tmp_path / "history"
    prior, broken = build(root), build(root, 2)
    path = root / "publications" / broken["publication"] / "manifest.json"
    item = json.loads(path.read_bytes())
    item["files"] = list(item["files"])
    path.write_text(json.dumps(item))
    assert select(root, PARENT, allowed, publication=broken["publication"]) is None
    assert select(root, PARENT, allowed, active=True).publication == prior["publication"]


def test_publish_retains_first_rights_eligible_previous(tmp_path):
    root = tmp_path / "history"
    prior = build(root)
    build(root, 2)

    @contextmanager
    def guard(identity, capture, indexes):
        if identity["bindings"]["analysis_as_of"].startswith("2026-01-02"):
            raise PermissionError("middle generation lost search rights")
        yield

    newest = publish(root, *inputs(3), build_indexes(SPACE, *overlap()), digest("snapshot"), guard)
    (root / "publications" / newest["publication"] / "capture.json").write_text("{")
    assert select(root, PARENT, guard, active=True).publication == prior["publication"]


@pytest.mark.parametrize("artifact", ["capture.json", "manifest.json"])
def test_damage_does_not_promote_an_older_report(tmp_path, artifact):
    root = tmp_path / "history"
    build(root, 1)
    newest = build(root, 3)
    location = root / "publications" / newest["publication"]
    (location / artifact).write_text("{")
    pointer = (root / "current.json").read_bytes()
    assert build(root, 2)["promoted"] is False
    assert (root / "current.json").read_bytes() == pointer


def test_cached_search_checks_expiry_for_a_nonrepresentative_contributor(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    from analysis.source_rights import RightsSnapshot
    from jobs.batch import topic_search
    from types import SimpleNamespace

    early = datetime(2026, 1, 2, tzinfo=UTC)
    end = datetime(2026, 1, 3, tzinfo=UTC)
    topics, docs, links = overlap()
    members = [vars(ref) for ref, _ in docs]
    joined = {row["doc_id"]: row for row in members}
    catalog = {
        "topics": [{"topic_id": ref.topic_id, "centroid": vector_value, "status": "active",
                    "eligible_count": sum(link[0] == ref.topic_id for link in links),
                    "representative": {"doc_id": "A"}} for ref, vector_value in topics],
        "members": [{"topic_id": link[0], "document": joined[link[3]]} for link in links],
    }
    base = {"dataset": "mock", "effective_from": early.isoformat(), "expires_at": None,
            "evidence_ref": "fixture/search", "permissions": {"index_search": ["vector"]}}
    raw_rights = {"schema_version": 1, "policies": [
        {**base, "source": "mock", "policy_id": "mock"},
        {**base, "source": "alternate", "policy_id": "alternate", "expires_at": end.isoformat()},
    ]}
    rights = RightsSnapshot.parse(raw_rights)
    parent = {"input_as_of": early.isoformat(), "input_capture": {"rights": raw_rights}}

    @contextmanager
    def upstream(parent, *, require_head):
        # Fix upstream eligibility to exercise the F01-specific check using the same real policy object.
        yield rights

    binding, capture = inputs(2)
    scope = SimpleNamespace(pinned=lambda _: ([], members, catalog), bindings=lambda *_: binding, guard=upstream)
    times = iter([early, end])

    class TestClock:
        @staticmethod
        def now(tz):
            return next(times)

    publish(tmp_path / "search", binding, capture, build_indexes(SPACE, topics, docs, links), digest("snapshot"), allowed)
    selection = select(tmp_path / "search", PARENT, allowed, active=True)
    monkeypatch.setattr(topic_search, "datetime", TestClock)
    reader = topic_search.SearchReader(selection, topic_search.candidate_guard(scope, parent, require_head=True))
    assert reader.search(SPACE, "topics", vector([1, 0]), 2)["status"] == "ready"
    assert reader.search(SPACE, "topics", vector([1, 0]), 2)["status"] == "unavailable"


@pytest.mark.parametrize("version", [True, False, 1.0, "1", None, "missing", 2])
def test_manifest_version_is_strict_and_candidate_local(tmp_path, version):
    import json

    root = tmp_path / "history"
    prior, current = build(root), build(root, 2)
    path = root / "publications" / current["publication"] / "manifest.json"
    manifest = json.loads(path.read_bytes())
    if version == "missing":
        manifest.pop("schema_version")
    else:
        manifest["schema_version"] = version
    path.write_text(json.dumps(manifest))
    assert select(root, PARENT, allowed, publication=current["publication"]) is None
    assert select(root, PARENT, allowed, generation=current["generation"]) is None
    fallback = select(root, PARENT, allowed, active=True)
    assert fallback.publication == prior["publication"] and fallback.fallback
    assert select(root, PARENT, allowed).publication == prior["publication"]
    (root / "publications" / prior["publication"] / "manifest.json").write_text("{}")
    assert select(root, PARENT, allowed, active=True) is None


def test_same_logical_index_has_distinct_physical_publication_for_new_exchange_proof(tmp_path):
    root = tmp_path / "history"
    first = build(root)
    replacement_digest = digest("recovered snapshot")
    second = publish(root, *inputs(), build_indexes(SPACE, *overlap()), replacement_digest, allowed)
    assert second["generation"] == first["generation"]
    assert second["publication"] != first["publication"]
    exact = select(root, PARENT, allowed, publication=second["publication"])
    assert exact.manifest["snapshot_sha256"] == replacement_digest
    assert select(root, PARENT, allowed, publication=first["publication"]).manifest["snapshot_sha256"] == digest("snapshot")
    repeated = publish(root, *inputs(), build_indexes(SPACE, *overlap()), replacement_digest, allowed)
    assert repeated["publication"] == second["publication"] and repeated["reused"]
