import json
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path

import pytest

from analysis.events import canonical, digest
from analysis.topic_serving_store import binding, publish, read_manifest, stage_table, tables_for, verify_table
from api.topic_serving import TopicServingRepository
from tests.topic_serving_verify import FixtureAuthority


INDUSTRY_REFERENCE = {"generation": "b" * 64}
FEATURES = {"industry": binding("ready", INDUSTRY_REFERENCE), "search": binding("not_ready")}
TABLE = "topic_industries"  # A legitimate empty I01 result.
AS_OF = "2026-01-01T00:00:00+00:00"


class IndustryAuthority(FixtureAuthority):
    def industry(self, generation, parent, industry_generation):
        assert industry_generation == INDUSTRY_REFERENCE["generation"]
        return INDUSTRY_REFERENCE, None


def parent_binding(namespace: str = "active", generation: str = "a" * 64, as_of: str = AS_OF) -> dict:
    return {"dataset": "mock", "namespace": namespace, "g01_settings_id": "1" * 64,
            "topic_gold_generation": generation, "analysis_mode": "backfill" if namespace == "backfill" else "pit",
            "analysis_as_of": as_of, "input_as_of": as_of}


def project(stage: Path, parent: dict) -> dict:
    topic = {"schema_version": 1, "dataset": "mock", "topic_id": "fixture-topic"}
    parent_id = parent["topic_gold_generation"]
    rows = {
        "topics": [{**topic, "generation_id": parent_id, "status": "inactive", "catalog_document_count": 0,
                    "undated_eligible_document_count": 0, "first_dated_window": None}],
        "topic_industry_status": [{**topic, "generation_id": INDUSTRY_REFERENCE["generation"],
                                   "topic_gold_generation": parent_id, "mapping_status": "inactive",
                                   "reason_code": "topic_inactive", "eligible_document_count": 0,
                                   "profile_count": 1, "official_product_count": 33,
                                   "candidate_count": 0, "mapped_count": 0}],
    }
    return {name: stage_table(stage, name, iter(rows.get(name, ()))) for name in sorted(tables_for(FEATURES))}


def publish_fixture(root: Path, parent: dict, check_time: Callable[[], None] | None = None) -> dict:
    return publish(root, parent, FEATURES, lambda stage: project(stage, parent), lambda _: nullcontext(check_time))


def install_v1(root: Path, parent: dict) -> tuple[str, Path]:
    stage = root / "legacy-stage"
    stage.mkdir(mode=0o700)
    tables = {name: verify_table(stage, name, proof) for name, proof in project(stage, parent).items()}
    bound = {"parent": parent, "features": FEATURES, "tables": tables}
    generation = digest(bound)
    manifest = {"schema_version": 1, "generation": generation, "identity": bound,
                "published_at": "2026-01-01T00:00:00+00:00"}
    (stage / "manifest.json").write_bytes(canonical(manifest) + b"\n")
    folder = root / "generations" / generation
    folder.parent.mkdir(mode=0o700)
    stage.rename(folder)
    pointer = {"current": generation, "previous": None, "parent": parent["topic_gold_generation"],
               "analysis_as_of": parent["analysis_as_of"], "input_as_of": parent["input_as_of"]}
    (root / "current.json").write_bytes(canonical(pointer) + b"\n")
    return generation, folder


