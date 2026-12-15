"""Fail closed at both the cold and cached Topic search boundaries."""
import json
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest

from analysis.events import digest
from analysis.source_rights import RightsStore
from analysis.topic_catalog import TopicCatalog
from analysis.topics import load_policy
from jobs.batch.topic_input import TopicInputs

CURRENT = digest("current")
PREVIOUS = digest("previous")


@pytest.fixture
def stores(tmp_path):
    from analysis.events import EmbeddingSpace
    from jobs.batch.topic_search_inputs import Scope
    from jobs.batch.topic_gold_inputs import Inputs

    space = EmbeddingSpace("mock", "fixture", "v1", "title-v1", "mock", 1024)
    policy = load_policy(Path("analysis/topic_policy.synthetic.json"))
    rights = RightsStore(tmp_path / "rights.json")
    source = TopicInputs(tmp_path / "input", rights, space)
    catalog = TopicCatalog(tmp_path / "catalog", space, policy)
    for store in (source, catalog):
        store.root.mkdir(parents=True)
        store.pointer.write_text(json.dumps({"current": CURRENT, "previous": PREVIOUS, "previous_safe": True}))
    inputs = Inputs(tmp_path / "silver", tmp_path / "collections", source, catalog)
    return Scope(inputs, tmp_path, CURRENT, "pit", True)


@pytest.mark.parametrize("stage", ["input", "catalog"])
@pytest.mark.parametrize("raw", [
    b"{", b"[]", b"null", b'"str"', b"12", b"{}",
    (f'{{"current":"bad","current":"{CURRENT}","previous":null,"previous_safe":false}}').encode(),
    json.dumps({"current": []}).encode(),
    json.dumps({"current": "not-a-generation"}).encode(),
    json.dumps({"current": CURRENT, "previous": True, "previous_safe": False}).encode(),
    json.dumps({"current": CURRENT, "previous": None, "previous_safe": 1}).encode(),
])
def test_malformed_pointer_fails_with_validation_error(stores, stage, raw):
    if stage == "input":
        pointer, read = stores.inputs.source.pointer, stores.inputs.source._pointer
    else:
        pointer, read = stores.inputs.catalog.pointer, stores.inputs.catalog.pointers
    assert read()["current"] == CURRENT
    pointer.write_bytes(raw)
    with pytest.raises((ValueError, TypeError)):
        read()


@pytest.mark.parametrize(("mode", "active"), [("pit", True), ("pit", False), ("backfill", False)])
def test_wrong_catalog_head_is_rejected(stores, monkeypatch, mode, active):
    from jobs.batch import topic_search_inputs

    scope = replace(stores, mode=mode, active=active)
    (scope.parent_dir / ".writer.lock").touch()
    monkeypatch.setattr(topic_search_inputs.gold, "pointer", lambda _: (CURRENT, None))
    monkeypatch.setattr(topic_search_inputs, "current_rights", _validated_input)
    monkeypatch.setattr(RightsStore, "load", lambda _: None)
    # The pointer is well formed, but does not identify an existing catalog generation.
    with pytest.raises(FileNotFoundError):
        with scope.guard({}, require_head=active):
            pass


@contextmanager
def _validated_input(*args, **kwargs):
    yield
