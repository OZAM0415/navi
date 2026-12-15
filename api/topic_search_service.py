"""Project text search from the same finalized Topic Serving view."""

from fastapi import HTTPException

from ai.consumer import EmbeddingClient
from ai.contract import ContractError
from analysis.search_query import SemanticUnavailable, embed_query
from api.topic_schemas import (
    TopicDocument, TopicEnvelope, TopicSearchDocumentHit, TopicSearchDocuments, TopicSearchRequest,
    TopicSearchResult, TopicSearchTopicHit, TopicSearchTopics,
)
from api.topic_service import FEATURE_ERRORS, TopicRequest
from api.topic_serving import InvalidTopicSearchVector


def semantic_search(
    context: TopicRequest, client: EmbeddingClient | None, request: TopicSearchRequest,
) -> TopicEnvelope[TopicSearchResult]:
    view = context.view
    if view.validate_current(feature="search")["status"] != "ready":
        context.finish({})
        raise HTTPException(503, FEATURE_ERRORS["search"])
    if client is None:
        context.finish({})
        raise HTTPException(503, "embedding_unavailable")

    space = view.embedding_space
    try:
        vector = embed_query(space, client, request.query, real_query=space.dataset == "real")
    except ContractError:
        context.finish({})
        raise HTTPException(422, "invalid_search_query") from None
    except SemanticUnavailable:
        context.finish({})
        raise HTTPException(503, "embedding_unavailable") from None

    try:
        part = view.search_part(
            space, request.target, vector, request.top_k,
            sources=frozenset(request.sources) if request.sources else None, topic_id=request.topic_id,
        )
    except InvalidTopicSearchVector:
        context.finish({})
        raise HTTPException(503, "embedding_unavailable") from None
    checked = context.finish({"search": part})
    checked.require_feature("search")
    result = checked.parts["search"]
    if result["target"] == "topics":
        return checked.envelope(TopicSearchTopics(target="topics", matches=[
            TopicSearchTopicHit(rank=hit["rank"], cosine_similarity=hit["score"], topic_id=hit["reference"]["topic_id"])
            for hit in result["matches"]
        ]))
    return checked.envelope(TopicSearchDocuments(target="documents", matches=[
        TopicSearchDocumentHit(rank=hit["rank"], cosine_similarity=hit["score"],
                               document=TopicDocument.model_validate(hit["reference"]))
        for hit in result["matches"]
    ]))