def test_repair_preserves_legacy_exact_view_and_inflight_response(tmp_path):
    parent = parent_binding()
    generation, legacy = install_v1(tmp_path, parent)
    repo = TopicServingRepository(tmp_path, IndustryAuthority(tmp_path, parent))
    pinned = repo.open_active()
    assert pinned.generation == generation
    assert pinned.read(TABLE)["rows"] == []
    parts = {"core": pinned.overview_part(), "industry": pinned.read_part(TABLE)}

    damaged = legacy / f"{TABLE}.jsonl"
    damaged.write_bytes(b"invalid row\n")
    assert pinned.read(TABLE)["status"] == "corrupt"
    legacy_bytes = {path.name: path.read_bytes() for path in legacy.iterdir()}

    repaired = publish_fixture(tmp_path, parent)

    publication = repaired["publication"]
    assert repaired["generation"] == generation
    assert publication.startswith(f"{generation}-")
    assert not repaired["reused"] and repaired["promoted"]
    head = json.loads((tmp_path / "current.json").read_bytes())
    assert head["schema_version"] == 2
    assert head["current"] == {"generation": generation, "publication": publication}
    assert head["previous"] == {"generation": generation, "publication": None}
    assert {path.name: path.read_bytes() for path in legacy.iterdir()} == legacy_bytes

    active = repo.open_active(allow_fallback=True)
    assert active.publication == publication and not active.fallback
    assert active.read(TABLE)["serving_publication"] == publication
    assert active.read(TABLE)["rows"] == []
    assert repo.open_exact(generation, publication=publication).read(TABLE)["status"] == "ready"
    assert repo.open_exact(generation).read(TABLE)["status"] == "corrupt"
    assert pinned.publication is None
    finalized = pinned.finalize_response(parts)
    assert finalized["status"] == "ready"
    assert finalized["features"] == {"industry": "corrupt"}
    assert set(finalized["parts"]) == {"core"}
    assert finalized["parts"]["core"]["topics"][0]["topic_id"] == "fixture-topic"

    with pytest.raises(ValueError, match="same Topic Serving view"):
        active.finalize_response(parts)

    repaired_pointer = (tmp_path / "current.json").read_bytes()
    reused = publish_fixture(tmp_path, parent)
    assert reused["publication"] == publication and reused["reused"] and not reused["promoted"]
    assert (tmp_path / "current.json").read_bytes() == repaired_pointer
    assert [item.name for item in (tmp_path / "publications").iterdir()] == [publication]

    # The previous reference has the same logical generation, with a valid core and damaged I01.
    (tmp_path / "publications" / publication / "topics.jsonl").write_bytes(b"invalid core\n")
    assert repo.open_active() is None
    assert repo.open_exact(generation, publication=publication) is None
    fallback = repo.open_active(allow_fallback=True)
    assert fallback.generation == generation and fallback.publication is None and fallback.fallback
    assert fallback.overview()["features"]["industry"]["state"] == "corrupt"
    repo.authority.head = "c" * 64
    assert repo.open_active(allow_fallback=True) is None
    assert fallback.overview()["status"] == "unavailable"


def test_healthy_v1_reuse_preserves_manifest_tables_and_pointer(tmp_path):
    parent = parent_binding()
    generation, folder = install_v1(tmp_path, parent)
    before = {path: path.read_bytes() for path in (*folder.iterdir(), tmp_path / "current.json")}

    result = publish_fixture(tmp_path, parent)

    assert result["generation"] == generation and result["publication"] is None
    assert result["reused"] and not result["promoted"]
    assert {path: path.read_bytes() for path in before} == before
    publications = tmp_path / "publications"
    assert not publications.exists() or not list(publications.iterdir())


def test_damaged_v2_publication_receives_a_separate_copy(tmp_path):
    parent = parent_binding()
    first = publish_fixture(tmp_path, parent)
    repo = TopicServingRepository(tmp_path, IndustryAuthority(tmp_path, parent))
    pinned = repo.open_active()
    original = tmp_path / "publications" / first["publication"] / f"{TABLE}.jsonl"
    damaged = b"invalid table\n"
    original.write_bytes(damaged)

    repaired = publish_fixture(tmp_path, parent)

    assert repaired["promoted"] and not repaired["reused"]
    assert repaired["generation"] == first["generation"] and repaired["publication"] != first["publication"]
    assert pinned.read(TABLE)["status"] == "corrupt" and pinned.publication == first["publication"]
    assert repo.open_exact(first["generation"], publication=first["publication"]).read(TABLE)["status"] == "corrupt"
    assert repo.open_active().read(TABLE)["serving_publication"] == repaired["publication"]
    assert original.read_bytes() == damaged


