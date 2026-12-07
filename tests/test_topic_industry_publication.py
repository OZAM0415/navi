from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import fcntl
import pytest

from analysis.event_catalog import atomic_json
from analysis.events import digest
from jobs.batch import topic_industry_publication as publication
from jobs.batch.topic_industry_gold import verify_availability


def proof(gold: str, stamp: str = "2026-12-01T01:00:00+00:00") -> dict:
    return {"topic_gold_generation": gold, "analysis_as_of": stamp, "input_as_of": stamp,
            "industry_available_at": stamp}


def writer(stage: Path, generation: str) -> dict:
    tables = {}
    for name in publication.TABLES:
        folder = stage / name
        folder.mkdir()
        (folder / "_SUCCESS").touch()
        (folder / "part-0.parquet").write_bytes(generation.encode())
        tables[name] = {"row_count": 0, "schema": {}}
    return tables


def guard_for(gold: str, revoked: set | None = None):
    @contextmanager
    def guard(identity):
        if identity["topic_gold_generation"] != gold or digest(identity) in (revoked or ()):
            raise PermissionError("Upstream is different or rights expired")
        yield
    return guard


def test_idempotency_partial_and_already_renamed_recovery(tmp_path, monkeypatch):
    identity = proof("g01")
    guard = guard_for("g01")

    def partial(stage, generation):
        (stage / "half.parquet").touch()
        raise OSError("interrupted write")

    with pytest.raises(OSError, match="interrupted write"):
        publication.publish(tmp_path, identity, partial, guard)
    assert publication.read_current(tmp_path, guard) is None

    original = publication.atomic_json

    def fail_before_pointer(path, value):
        if path.name == "current.json":
            raise OSError("pointer unavailable")
        original(path, value)

    with monkeypatch.context() as patch:
        patch.setattr(publication, "atomic_json", fail_before_pointer)
        with pytest.raises(OSError, match="pointer unavailable"):
            publication.publish(tmp_path, identity, writer, guard)
    assert publication.read_current(tmp_path, guard) is None
    result = publication.publish(tmp_path, identity, writer, guard)
    assert result["reused"] and result["promoted"]
    assert publication.publish(tmp_path, identity, writer, guard)["reused"]
    assert publication.read_current(tmp_path, guard)["manifest"]["generation"] == digest(identity)


def test_uncertain_pointer_rechecks_actual_commit_and_short_lock(tmp_path, monkeypatch):
    identity = proof("g01")
    guard = guard_for("g01")

    def fail_after_pointer(path, value):
        atomic_json(path, value)
        if path.name == "current.json":
            raise OSError("sync failed after replace")

    with monkeypatch.context() as patch:
        patch.setattr(publication, "atomic_json", fail_after_pointer)
        with pytest.raises(OSError, match="after replace"):
            publication.publish(tmp_path, identity, writer, guard)
    assert publication.read_current(tmp_path, guard)["manifest"]["generation"] == digest(identity)
    assert publication.publish(tmp_path, identity, writer, guard)["reused"]
    with (tmp_path / ".writer.lock").open("rb") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            publication.publish(tmp_path, identity, writer, guard)


def test_fallback_checks_files_exact_g01_and_current_rights(tmp_path):
    # Both receipts predate the same G01 capture. Upstream times are identical.
    first = {**proof("g01"), "industry_available_at": "2026-12-01T00:01:00+00:00"}
    second = {**proof("g01"), "industry_available_at": "2026-12-01T00:02:00+00:00"}
    for item in (first, second):
        publication.publish(tmp_path, item, writer, guard_for("g01"))
    table = publication.TABLES[0]
    assert publication.read_current(tmp_path, guard_for("g01"))["manifest"]["generation"] == digest(second)
    (tmp_path / "generations" / digest(second) / table / "part-0.parquet").write_bytes(b"damaged")
    result = publication.read_current(tmp_path, guard_for("g01"))
    assert result["previous"] and result["manifest"]["generation"] == digest(first)
    assert publication.read_current(tmp_path, guard_for("new-g01")) is None
    assert publication.read_current(tmp_path, guard_for("g01", {digest(first)})) is None


def test_pit_requires_industry_evidence_by_upstream_cutoff():
    cutoff = datetime(2026, 12, 1, 1, tzinfo=UTC).isoformat()
    later = datetime(2026, 12, 1, 2, tzinfo=UTC).isoformat()
    verify_availability({"analysis_mode": "pit", "input_as_of": cutoff}, {"available_at": cutoff})
    with pytest.raises(ValueError, match="PIT"):
        verify_availability({"analysis_mode": "pit", "input_as_of": cutoff}, {"available_at": later})
    verify_availability({"analysis_mode": "backfill", "input_as_of": cutoff}, {"available_at": later})


def test_manifest_schema_and_count_are_bound_to_checksummed_tables(tmp_path):
    import json

    identity = proof("g01")
    result = publication.publish(tmp_path, identity, writer, guard_for("g01"))
    path = tmp_path / "generations" / result["generation"] / "manifest.json"
    manifest = json.loads(path.read_bytes())
    manifest["tables"][publication.TABLES[0]]["row_count"] += 1
    atomic_json(path, manifest)
    with pytest.raises(ValueError, match="manifest"):
        publication.read_generation(tmp_path, result["generation"])
