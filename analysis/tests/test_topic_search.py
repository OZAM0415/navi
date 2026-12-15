import json
from pathlib import Path

import numpy as np
import pytest

from analysis.events import EmbeddingSpace, digest
from analysis.topic_search import DocumentRef, TopicRef, build_indexes

FIXTURE = json.loads((Path(__file__).parents[2] / "tests/fixtures/topic_search/overlap.json").read_bytes())
SPACE = EmbeddingSpace("mock", "nabi/mock-embedding", "mock-v1", "title-v1", "mock", 1024)


def vector(coords):
    return [*map(float, coords), *([0.0] * 1022)]


def overlap():
    docs = [
        (DocumentRef("mock", FIXTURE["sources"][key], key, f"{key}-r1", digest(key), digest(vector(coords))),
         vector(coords)) for key, coords in FIXTURE["documents"].items()
    ]
    refs = {doc.doc_id: doc for doc, _ in docs}
    return ([(TopicRef(key), vector(coords)) for key, coords in FIXTURE["topics"].items()], docs,
            [(topic, *refs[doc].revision_key) for topic, doc in FIXTURE["memberships"]])


def test_overlap_and_centroid():
    topics, docs, links = overlap()
    indexes = build_indexes(SPACE, topics, docs, links)
    query = vector(FIXTURE["query"])
    expected = FIXTURE["expected"]
    assert indexes.counts() == {"topics": 2, "documents": 3, "topic_documents": 3,
                                "topic_vectors": 2, "document_vectors": 2}
    hits = indexes.search(SPACE, "documents", query, 10)
    assert [hit.evidence.doc_id for hit in hits] == expected["document_order"]
    assert len(hits) == 3
    assert [hit.evidence.doc_id for hit in indexes.search(SPACE, "documents", query, 1)] == ["A"]
    for topic in ("T1", "T2"):
        assert [hit.evidence.doc_id for hit in indexes.search(
            SPACE, "documents", query, 10, topic_id=topic)] == expected[topic]
    assert [hit.evidence.doc_id for hit in indexes.search(
        SPACE, "documents", query, 1, topic_id="T2", sources=frozenset({"alternate"}))] == ["B"]
    scores = np.asarray([v for _, v in topics], dtype=np.float32) @ np.asarray(query, dtype=np.float32)
    matches = indexes.search(SPACE, "topics", query, 9)
    assert [hit.evidence.topic_id for hit in matches] == expected["topic_order"]
    assert [hit.score for hit in matches] == pytest.approx(scores)
    assert hits[0].score == 1 and matches[1].score == pytest.approx(2**-0.5)


def test_empty_and_invalid_joins():
    indexes = build_indexes(SPACE, [], [], [])
    assert indexes.search(SPACE, "topics", vector([1, 0]), 2) == []
    with pytest.raises(ValueError, match="unit|normalized"):
        indexes.search(SPACE, "topics", vector([0, 0]), 1)
    topics, docs, links = overlap()
    with pytest.raises(ValueError, match="Bridge"):
        build_indexes(SPACE, topics, docs, [*links, ("T1", "mock", "mock", "A", "stale")])
    with pytest.raises(ValueError, match="Bridge"):
        build_indexes(SPACE, topics, docs, [*links, links[0]])
    with pytest.raises(ValueError, match="space"):
        indexes.search(EmbeddingSpace(**{**vars(SPACE), "model_revision": "elsewhere"}),
                       "topics", vector([1, 0]), 2)


def test_topic_ties_at_k_and_different_sources_sharing_one_coordinate():
    topics = [(TopicRef("Z"), vector([0.6, -0.8])), (TopicRef("A"), vector([0.6, 0.8]))]
    docs = [
        (DocumentRef("mock", source, key, "r1", digest(key), digest(vector([1, 0]))), vector([1, 0]))
        for source, key in (("x", "xdoc"), ("y", "ydoc"))
    ]
    indexes = build_indexes(SPACE, topics, docs, [("A", *docs[0][0].revision_key), ("A", *docs[1][0].revision_key)])
    assert indexes.counts()["document_vectors"] == 1
    assert [hit.evidence.key for hit in indexes.search(SPACE, "topics", vector([1, 0]), 1)] == ["A"]
    assert [hit.evidence.doc_id for hit in indexes.search(
        SPACE, "documents", vector([1, 0]), 2, sources=frozenset({"y"}), topic_id="A")] == ["ydoc"]
