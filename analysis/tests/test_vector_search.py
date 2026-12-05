from dataclasses import replace
import json

import numpy as np
import pytest

from ai.consumer import DeliveryError
from ai.contract import DIMENSION, MOCK_MODEL_ID, MOCK_REVISION, PREPROCESSING
from analysis import search_store
from analysis.events import EmbeddingSpace
from analysis.search_contract import References
from analysis.search_query import SemanticUnavailable, search_text
from analysis.vector_search import Evidence, Record, build_index, unit_float32

SPACE = EmbeddingSpace("mock", MOCK_MODEL_ID, MOCK_REVISION, PREPROCESSING, "mock", DIMENSION)
REFS = References("1" * 64, "2" * 64, "3" * 64)


def vec(first=1, second=0):
    values = np.zeros(DIMENSION, dtype=np.float32)
    values[:2] = (first, second)
    return values


def record(doc_id, first=1, second=0, *, revision="v1", source="mock-a", event_id="event-a", rights="eligible"):
    metadata = Evidence(doc_id, doc_id, revision, source, f"origin-{doc_id}", "synthetic", "sha", event_id)
    return Record(SPACE, metadata, vec(first, second), rights)


def event_from(row):
    return replace(row, evidence=replace(row.evidence, key=row.evidence.event_id))


def test_numpy_top_k_and_ties():
    rows = [record("z", 0.6, 0.8), record("a", 0.6, -0.8), record("first"), record("b", 0, 1)]
    search = build_index(SPACE, "documents", rows)
    lookup = [row.evidence.key for row in rows]
    scores = np.stack([r.vector for r in rows]) @ vec()
    expected = sorted(zip(scores.tolist(), lookup, strict=True), key=lambda pair: (-pair[0], pair[1]))
    actual = search.search(vec(), 2)
    assert [hit.evidence.key for hit in actual] == [key for _, key in expected[:2]]
    assert [hit.score for hit in actual] == pytest.approx([score for score, _ in expected[:2]])
    assert [hit.evidence.key for hit in search.search(vec(), 100)] == [key for _, key in expected]


def test_filter_before_top_k_and_dedup_preserves_evidence():
    keep = record("c", source="mock-b")
    rows = [record("a"), record("b"), keep, keep, record("d", 0.6, 0.8, source="mock-b", event_id="event-b")]
    search = build_index(SPACE, "documents", rows)
    assert search.index.ntotal == 2
    assert [hit.evidence.doc_id for hit in search.search(vec(), 10)] == ["a", "b", "c", "d"]
    assert [hit.evidence.doc_id for hit in search.search(vec(), 2, sources=frozenset({"mock-b"}))] == ["c", "d"]
    assert [hit.evidence.doc_id for hit in search.search(vec(), 1, event_id="event-b")] == ["d"]
    assert search.search(vec(), 3, sources=frozenset({"missing"})) == []


def test_many_ties_in_filtered_index_and_empty_index():
    rows = [record("z", 0.6, 0.8), record("a", 0.6, -0.8), record("skipped", source="mock-b")]
    search = build_index(SPACE, "documents", rows)
    assert [hit.evidence.key for hit in search.search(vec(), 1, sources=frozenset({"mock-a"}))] == ["a"]
    assert build_index(SPACE, "events", []).search(vec(), 7) == []
    with pytest.raises(ValueError, match="positive"):
        search.search(vec(), 0)


@pytest.mark.parametrize(
    "invalid", [np.zeros(3), vec(float("nan")), vec(float("inf")), vec(0), vec(2), ["1"] * DIMENSION],
    ids=["dimension", "nan", "inf", "zero", "length", "dtype"],
)
def test_invalid_vectors(invalid):
    with pytest.raises(ValueError):
        unit_float32(invalid)


@pytest.mark.parametrize("field", ["model_revision", "preprocessing_version", "inference_mode"])
def test_mixed_embedding_spaces_fail(field):
    other = "fixture" if field == "inference_mode" else "different"
    row = replace(record("a"), space=replace(SPACE, **{field: other}))
    with pytest.raises(ValueError, match="mix"):
        build_index(SPACE, "documents", [row])


