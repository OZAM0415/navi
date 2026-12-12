import pytest

from analysis.events import cosine
from analysis.topic_inputs import locked_input
from test_rights_input import policy, rule
from test_topic_candidates import PERMISSIONS, candidate_case, publish_fixture


def publish(store):
    with locked_input(store.source) as view:
        evidence = {(doc.source, doc.doc_id, doc.revision_id): {
            "title": f"Synthetic {doc.doc_id}", "canonical_url": "https://example.invalid/news",
        } for doc in view.documents.values()}
    return store.publish(view, evidence)


def singleton_store(candidate_case):
    from analysis.topic_singletons import TopicSingletonStore

    candidates, source, *_ = candidate_case
    return TopicSingletonStore(candidates.root.parents[3] / "revision", source, candidates.silver)


def test_single_article_and_low_similarity_use_exact_vectors(candidate_case):
    from analysis.topic_singletons import build_catalog

    _, source, _, _, publish_input, rows, _ = candidate_case
    publish_input(rows[-1:])
    with locked_input(source) as view:
        catalog = build_catalog(view)
        seed, = catalog["topics"]
        member, = catalog["members"]
        document = view.documents["single"]
        assert seed["anchor_vector"] == seed["centroid"] == list(document.vector)
        assert seed["representative"] == seed["anchor"] == member["document"] == document.ref()
    single = publish(singleton_store(candidate_case))
    assert single["topics"] == single["members"] == 1
    publish_input(rows)
    with locked_input(source) as view:
        assert cosine(view.documents["a"].vector, view.documents["single"].vector) < 0
        assert len(build_catalog(view)["topics"]) == len(rows)


def test_atomic_replay_and_revision_preserve_id_and_v1(candidate_case):
    candidates, source, catalog, _, publish_input, rows, _ = candidate_case
    from jobs.batch.topic_catalog import run_batch

    assert run_batch(source, catalog, unit="v1")["topics"] == 0
    publish_fixture(candidates, source)
    before = {file: file.read_bytes() for root in (catalog.root, candidates.root)
              for file in root.rglob("*.json")}
    store = singleton_store(candidate_case)
    first = publish(store)
    assert first["topics"] == first["members"] == 4
    assert publish(store) == {**first, "reused": True}
    active = store.read_active()
    ids = {topic["documents"][0]["doc_id"]: topic["topic_id"] for topic in active["topics"]}
    newer = [{**row, "revision_id": "rev-2"} if row["doc_id"] == "a" else row for row in rows]
    publish_input(newer)
    with pytest.raises(ValueError, match="current Topic Input"):
        store.read_active()
    second = publish(store)
    assert second["generation"] != first["generation"]
    topics = store.read_active()["topics"]
    assert {item["documents"][0]["doc_id"]: item["topic_id"] for item in topics} == ids
    article = next(item["documents"][0] for item in topics if item["topic_id"] == ids["a"])
    assert article["revision_id"] == "rev-2"
    assert all(file.read_bytes() == content for file, content in before.items())


def test_unchanged_publication_applies_current_rights(candidate_case):
    _, source, *_ = candidate_case
    store = singleton_store(candidate_case)
    published = publish(store)
    source.rights.replace(policy(rule(permissions=PERMISSIONS), rule(
        "deny-title", doc_id="a", revision_id="rev-1", permissions={**PERMISSIONS, "display_evidence": ["canonical_url"]},
    )))
    active = store.read_active()
    assert active["serving_publication"] == published["publication"]
    topic = next(row for row in active["topics"] if row["documents"][0]["doc_id"] == "a")
    assert topic["representative_title"] is topic["documents"][0]["title"] is None
    assert topic["documents"][0]["canonical_url"] == "https://example.invalid/news"
    source.rights.replace(policy(rule(permissions=PERMISSIONS), rule(
        "no-analysis", doc_id="a", revision_id="rev-1", revoked=True,
    )))
    with pytest.raises(PermissionError):
        store.read_active()