def test_v2_pointer_rejects_a_publication_from_another_generation(tmp_path):
    parent = parent_binding()
    published = publish_fixture(tmp_path, parent)
    path = tmp_path / "current.json"
    head = json.loads(path.read_bytes())
    head["previous"] = head["current"]
    head["current"] = {**head["current"], "generation": "0" * 64}
    path.write_bytes(canonical(head) + b"\n")
    repo = TopicServingRepository(tmp_path, IndustryAuthority(tmp_path, parent))

    assert repo.open_active(allow_fallback=True) is None
    assert repo.open_exact("0" * 64, publication=published["publication"]) is None
    assert repo.open_exact(published["generation"], publication=published["publication"]).read(TABLE)["status"] == "ready"


@pytest.mark.parametrize("failure_check", [1, 2])
def test_repair_keeps_pointer_when_commit_guard_fails(tmp_path, failure_check):
    parent = parent_binding()
    generation, folder = install_v1(tmp_path, parent)
    (folder / f"{TABLE}.jsonl").write_bytes(b"damaged table\n")
    before = (tmp_path / "current.json").read_bytes()
    checks = 0

    def expire():
        nonlocal checks
        checks += 1
        if checks == failure_check:
            raise PermissionError("fixture rights expired")

    with pytest.raises(PermissionError, match="fixture rights expired"):
        publish_fixture(tmp_path, parent, expire)

    assert (tmp_path / "current.json").read_bytes() == before
    publications = tmp_path / "publications"
    installed = list(publications.iterdir()) if publications.exists() else []
    if failure_check == 1:
        assert not installed
    else:
        orphan, = installed
        assert read_manifest(tmp_path, generation, publication=orphan.name)[0] == orphan

    repaired = publish_fixture(tmp_path, parent)
    assert repaired["generation"] == generation and repaired["promoted"]
    assert repaired["reused"] == (failure_check == 2)
    if failure_check == 2:
        assert repaired["publication"] == orphan.name


@pytest.mark.parametrize("namespace", ["active", "pit", "backfill"])
def test_repair_retry_synchronizes_visible_publication_before_promotion(tmp_path, monkeypatch, namespace):
    from analysis import topic_serving_store as store

    parent = parent_binding(namespace)
    generation, legacy = install_v1(tmp_path, parent)
    (legacy / f"{TABLE}.jsonl").write_bytes(b"damaged table\n")
    pointer = tmp_path / "current.json"
    previous = pointer.read_bytes()
    publications = tmp_path / "publications"
    real_sync = store.fsync_directory
    sync_trace = []
    fail = True

    def sync(path):
        sync_trace.append((path, pointer.read_bytes()))
        if path == publications and fail:
            raise OSError("fixture publication directory sync failure")
        real_sync(path)

    monkeypatch.setattr(store, "fsync_directory", sync)
    with pytest.raises(OSError, match="publication directory sync failure"):
        publish_fixture(tmp_path, parent)
    orphan, = publications.iterdir()
    assert pointer.read_bytes() == previous
    contents = {path.name: path.read_bytes() for path in orphan.iterdir()}

    with pytest.raises(OSError, match="publication directory sync failure"):
        publish_fixture(tmp_path, parent)
    assert pointer.read_bytes() == previous
    assert list(publications.iterdir()) == [orphan]

    fail = False
    sync_trace.clear()
    repaired = publish_fixture(tmp_path, parent)
    assert repaired["reused"] and repaired["promoted"]
    assert repaired["generation"] == generation and repaired["publication"] == orphan.name
    assert (orphan, previous) in sync_trace
    assert (publications, previous) in sync_trace
    assert (tmp_path, previous) in sync_trace
    assert (tmp_path, pointer.read_bytes()) in sync_trace
    assert {path.name: path.read_bytes() for path in orphan.iterdir()} == contents
    repo = TopicServingRepository(tmp_path, IndustryAuthority(tmp_path, parent))
    view = repo.open_active() if namespace == "active" else repo.open_archive(parent["topic_gold_generation"])
    assert view.publication == orphan.name and view.read(TABLE)["status"] == "ready"
    assert repo.open_exact(generation).read(TABLE)["status"] == "corrupt"


