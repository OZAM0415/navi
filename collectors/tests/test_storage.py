import json
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from nabi_collector import storage
from nabi_collector.models import BronzeRecord, SourceRecord
from nabi_collector.storage import CollectionStorage


DAY = date(2026, 1, 1)


def bronze_record() -> BronzeRecord:
    return BronzeRecord.from_source(
        SourceRecord("news", {"title": "가상 기사"}),
        source="mock",
        collection_id="first",
        collected_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_only_complete_utf8_file_is_published(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    collection = CollectionStorage(tmp_path, "mock", "first")
    rename = storage.os.rename

    def check_before_rename(staged: Path, destination: Path) -> None:
        assert staged.parent == tmp_path / "staging"
        assert destination == collection.bronze_path(DAY)
        assert list((tmp_path / "bronze").rglob("*.*")) == []
        text = staged.read_text(encoding="utf-8")
        assert "가상 기사" in text
        assert text.endswith("\n")
        assert len(text.splitlines()) == 2
        rename(staged, destination)

    monkeypatch.setattr(storage.os, "rename", check_before_rename)
    with collection.lock_source():
        completion = collection.publish_records(DAY, [bronze_record(), bronze_record()])
    assert completion.record_count == 2
    assert collection.bronze_path(DAY).is_file()
    assert not collection.completion_path.exists()
    assert not list(collection.staging_dir.iterdir())


def test_write_failure_keeps_partial_records_out_of_bronze(tmp_path: Path) -> None:
    collection = CollectionStorage(tmp_path, "mock", "first")

    def broken_records() -> Iterator[BronzeRecord]:
        yield bronze_record()
        raise OSError("injected write failure")

    with collection.lock_source(), pytest.raises(OSError):
        collection.publish_records(DAY, broken_records())
    assert not collection.bronze_path(DAY).exists()
    assert not collection.completion_path.exists()
    assert not list(collection.staging_dir.iterdir())


def test_publisher_does_not_replace_existing_file(tmp_path: Path) -> None:
    collection = CollectionStorage(tmp_path, "mock", "first")
    with collection.lock_source():
        collection.publish_records(DAY, [bronze_record()])
        published = collection.bronze_path(DAY)
        before = published.read_bytes()
        with pytest.raises(FileExistsError):
            collection.publish_records(DAY, [bronze_record(), bronze_record()])
    assert published.read_bytes() == before
    assert json.loads(published.read_text(encoding="utf-8"))["collection_id"] == "first"


def test_source_lock_allows_other_sources_but_rejects_same_source(tmp_path: Path) -> None:
    first = CollectionStorage(tmp_path, "mock", "first")
    same_source = CollectionStorage(tmp_path, "mock", "second")
    other_source = CollectionStorage(tmp_path, "other", "first")

    with first.lock_source(), other_source.lock_source():
        with pytest.raises(BlockingIOError), same_source.lock_source():
            pytest.fail("the source is already locked")
    with same_source.lock_source():
        assert not same_source.completion_path.exists()
