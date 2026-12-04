import errno
import json
import os
import subprocess
import sys
from datetime import UTC, date, datetime, tzinfo
from pathlib import Path

import pytest

from nabi_collector import runner, storage
from nabi_collector.runner import run_collection
from nabi_collector.sources import MockCollector
from nabi_collector.storage import CollectionStorage, StorageConflict


PROJECT = Path(__file__).resolve().parents[1]


def invoke_cli(data_dir: Path, collection_id: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "nabi_collector", "--source", "mock", "--collection-id", collection_id],
        cwd=PROJECT,
        env={**os.environ, "NABI_DATA_DIR": str(data_dir)},
        capture_output=True,
        text=True,
        timeout=10,
    )


def test_mock_cli_publishes_and_retry_preserves_existing_file(tmp_path: Path) -> None:
    first = invoke_cli(tmp_path, "test-run")
    assert first.returncode == 0, first.stderr
    summary = json.loads(first.stdout)
    assert summary["status"] == "published"
    assert summary["record_count"] == 2

    date_partition = f"ingest_date={summary['ingest_date']}"
    published = tmp_path / "bronze/v1/source=mock" / date_partition / "test-run.jsonl"
    original = published.read_bytes()
    modified_at = published.stat().st_mtime_ns
    records = [json.loads(line) for line in original.decode("utf-8").splitlines()]
    assert [record["record_type"] for record in records] == ["news", "video"]
    for record in records:
        identity = (record["schema_version"], record["source"], record["collection_id"])
        assert identity == (1, "mock", "test-run")
        assert (record["target_region"], record["language"]) == ("KR", "ko")
        assert record["collected_at"].endswith("Z")
        assert "별빛시" in json.loads(record["payload"])["title"]

    completion_file = tmp_path / "state/v1/mock/test-run.json"
    assert json.loads(completion_file.read_text(encoding="utf-8")) == {
        "ingest_date": summary["ingest_date"], "record_count": 2,
    }
    repeated = invoke_cli(tmp_path, "test-run")
    assert repeated.returncode == 0, repeated.stderr
    assert json.loads(repeated.stdout)["status"] == "already_completed"
    assert list((tmp_path / "bronze").rglob("*.jsonl")) == [published]
    assert published.read_bytes() == original
    assert published.stat().st_mtime_ns == modified_at


def test_cli_rejects_unsafe_id_and_does_not_log_input(tmp_path: Path) -> None:
    failed = invoke_cli(tmp_path, "../unsafe")
    assert failed.returncode == 1
    assert failed.stdout == ""
    assert json.loads(failed.stderr)["event"] == "collection_failed"
    assert "unsafe" not in failed.stderr
    assert not list(tmp_path.iterdir())


def test_bronze_write_failure_leaves_no_completion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rename = storage.os.rename

    def out_of_space(staged: Path, destination: Path) -> None:
        if destination.suffix == ".jsonl":
            raise OSError(errno.ENOSPC, "injected failure")
        rename(staged, destination)

    monkeypatch.setattr(storage.os, "rename", out_of_space)
    with pytest.raises(OSError) as failure:
        run_collection(MockCollector(), tmp_path, "test-run")
    assert failure.value.errno == errno.ENOSPC
    assert not (tmp_path / "state/v1/mock/test-run.json").exists()
    assert not list((tmp_path / "bronze").rglob("*.jsonl"))
    assert not list((tmp_path / "staging").iterdir())

    monkeypatch.setattr(storage.os, "rename", rename)
    assert run_collection(MockCollector(), tmp_path, "test-run").status == "published"


def test_recovers_published_batch_after_state_failure_and_utc_rollover(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FrozenDatetime(datetime):
        current = datetime(2026, 1, 1, 23, 59, tzinfo=UTC)

        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:
            assert tz is UTC
            return cls.current

    rename = storage.os.rename

    def fail_state_write(staged: Path, destination: Path) -> None:
        if destination.suffix == ".json":
            raise OSError("injected state write failure")
        rename(staged, destination)

    with monkeypatch.context() as initial_run:
        initial_run.setattr(runner, "datetime", FrozenDatetime)
        initial_run.setattr(storage.os, "rename", fail_state_write)
        with pytest.raises(OSError):
            run_collection(MockCollector(), tmp_path, "recover-run")

    (published,) = (tmp_path / "bronze").rglob("*.jsonl")
    assert published.parent.name == "ingest_date=2026-01-01"
    assert not (tmp_path / "state/v1/mock/recover-run.json").exists()

    FrozenDatetime.current = datetime(2026, 1, 2, tzinfo=UTC)
    monkeypatch.setattr(runner, "datetime", FrozenDatetime)
    mock = MockCollector()

    def fail_if_collected() -> None:
        pytest.fail("recovery must reuse the published file")

    monkeypatch.setattr(mock, "collect", fail_if_collected)
    recovered = run_collection(mock, tmp_path, "recover-run")
    assert recovered.status == "recovered"
    assert recovered.completion.ingest_date.isoformat() == "2026-01-01"
    assert recovered.completion.record_count == 2
    assert list((tmp_path / "bronze").rglob("*.jsonl")) == [published]
    assert run_collection(mock, tmp_path, "recover-run").status == "already_completed"


def test_missing_file_for_existing_completion_is_a_conflict(tmp_path: Path) -> None:
    result = run_collection(MockCollector(), tmp_path, "test-run")
    collection = CollectionStorage(tmp_path, "mock", "test-run")
    collection.bronze_path(result.completion.ingest_date).unlink()
    with pytest.raises(StorageConflict):
        run_collection(MockCollector(), tmp_path, "test-run")


def test_inaccessible_old_partition_does_not_trigger_republication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    collection = CollectionStorage(tmp_path, "mock", "test-run")
    older_file = collection.bronze_path(date(2026, 1, 1))
    older_file.parent.mkdir(parents=True)
    lstat = Path.lstat

    def deny_access(path: Path) -> os.stat_result:
        if path == older_file:
            raise PermissionError(errno.EACCES, "injected read failure")
        return lstat(path)

    monkeypatch.setattr(Path, "lstat", deny_access)
    with pytest.raises(PermissionError):
        run_collection(MockCollector(), tmp_path, "test-run")
    assert not collection.completion_path.exists()
    assert not collection.staging_dir.exists()