def test_rights_and_revisions():
    blocked = replace(record("blocked", rights="blocked_source_rights"), vector=None)
    row = record("a", revision="v2")
    docs = build_index(SPACE, "documents", [row, blocked])
    events = build_index(SPACE, "events", [event_from(row)])
    assert [(h.evidence.doc_id, h.evidence.revision_id) for h in docs.search(vec(), 7)] == [("a", "v2")]
    hit, = events.search(vec(), 7)
    assert (hit.evidence.key, hit.evidence.source_record_id, hit.evidence.event_id) == ("event-a", "origin-a", "event-a")
    with pytest.raises(ValueError, match="revisions"):
        build_index(SPACE, "documents", [row, record("a")])


def publish_index(root, revision="v1", refs=REFS):
    row = record("a", revision=revision)
    docs = build_index(SPACE, "documents", [row])
    events = build_index(SPACE, "events", [event_from(row)])
    return search_store.publish(root, SPACE, refs, docs, events)


def current_path(root):
    return root / "publications" / json.loads((root / "current.json").read_bytes())["current"]


def test_save_reload_and_rebuild(tmp_path):
    first = publish_index(tmp_path)
    replay = publish_index(tmp_path)
    assert not first["reused"] and replay == {**first, "reused": True}
    assert len(list((tmp_path / "publications").iterdir())) == 1
    loaded = search_store.load_current(tmp_path, references=REFS, space=SPACE)
    assert loaded.generation == first["generation"]
    assert loaded.events.search(vec(), 1)[0].evidence.key == "event-a"
    assert loaded.documents.search(vec(), 1)[0].evidence.revision_id == "v1"
    with (current_path(tmp_path) / "events.faiss").open("ab") as file:
        file.write(b"partial")
    with pytest.raises(LookupError):
        search_store.load_current(tmp_path, references=REFS, space=SPACE)
    assert publish_index(tmp_path) == first
    assert search_store.load_current(tmp_path, references=REFS, space=SPACE).generation == first["generation"]


def test_manifest_and_checksum_fallback_without_mixing_references(tmp_path):
    first = publish_index(tmp_path)
    latest = replace(REFS, gold_generation="4" * 64)
    assert publish_index(tmp_path, revision="v2", refs=latest)["generation"] != first["generation"]
    manifest = current_path(tmp_path) / "manifest.json"
    changed = json.loads(manifest.read_bytes())
    changed["identity"]["dtype"] = "float64"
    manifest.write_text(json.dumps(changed))
    assert search_store.load_current(tmp_path, references=REFS, space=SPACE).generation == first["generation"]
    with pytest.raises(LookupError):
        search_store.load_current(tmp_path, references=latest, space=SPACE)


def test_partial_publication_retains_previous(tmp_path, monkeypatch):
    first = publish_index(tmp_path)
    write = search_store.write_table

    def fail_after_first(path, kind, table):
        if kind == "events":
            raise OSError("injected partial write")
        return write(path, kind, table)

    with monkeypatch.context() as patch:
        patch.setattr(search_store, "write_table", fail_after_first)
        with pytest.raises(OSError, match="partial write"):
            publish_index(tmp_path, revision="v2")
    assert search_store.load_current(tmp_path, references=REFS, space=SPACE).generation == first["generation"]
    second = publish_index(tmp_path, revision="v2")
    assert second["generation"] != first["generation"]
    assert search_store.load_current(tmp_path, references=REFS, space=SPACE).documents.search(vec(), 1)[0].evidence.revision_id == "v2"


def test_query_adapter_leaves_index_available_on_ai_failure(tmp_path):
    publish_index(tmp_path)
    snapshot = search_store.load_current(tmp_path, references=REFS, space=SPACE)

    class Peer:
        failed = False

        def send(self, model, dataset, items):
            assert model.model_revision == MOCK_REVISION and dataset == "mock"
            item, = items
            assert item.text == "합성 검색"
            if self.failed:
                raise DeliveryError("http_503", True)
            return {item.embedding_key: {"status": "embedded", "vector": vec()}}

    peer = Peer()
    assert search_text(snapshot, peer, "events", "합성 검색", 1)[0].evidence.event_id == "event-a"
    peer.failed = True
    with pytest.raises(SemanticUnavailable):
        search_text(snapshot, peer, "events", "합성 검색", 1)
    assert snapshot.documents.search(vec(), 1)[0].evidence.doc_id == "a"
