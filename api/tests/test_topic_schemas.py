from datetime import UTC, datetime

import pytest
from pydantic import TypeAdapter, ValidationError

from api.topic_schemas import (
    TopicDocument, TopicEnvelope, TopicEventLink, TopicIndustryEdge, TopicPaging,
    TopicReference, TopicSearchRequest, TopicSearchResult,
)

GENERATION = "a" * 64
PUBLICATION = f"{GENERATION}-{'b' * 32}"


@pytest.mark.parametrize("values", [
    {"serving_generation": "A" * 64},
    {"serving_generation": GENERATION + "\n"},
    {"serving_generation": 1},
    {"serving_publication": PUBLICATION},
    {"serving_generation": GENERATION, "serving_publication": GENERATION},
    {"serving_generation": "c" * 64, "serving_publication": PUBLICATION},
])
def test_topic_reference_rejects_invalid_identifiers(values):
    with pytest.raises(ValidationError):
        TopicReference(**values)


def test_topic_reference_supports_unpinned_v1_and_exact_v2():
    assert TopicReference().serving_generation is None
    assert TopicReference(serving_generation=GENERATION).serving_publication is None
    assert TopicReference(serving_generation=GENERATION, serving_publication=PUBLICATION).serving_publication == PUBLICATION


@pytest.mark.parametrize("values", [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"offset": 1}])
def test_topic_paging_requires_valid_bounds_and_a_reference_for_later_pages(values):
    with pytest.raises(ValidationError):
        TopicPaging(**values)


def test_topic_paging_retains_filtered_total_at_an_empty_offset():
    paging = TopicPaging(serving_generation=GENERATION, limit=2, offset=5)
    assert TopicPaging().limit == 20
    assert paging.page([10, 20, 30]).model_dump() == {"items": [], "limit": 2, "offset": 5, "total": 3}


@pytest.mark.parametrize("values", [
    {"query": " "}, {"query": "x" * 2001}, {"top_k": "2"}, {"top_k": True}, {"top_k": 51},
    {"industry_code": "A"}, {"target": "topics", "sources": ["mock"]},
    {"target": "topics", "sources": []}, {"target": "topics", "topic_id": "topic-id"},
    {"sources": ["mock"] * 11}, {"serving_publication": PUBLICATION},
])
def test_topic_search_rejects_invalid_request_fields(values):
    with pytest.raises(ValidationError):
        TopicSearchRequest(**{"query": "test", **values})


def test_document_search_accepts_intersecting_filters_and_an_exact_reference():
    request = TopicSearchRequest(
        query="  test ", sources=[" mock "], topic_id="topic-1",
        serving_generation=GENERATION, serving_publication=PUBLICATION,
    )
    assert (request.target, request.query, request.top_k, request.sources, request.topic_id) == (
        "documents", "test", 10, ("mock",), "topic-1",
    )


def test_public_dto_omits_private_document_keys_in_every_nested_projection():
    document = {
        "dataset": "mock", "source": "mock", "doc_id": "doc", "revision_id": "rev",
        "title": None, "canonical_url": None, "embedding_key": "private",
        "vector_sha256": "private", "analysis_decision_id": "private",
    }
    public = {"source": "mock", "doc_id": "doc", "revision_id": "rev"}
    assert TopicDocument.model_validate(document).model_dump() == {**public, "title": None, "canonical_url": None}
    link = TopicEventLink(event_generation="catalog", event_id="event", evidence=[document])
    assert link.model_dump() == {"event_generation": "catalog", "event_id": "event", "evidence": [public]}
    search = TypeAdapter(TopicSearchResult).validate_python({
        "target": "documents", "matches": [{"rank": 1, "cosine_similarity": 0.5, "document": document}],
    })
    assert search.matches[0].document.model_dump() == {**public, "title": None, "canonical_url": None}


def test_feature_metadata_omits_unevaluated_keys_and_unavailable_ids():
    now = datetime.now(UTC)
    values = dict(
        dataset="mock", serving_generation=GENERATION, serving_publication=None,
        topic_gold_generation=GENERATION, topic_catalog_generation=GENERATION,
        topic_input_generation=GENERATION, silver_snapshot=GENERATION, analysis_as_of=now, input_as_of=now,
        published_at=now, stale=False, data=[],
    )
    unavailable = TopicEnvelope[list[int]](
        **values, features={"industry": {"state": "not_ready", "generation": "ignored"}},
    )
    assert unavailable.model_dump()["features"] == {"industry": {"state": "not_ready"}}
    assert unavailable.model_dump()["serving_publication"] is None
    with pytest.raises(ValidationError):
        TopicEnvelope[list[int]](**values, features={"search": {"state": "ready", "generation": GENERATION}})
    ready = {"state": "ready", "generation": GENERATION, "publication": f"{GENERATION}-a_bc1234"}
    assert TopicEnvelope[list[int]](**values, features={"search": ready}).model_dump()["features"] == {"search": ready}


def test_industry_edge_identity_includes_source_hash_and_preserves_signed_amount():
    first, second = [
        TopicIndustryEdge(source_sha256=digest, cell="A1", supplier_code="A", using_code="B", amount_million_krw=-5)
        for digest in ("a" * 64, "b" * 64)
    ]
    assert first.id == f"{'a' * 64}:A1"
    assert first.id != second.id
    assert (first.source, first.target, first.amount_million_krw) == ("A", "B", -5)
