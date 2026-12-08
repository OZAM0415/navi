from contextlib import nullcontext
from dataclasses import asdict

import pytest

from analysis import topic_search_store
from analysis.events import canonical, digest
from analysis.search_contract import checksum
from analysis.topic_search import DocumentRef, TopicRef, build_indexes
from analysis.topic_search_artifacts import PAYLOADS
from analysis.topic_serving_inputs import SearchSource
from analysis.topic_serving_store import binding, publish, stage_table, tables_for
from api import topic_serving
from jobs.batch.topic_search_inputs import parquet_verification, population_signatures
from tests.test_topic_serving_store import identity
from tests.topic_serving_scenario import SPACE
from tests.topic_serving_verify import FixtureAuthority


@pytest.fixture
def search_source(tmp_path):
    shared = [0.6, 0.8, -0.0] + [0.0] * 1021
    distinct = [0.0, 0.0, 1.000001] + [0.0] * 1021
    vectors = [shared, [0.6, 0.8] + [0.0] * 1022, distinct]
    documents = [DocumentRef("mock", "mock", name, "rev", digest(name), digest(vector))
                 for name, vector in zip(("a", "b", "c"), vectors, strict=True)]
    topics = [(TopicRef("a"), shared), (TopicRef("b"), distinct)]
    links = [("a", *doc.revision_key) for doc in documents[:2]]

    def indexes(changed=None):
        topic_records = [(topics[0][0], distinct), (topics[1][0], shared)] if changed == "topics" else topics
        doc_records = [distinct, shared, distinct] if changed == "documents" else vectors
        return build_indexes(SPACE, topic_records, zip(documents, doc_records, strict=True), links)

    rows = {"topics": [{**asdict(ref), "vector": vector} for ref, vector in topics],
            "documents": [asdict(ref) for ref in documents],
            "topic_documents": [dict(zip(("topic_id", "dataset", "source", "doc_id", "revision_id"), link, strict=True))
                                for link in links]}
    snapshot = tmp_path / "snapshot"
    files = {}
    for name, items in rows.items():
        part = f"exchange/{name}/part-0.json"
        path = snapshot / part
        path.parent.mkdir(parents=True)
        payloads = ([{**row, "vector": vector} for row, vector in zip(items, vectors, strict=True)]
                    if name == "documents" else items)
        path.write_bytes(b"".join(canonical(row) + b"\n" for row in payloads))
        files[part] = checksum(path)
    (tmp_path / ".topic-search-snapshots" / "verified-parquet").mkdir(parents=True)
    exchange = {"bindings": {}, "files": files, "rows": {name: len(items) for name, items in rows.items()}}
    _, proof = parquet_verification(snapshot, exchange, population_signatures(rows))
    folder = tmp_path / "search"
    folder.mkdir()
    actual = indexes()
    topic_search_store.write_payloads(folder, actual, {})
    manifest = {"files": {name: checksum(folder / name) for name in PAYLOADS}, "identity": {
        "bindings": {"embedding_space": asdict(SPACE), "search_capture_sha256": digest({})},
        "content": topic_search_store.logical_content(actual),
    }}
    reference = {"publication": "fixture", "manifest_sha256": digest(manifest),
                 "snapshot_sha256": digest(exchange), "proof_sha256": digest(proof)}
    return SearchSource(reference, folder, manifest, snapshot, exchange, proof), indexes, shared


@pytest.mark.parametrize("target", ["topics", "documents"])
def test_first_load_rejects_vectors_from_a_different_input(tmp_path, monkeypatch, search_source, target):
    source, indexes, _ = search_source
    index, calls = indexes(target), []

    def read(*_):
        calls.append(True)
        return {}, index

    monkeypatch.setattr(topic_search_store, "read_payloads", read)
    loaded = topic_serving.LoadedGeneration(tmp_path, {})
    for _ in range(2):
        with pytest.raises(ValueError, match="physical vector"):
            loaded.indexes(source)
    assert len(calls) == 1
    assert loaded.search_index is None


def test_verified_shared_positions_reuse_the_loaded_index(tmp_path, monkeypatch, search_source):
    source, _, query = search_source
    calls = []
    load = topic_search_store.read_payloads

    def read(*args):
        calls.append(True)
        return load(*args)

    monkeypatch.setattr(topic_search_store, "read_payloads", read)
    loaded = topic_serving.LoadedGeneration(tmp_path, {})
    index = loaded.indexes(source)
    assert loaded.indexes(source) is index
    assert len(calls) == 1
    assert index.counts()["document_vectors"] == 2
    hits = index.search(SPACE, "documents", query, 3)
    assert [hit.evidence.doc_id for hit in hits] == ["a", "b", "c"]
    assert [hit.score for hit in hits] == pytest.approx([1, 1, 0])


def test_transient_read_failure_can_be_retried(tmp_path, monkeypatch, search_source):
    source, indexes, _ = search_source
    index = indexes()
    loaded = topic_serving.LoadedGeneration(tmp_path, {})

    def interrupted(*_):
        raise OSError("Temporary read failure")

    monkeypatch.setattr(topic_search_store, "read_payloads", interrupted)
    with pytest.raises(OSError, match="Temporary"):
        loaded.indexes(source)
    monkeypatch.setattr(topic_search_store, "read_payloads", lambda *_: ({}, index))
    assert loaded.indexes(source) is index


@pytest.fixture
def serving_view(tmp_path, monkeypatch, search_source):
    source, _, _ = search_source
    monkeypatch.setattr(topic_serving, "validate_search_rights", lambda *_: None)
    parent = {**identity(), "embedding_space": asdict(SPACE)}
    features = {"industry": binding("ready", {"generation": "industry"}), "search": binding("ready", source.reference)}

    def write(stage):
        return {name: stage_table(stage, name, [{"topic_id": "t"}] if name == "topics" else ())
                for name in tables_for(features)}

    root = tmp_path / "serving"
    publish(root, parent, features, write, lambda _: nullcontext())
    authority = FixtureAuthority(root, parent)
    authority.search = lambda *_: source
    authority.industry = lambda *_: (features["industry"]["reference"], root)
    return topic_serving.TopicServingRepository(root, authority).open_active()


def test_mismatched_vector_drops_search_without_blocking_industry(monkeypatch, search_source, serving_view):
    _, indexes, query = search_source
    monkeypatch.setattr(topic_search_store, "read_payloads", lambda *_: ({}, indexes("topics")))
    view = serving_view
    overview = view.overview()
    assert overview["status"] == "ready"
    assert overview["features"]["industry"]["state"] == "ready"
    assert overview["features"]["search"]["state"] == "corrupt"
    assert view.validate_current(feature="search")["status"] == "corrupt"
    assert view.search(SPACE, "topics", query, 5)["status"] == "corrupt"


def test_loaded_vectors_still_require_current_search_rights(monkeypatch, search_source, serving_view):
    _, indexes, query = search_source
    index = indexes()
    calls = []

    def read(*_):
        calls.append(True)
        return {}, index

    def denied(*_):
        raise PermissionError("Current search rights expired")

    monkeypatch.setattr(topic_search_store, "read_payloads", read)
    assert serving_view.search(SPACE, "topics", query, 5)["status"] == "ready"
    monkeypatch.setattr(topic_serving, "validate_search_rights", denied)
    assert serving_view.search(SPACE, "topics", query, 5)["status"] == "unavailable"
    assert serving_view.overview()["features"]["industry"]["state"] == "ready"
    assert len(calls) == 1
