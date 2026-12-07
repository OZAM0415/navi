import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest

from collectors.nabi_collector import runner
from collectors.nabi_collector.sources import MockCollector
from jobs.batch.collection_coverage import measure
from test_collection_coverage import EVIDENCE, WINDOW


def test_topic_coverage_excludes_future_completion(tmp_path):
    from jobs.batch.topic_gold_inputs import capture_window

    runner.run_collection(MockCollector(), tmp_path, "sample", window=WINDOW, completeness_ref=EVIDENCE)
    start = next(tmp_path.glob("collection-runs/**/started.json"))
    started = datetime.fromisoformat(json.loads(start.read_bytes())["started_at"])
    finished = start.with_name("finished.json")
    end = json.loads(finished.read_bytes())
    end["finished_at"] = (started + timedelta(seconds=10)).isoformat()
    finished.write_text(json.dumps(end))
    cutoff = started + timedelta(seconds=1)
    assert measure(tmp_path, WINDOW, at=cutoff)["status"] == "complete"
    assert capture_window(tmp_path, WINDOW, cutoff)["status"] == "unknown"
    assert capture_window(tmp_path, WINDOW, cutoff + timedelta(seconds=10))["observed_count"] == 2


def test_capture_time_and_pointer_modes():
    from jobs.batch.topic_gold_inputs import cutoff_for_capture

    capture = {"input_as_of": "2026-12-07T12:00:00Z", "analysis_as_of": "2026-12-07T11:00:00Z", "active": False}
    with pytest.raises(ValueError, match="PIT evidence"):
        cutoff_for_capture(capture, "pit", False)
    assert cutoff_for_capture(capture, "backfill", False).hour == 11
    with pytest.raises(ValueError, match="active"):
        cutoff_for_capture(capture, "backfill", True)


def test_publication_interruption_and_rights_fallback(tmp_path, monkeypatch):
    from jobs.batch import topic_gold_publication as store

    allowed = set()

    @contextmanager
    def verify(identity):
        if identity["input_as_of"] not in allowed:
            raise PermissionError("rights no longer allow this generation")
        yield

    def write(stage, generation):
        for table in store.TABLES:
            path = stage / table
            path.mkdir()
            (path / "part-0.parquet").write_bytes((generation + table).encode())
            (path / "_SUCCESS").touch()
        return {table: {"schema": {"type": "struct", "fields": []}, "row_count": 1} for table in store.TABLES}

    older = {"analysis_as_of": "2026-12-07T10:00:00Z", "input_as_of": "2026-12-07T10:00:00Z"}
    newer = {"analysis_as_of": "2026-12-07T11:00:00Z", "input_as_of": "2026-12-07T11:00:00Z"}
    allowed.update((older["input_as_of"], newer["input_as_of"]))
    first = store.publish(tmp_path, older, write, verify)["generation"]
    with monkeypatch.context() as patch:
        original = store.atomic_json

        def interrupted(path, data):
            if path.name == "current.json":
                raise OSError("pointer boundary")
            original(path, data)

        patch.setattr(store, "atomic_json", interrupted)
        with pytest.raises(OSError, match="pointer boundary"):
            store.publish(tmp_path, newer, write, verify)
    assert store.read_current(tmp_path, verify)["manifest"]["generation"] == first
    second = store.publish(tmp_path, newer, write, verify)
    assert second["reused"] and second["promoted"]
    item = tmp_path / "generations" / second["generation"] / store.TABLES[0] / "part-0.parquet"
    item.write_bytes(b"corrupt")
    fallback = store.read_current(tmp_path, verify)
    assert fallback["manifest"]["generation"] == first and fallback["previous"]
    allowed.clear()
    assert store.read_current(tmp_path, verify) is None


def test_publication_locks_and_partial_stage(tmp_path):
    import fcntl

    from jobs.batch import topic_gold_publication as store

    @contextmanager
    def verify(_):
        yield

    def failed(stage, _):
        (stage / "topics").mkdir()
        raise OSError("disk full")

    with (tmp_path / ".writer.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            store.publish(tmp_path, {}, failed, verify)
    with pytest.raises(OSError, match="disk full"):
        store.publish(tmp_path, {}, failed, verify)
    assert not (tmp_path / "current.json").exists()


def test_topic_coverage_conflicting_positive_files_without_provider_hash(tmp_path):
    from jobs.batch.topic_gold_inputs import capture_window

    for collection in ("sample-one", "sample-two"):
        runner.run_collection(MockCollector(), tmp_path, collection, window=WINDOW, completeness_ref=EVIDENCE)
    report = capture_window(tmp_path, WINDOW, datetime.now(UTC))
    assert (report["status"], report["observed_count"]) == ("unknown", None)


def test_post_replace_sync_error_reuses_the_actual_commit(tmp_path, monkeypatch):
    from jobs.batch import topic_gold_publication as store

    @contextmanager
    def verify(_):
        yield

    def write(stage, _):
        for table in store.TABLES:
            directory = stage / table
            directory.mkdir()
            (directory / "part-0.parquet").write_bytes(b"fixture")
            (directory / "_SUCCESS").touch()
        return {table: {"schema": {"type": "struct", "fields": []}, "row_count": 1} for table in store.TABLES}

    identity = {"analysis_as_of": "2026-12-07T10:00:00Z", "input_as_of": "2026-12-07T10:00:00Z"}
    with monkeypatch.context() as patch:
        original = store.fsync_directory

        def sync(path):
            if path == tmp_path:
                raise OSError("pointer sync interrupted")
            original(path)

        patch.setattr(store, "fsync_directory", sync)
        with pytest.raises(OSError, match="pointer sync interrupted"):
            store.publish(tmp_path, identity, write, verify)
    result = store.publish(tmp_path, identity, write, verify)
    assert result["reused"] and not result["promoted"]
    assert store.read_current(tmp_path, verify)["manifest"]["generation"] == result["generation"]


def test_catalog_counts_require_current_rights_even_without_time_field():
    from jobs.batch.topic_gold_inputs import current_rights
    from test_rights_input import policy, row, rule
    from analysis.source_rights import RightsSnapshot
    from types import SimpleNamespace

    historical = policy(rule())
    snapshot = {
        "rights": historical, "input_as_of": "2026-12-07T10:00:00Z",
        "topic_input_generation": "old",
        "profile": {"scoring": {"sources": ["mock"], "window_seconds": 3600, "report_windows": 1,
                               "baseline_windows": 1, "min_baseline_windows": 1, "min_baseline_documents": 1,
                               "persistence_windows": 1, "allowed_lateness_seconds": 0, "volume_cap": 100,
                               "growth_prior": 4}, "collections": {"mock": {"scope": "fixture", "mode": "live"}}},
    }

    @contextmanager
    def stable():
        yield

    inputs = SimpleNamespace(
        stable_heads=stable, current_input=lambda _: ({"generation":"new"}, [], []),
        source=SimpleNamespace(_read=lambda _: ({}, [row(vector_sha256="fixture-vector-hash")]),
                               rights=SimpleNamespace(load=lambda: RightsSnapshot.parse(policy(rule(revoked=True))))),
    )
    with pytest.raises(PermissionError, match="catalog contribution"):
        with current_rights(inputs, {"input_capture": snapshot}):
            pytest.fail("Revoked document remained in a catalog count")
