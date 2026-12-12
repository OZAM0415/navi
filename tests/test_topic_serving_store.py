from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from analysis.topic_serving_store import (
    CORE_KEYS, PublicationRef, binding, publish, read_manifest, read_table, stage_table,
)


def identity(parent="a"):
    return {
        "dataset": "mock", "namespace": "active", "g01_settings_id": "1" * 64,
        "topic_gold_generation": parent * 64, "analysis_mode": "pit",
        "analysis_as_of": "2026-01-01T00:00:00+00:00", "input_as_of": "2026-01-01T00:00:00+00:00",
    }


def payload(topic="t"):
    return {"topics": [{"topic_id": topic, "score": None, "count": 0}]}


def write(stage, rows):
    return {name: stage_table(stage, name, iter(rows.get(name, ()))) for name in CORE_KEYS}


def put(root, topic="t", parent="a", guard=None):
    return publish(root, identity(parent), {
        "industry": binding("not_ready"), "search": binding("not_ready"),
    }, lambda stage: write(stage, payload(topic)), guard or (lambda _: nullcontext()))


def test_immutable_publish_and_reuse(tmp_path):
    first = put(tmp_path)
    second = put(tmp_path)
    assert first["generation"] == second["generation"] and second["reused"]
    assert first["publication"] == second["publication"]
    path, manifest = read_manifest(tmp_path, first["generation"], first["publication"])
    assert read_table(path, manifest, "topics") == payload()["topics"]


def test_changed_or_omitted_staged_logical_rows_cannot_advance_pointer(tmp_path):
    first = put(tmp_path)
    before = (tmp_path / "current.json").read_bytes()

    def drop(stage):
        expected = write(stage, payload("other"))
        (stage / "topics.jsonl").write_text("")
        return expected

    with pytest.raises(ValueError, match="logical"):
        publish(tmp_path, identity(), {
            "industry": binding("not_ready"), "search": binding("not_ready"),
        }, drop, lambda _: nullcontext())
    assert (tmp_path / "current.json").read_bytes() == before
    assert read_manifest(tmp_path, first["generation"], first["publication"])


@pytest.mark.parametrize("version", [True, 2.0, "2"])
def test_manifest_version_requires_an_integer(tmp_path, version):
    import json
    first = put(tmp_path)
    path = tmp_path / "publications" / first["publication"] / "manifest.json"
    value = json.loads(path.read_bytes())
    path.write_text(json.dumps({**value, "schema_version": version}))
    with pytest.raises(ValueError, match="manifest"):
        read_manifest(tmp_path, first["generation"], first["publication"])



def test_unknown_publisher_is_a_distinct_logical_bucket(tmp_path):
    rows = [{"window_start": "2026-01-01T00:00:00Z", "publisher_id": None, "count": 0},
            {"window_start": "2026-01-01T00:00:00Z", "publisher_id": "known", "count": None}]
    assert stage_table(tmp_path, "corpus_window_publishers", iter(rows))["count"] == 2


def test_staging_mutation_at_guard_cannot_publish(tmp_path):
    previous = put(tmp_path)

    @contextmanager
    def mutate(_):
        stage = next((tmp_path / ".staging").iterdir())
        (stage / "topics.jsonl").write_bytes(b'{"topic_id":"forged","count":0,"score":null}\n')
        yield

    with pytest.raises(ValueError, match="checksum"):
        put(tmp_path, "new", guard=mutate)
    import json
    assert json.loads((tmp_path / "current.json").read_bytes())["current"] == {
        key: previous[key] for key in ("generation", "publication")
    }


def test_unexpected_staged_file_at_guard_cannot_publish(tmp_path):
    previous = put(tmp_path)
    pointer = tmp_path / "current.json"
    before = pointer.read_bytes()

    @contextmanager
    def mutate(_):
        stage, = (tmp_path / ".staging").iterdir()
        (stage / "unexpected").touch()
        yield

    with pytest.raises(ValueError):
        put(tmp_path, "new", guard=mutate)

    assert pointer.read_bytes() == before
    assert {path.name for path in (tmp_path / "publications").iterdir()} == {previous["publication"]}