def test_retry_durably_confirms_head_after_pointer_sync_failure(tmp_path, monkeypatch):
    from analysis import topic_serving_store as store

    parent = parent_binding()
    generation, legacy = install_v1(tmp_path, parent)
    (legacy / f"{TABLE}.jsonl").write_bytes(b"damaged table\n")
    pointer = tmp_path / "current.json"
    previous = pointer.read_bytes()
    real_sync = store.fsync_directory

    def sync(path):
        if path == tmp_path and pointer.read_bytes() != previous:
            raise OSError("fixture pointer directory sync failure")
        real_sync(path)

    with monkeypatch.context() as failed:
        failed.setattr(store, "fsync_directory", sync)
        with pytest.raises(OSError, match="pointer directory sync failure"):
            publish_fixture(tmp_path, parent)
    active = pointer.read_bytes()
    assert active != previous
    publication = json.loads(active)["current"]["publication"]
    synced = []

    def record_sync(path):
        real_sync(path)
        synced.append(path)

    monkeypatch.setattr(store, "fsync_directory", record_sync)
    reused = publish_fixture(tmp_path, parent)
    assert reused["reused"] and not reused["promoted"]
    assert reused["generation"] == generation and reused["publication"] == publication
    assert tmp_path in synced and tmp_path / "publications" in synced
    assert pointer.read_bytes() == active


def test_reused_publication_is_verified_inside_guard(tmp_path):
    from contextlib import contextmanager

    parent = parent_binding()
    published = publish_fixture(tmp_path, parent)
    folder = tmp_path / "publications" / published["publication"]
    pointer = tmp_path / "current.json"
    previous = pointer.read_bytes()

    @contextmanager
    def change_reused_file(_):
        (folder / f"{TABLE}.jsonl").write_bytes(b"damaged table\n")
        yield

    with pytest.raises(ValueError, match="checksum"):
        publish(tmp_path, parent, FEATURES, lambda stage: project(stage, parent), change_reused_file)
    assert pointer.read_bytes() == previous
    repo = TopicServingRepository(tmp_path, IndustryAuthority(tmp_path, parent))
    assert repo.open_active().read(TABLE)["status"] == "corrupt"


@pytest.mark.parametrize("namespace", ["pit", "backfill"])
def test_archive_recovers_older_parent_without_advancing_profile_pointer(tmp_path, namespace):
    old_parent = parent_binding(namespace)
    generation, legacy = install_v1(tmp_path, old_parent)
    (legacy / f"{TABLE}.jsonl").write_bytes(b"damaged table\n")
    latest_parent = parent_binding(namespace, "c" * 64, "2026-01-02T00:00:00+00:00")
    latest = publish_fixture(tmp_path, latest_parent)
    before = (tmp_path / "current.json").read_bytes()
    assert json.loads(before)["previous"] is None

    repaired = publish_fixture(tmp_path, old_parent)

    assert repaired["generation"] == generation and not repaired["promoted"]
    assert (tmp_path / "current.json").read_bytes() == before
    repo = TopicServingRepository(tmp_path, IndustryAuthority(tmp_path, old_parent))
    archive = repo.open_archive(old_parent["topic_gold_generation"])
    assert archive.publication == repaired["publication"]
    assert archive.read(TABLE)["status"] == "ready"
    assert repo.open_exact(generation).read(TABLE)["status"] == "corrupt"

    latest_repo = TopicServingRepository(tmp_path, IndustryAuthority(tmp_path, latest_parent))
    assert latest_repo.open_exact(latest["generation"]) is None
    assert latest_repo.open_archive(latest_parent["topic_gold_generation"]).publication == latest["publication"]
    assert (tmp_path / "current.json").read_bytes() == before
