"""Topic-only HTTP routes in the existing Backend app."""

from threading import BoundedSemaphore
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query

from ai.consumer import EmbeddingClient
from api import topic_service as service
from api.topic_search_service import semantic_search
from api.schemas import Code, ErrorBody, Page
from api.topic_schemas import (
    TopicDetail, TopicDocument, TopicDocumentsQuery, TopicEnvelope, TopicEventPage, TopicIndustryGraph,
    TopicIndustryQuery, TopicListQuery, TopicOverview, TopicPaging, TopicReference, TopicSearchRequest,
    TopicSearchResult, TopicTimelineQuery,
    TopicTimelineWindow,
)
from api.topic_serving import ActiveTopicRepository

TOPIC_PATH = "/api/v1/topics"
TOPIC_SEARCH_PATH = f"{TOPIC_PATH}/search"


def topic_router(
    repository: ActiveTopicRepository | None, client: EmbeddingClient | None, search_slots: BoundedSemaphore,
    *, dataset: Literal["mock", "real"] = "mock",
) -> APIRouter:
    router = APIRouter(prefix=TOPIC_PATH, responses={code: {"model": ErrorBody} for code in (409, 422, 500, 503)})
    not_found = {404: {"model": ErrorBody}}

    def topic_request(reference: TopicReference) -> service.TopicRequest:
        return service.TopicRequest(repository, reference, dataset)

    @router.get("")
    def list_topics(query: Annotated[TopicListQuery, Query()]) -> TopicEnvelope[Page[TopicOverview]]:
        return service.list_topics(topic_request(query), query)

    @router.post("/search", responses={413: {"model": ErrorBody}})
    def search_topics(request: TopicSearchRequest) -> TopicEnvelope[TopicSearchResult]:
        context = topic_request(request)
        if not search_slots.acquire(blocking=False):
            raise HTTPException(503, "search_busy")
        try:
            return semantic_search(context, client, request)
        finally:
            search_slots.release()

    @router.get("/{topic_id}", responses=not_found)
    def topic(topic_id: Code, query: Annotated[TopicReference, Query()]) -> TopicEnvelope[TopicDetail]:
        return service.detail(topic_request(query), topic_id)

    @router.get("/{topic_id}/timeline", responses=not_found)
    def topic_timeline(topic_id: Code, query: Annotated[TopicTimelineQuery, Query()]) -> TopicEnvelope[Page[TopicTimelineWindow]]:
        if query.start is not None and query.end is not None and query.start >= query.end:
            raise HTTPException(422, "invalid_time_range")
        return service.timeline(topic_request(query), topic_id, query)

    @router.get("/{topic_id}/documents", responses=not_found)
    def topic_documents(topic_id: Code, query: Annotated[TopicDocumentsQuery, Query()]) -> TopicEnvelope[Page[TopicDocument]]:
        return service.documents(topic_request(query), topic_id, query)

    @router.get("/{topic_id}/events", responses=not_found)
    def topic_events(topic_id: Code, query: Annotated[TopicPaging, Query()]) -> TopicEnvelope[TopicEventPage]:
        return service.events(topic_request(query), topic_id, query)

    @router.get("/{topic_id}/industries", responses=not_found)
    def topic_industries(topic_id: Code, query: Annotated[TopicIndustryQuery, Query()]) -> TopicEnvelope[TopicIndustryGraph]:
        return service.industries(topic_request(query), topic_id, query)

    return router


def is_topic_path(path: str) -> bool:
    return path == TOPIC_PATH or path.startswith(TOPIC_PATH + "/")


class TopicNoStore:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or not is_topic_path(scope["path"]):
            await self.app(scope, receive, send)
            return

        async def send_no_store(message):
            if message["type"] == "http.response.start":
                headers = [(key, value) for key, value in message["headers"] if key.lower() != b"cache-control"]
                message = {**message, "headers": [*headers, (b"cache-control", b"no-store")]}
            await send(message)

        await self.app(scope, receive, send_no_store)