@pytest.mark.parametrize("after_commit", [False, True], ids=["before-pointer", "after-pointer"])
def test_installed_file_mutation_respects_active_commit(tmp_path, monkeypatch, after_commit):
    from analysis import topic_serving_store as store
    from api.topic_serving import TopicServingRepository
    from tests.topic_serving_verify import FixtureAuthority

    previous = put(tmp_path)
    publications = tmp_path / "publications"
    pointer = tmp_path / "current.json"
    before = pointer.read_bytes()
    real_sync = store.fsync_directory

    def sync(path):
        real_sync(path)
        installed_before_commit = not after_commit and path == publications
        synced_after_commit = after_commit and path == tmp_path and pointer.read_bytes() != before
        if installed_before_commit or synced_after_commit:
            installed, = [entry for entry in publications.iterdir() if entry.name != previous["publication"]]
            (installed / "topics.jsonl").write_bytes(b"")

    monkeypatch.setattr(store, "fsync_directory", sync)

    repo = TopicServingRepository(tmp_path, FixtureAuthority(tmp_path, identity()))
    if after_commit:
        result = put(tmp_path, "new")
        assert result["promoted"] and pointer.read_bytes() != before
        assert repo.open_active() is None
        assert repo.open_active(allow_fallback=True).publication == previous["publication"]
    else:
        with pytest.raises(ValueError, match="checksum"):
            put(tmp_path, "new")
        assert pointer.read_bytes() == before
        assert repo.open_active().publication == previous["publication"]


def test_conflicting_writer_does_not_start_projection(tmp_path):
    import fcntl

    with (tmp_path / ".writer.lock").open("a") as writer:
        fcntl.flock(writer.fileno(), fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            put(tmp_path)
    assert not (tmp_path / "current.json").exists()


def test_duplicate_logical_key_is_rejected_even_if_content_matches(tmp_path):
    with pytest.raises(ValueError, match="Duplicate"):
        stage_table(tmp_path, "topics", iter(payload()["topics"] * 2))


def test_different_same_parent_population_cannot_certify_physical_postings(tmp_path):
    from analysis.events import canonical, digest
    from analysis.topic_serving_inputs import verify_physical_mapping

    document = {"dataset": "mock", "source": "mock", "doc_id": "doc", "revision_id": "rev-1"}
    file = tmp_path / "documents.jsonl"
    file.write_bytes(canonical([document]) + b"\n")
    key = ("mock", "mock", "doc")
    verify_physical_mapping(tmp_path, {"documents": {key: digest(document)}})
    with pytest.raises(ValueError, match="certified Spark exchange"):
        verify_physical_mapping(tmp_path, {"documents": {key: digest({**document, "revision_id": "rev-2"})}})


@pytest.fixture
def publication_clock(tmp_path, monkeypatch):
    from analysis.event_catalog import atomic_json
    from analysis.source_rights import RightsStore
    from analysis.topic_serving_inputs import Authority
    from jobs.batch import topic_gold_inputs, topic_serving
    from tests.test_rights_input import policy, row, rule

    class Clock(datetime):
        now_at = datetime.now(UTC)
        expiry = now_at + timedelta(minutes=1)

        @classmethod
        def now(cls, tz=None):
            return cls.now_at.astimezone(tz)

    # Keep the real Serving and Rights guards and their locks. Only the upstream
    # manifests and the Spark projection are replaced with small synthetic inputs.
    member = row(vector_sha256="fixture-vector-hash")
    rights = RightsStore(tmp_path / "rights.json")
    rules = policy(rule(expires_at=Clock.expiry.isoformat()))
    rights.replace(rules)
    source_root, silver, catalog_root, gold = (tmp_path / name for name in ("input", "silver", "catalog", "gold"))
    for folder in (source_root, silver, catalog_root, gold):
        folder.mkdir()
        (folder / (".batch.lock" if folder == catalog_root else ".writer.lock")).touch()
    input_pointer = source_root / "current.json"
    catalog_pointer = catalog_root / "current.json"
    for path in (input_pointer, catalog_pointer):
        path.touch()
    catalog_manifest = {"schema_version": 1}
    catalog_path = catalog_root / "manifest.json"
    atomic_json(catalog_path, catalog_manifest)
    atomic_json(gold / "current.json", {"current": "a" * 64, "previous": None})
    source = SimpleNamespace(root=source_root, pointer=input_pointer, rights=rights, _read=lambda _: ({}, [member]),
                             eligibility=rights.load, policy_lock=rights.locked, legacy_policy_paths=(rights.path,))
    catalog = SimpleNamespace(root=catalog_root, pointer=catalog_pointer, pointers=lambda: {"current": "catalog"},
                              path=lambda _: catalog_path, read=lambda _: catalog_manifest)
    inputs = topic_gold_inputs.Inputs(silver, tmp_path / "collections", source, catalog)
    capture = {"rights": rules, "input_as_of": Clock.now_at.isoformat(), "topic_input_generation": "input",
               "topic_catalog_generation": "catalog", "profile": {
                   "scoring": {"sources": ["mock"], "window_seconds": 3600, "report_windows": 1,
                               "baseline_windows": 1, "min_baseline_windows": 1, "min_baseline_documents": 1,
                               "persistence_windows": 1, "allowed_lateness_seconds": 0, "volume_cap": 100,
                               "growth_prior": 4}, "collections": {"mock": {"scope": "fixture", "mode": "live"}},
               }}
    common = identity()

    class FixtureAuthority(Authority):
        def directory(self, root):
            return root

        def parent(self, generation):
            return {"input_capture": capture}, {**common, "topic_gold_generation": generation}

        def pinned(self, parent):
            return [], [member], catalog_manifest

    monkeypatch.setattr(topic_gold_inputs, "datetime", Clock)
    monkeypatch.setattr(topic_gold_inputs.Inputs, "current_input", lambda *args, **kwargs: ({"generation": "input"}, [member], []))
    monkeypatch.setattr(topic_serving, "project", lambda _, __, stage, *args: (write(stage, payload("new")), {}))
    authority = FixtureAuthority(inputs, gold, "pit", True)
    return Clock, authority, common, rights.load().generation


@pytest.mark.parametrize("boundary", ["pointer-preparation", "generation-sync", "pointer-sync", "archive-sync"])
def test_publication_rights_expiry_respects_commit_point(tmp_path, monkeypatch, publication_clock, boundary):
    import fcntl

    from analysis import event_catalog, topic_serving_store as store
    from api.topic_serving import TopicServingRepository
    from jobs.batch.topic_serving import publish_read_model

    clock, authority, common, rights_generation = publication_clock
    root = tmp_path / "serving"
    if boundary == "archive-sync":
        common["analysis_as_of"] = "2025-12-31T00:00:00+00:00"
        common["input_as_of"] = common["analysis_as_of"]
    previous = put(root, "old", parent="d" if boundary == "archive-sync" else "a")
    before = (root / "current.json").read_bytes()
    real_sync = store.fsync_directory
    real_canonical = event_catalog.canonical

    def sync(path):
        real_sync(path)
        pointer_synced = boundary == "pointer-sync" and path == root and (root / "current.json").read_bytes() != before
        if pointer_synced:
            inputs = authority.inputs
            for lock in (root / ".writer.lock", authority.gold_dir / ".writer.lock", inputs.silver / ".writer.lock",
                         inputs.catalog.root / ".batch.lock", inputs.source.root / ".writer.lock",
                         inputs.source.rights.path.with_name(".rights.json.lock")):
                with lock.open("rb") as handle, pytest.raises(BlockingIOError):
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (boundary in ("generation-sync", "archive-sync") and path == root / "publications") or pointer_synced:
            clock.now_at = clock.expiry

    def canonical(value):
        if boundary == "pointer-preparation" and {"current", "analysis_as_of"} <= value.keys():
            clock.now_at = clock.expiry
        return real_canonical(value)

    monkeypatch.setattr(store, "fsync_directory", sync)
    monkeypatch.setattr(event_catalog, "canonical", canonical)

    if boundary in ("pointer-preparation", "generation-sync"):
        with pytest.raises(PermissionError, match="rights boundary"):
            publish_read_model(None, authority, root, "a" * 64)
        assert (root / "current.json").read_bytes() == before
        if boundary == "pointer-preparation":
            assert {path.name for path in (root / "publications").iterdir()} == {previous["publication"]}
        else:
            installed, = {path.name for path in (root / "publications").iterdir()} - {previous["publication"]}
            installed_generation = installed.split("-")[0]
            assert TopicServingRepository(root, authority).open_exact(installed_generation, publication=installed) is None
    else:
        result = publish_read_model(None, authority, root, "a" * 64)
        assert not result["reused"]
        assert result["promoted"] == (boundary == "pointer-sync")
        if result["promoted"]:
            assert store.pointer(root)["current"] == PublicationRef(result["generation"], result["publication"])
            assert store.pointer(root)["previous"] == PublicationRef(previous["generation"], previous["publication"])
        else:
            assert (root / "current.json").read_bytes() == before
        assert read_manifest(root, result["generation"], result["publication"])
        assert TopicServingRepository(root, authority).open_exact(
            result["generation"], publication=result["publication"],
        ) is None
    assert authority.inputs.source.rights.load().generation == rights_generation
    if boundary == "generation-sync":
        rights = authority.inputs.source.rights
        renewed = [{**rule, "expires_at": None} for rule in rights.load().policies]
        rights.replace({"schema_version": 1, "policies": renewed})
        result = publish_read_model(None, authority, root, "a" * 64)
        assert (result["generation"], result["publication"]) == (installed_generation, installed)
        assert result["reused"] and result["promoted"]
        assert store.pointer(root)["current"] == PublicationRef(installed_generation, installed)


def test_serving_read_still_checks_expiry_on_guard_exit(publication_clock):
    clock, authority, common, rights_generation = publication_clock
    generation = common["topic_gold_generation"]
    parent, _ = authority.parent(generation)
    with pytest.raises(PermissionError, match="rights boundary"):
        with authority.guard(generation, parent, active=True) as rights:
            assert rights.generation == rights_generation
            clock.now_at = clock.expiry
