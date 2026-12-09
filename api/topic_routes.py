"""Topic-only HTTP routes in the existing Backend app."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from api import topic_service as service
from api.schemas import Code, ErrorBody, Page
from api.topic_schemas import (
    TopicDetail, TopicDocument, TopicDocumentsQuery, TopicEnvelope, TopicEventPage, TopicIndustryGraph,
    TopicIndustryQuery, TopicListQuery, TopicOverview, TopicPaging, TopicReference, TopicTimelineQuery,
    TopicTimelineWindow,
)
from api.topic_serving import TopicServingRepository

TOPIC_PATH = "/api/v1/topics"


def topic_router(repository: TopicServingRepository | None) -> APIRouter:
    router = APIRouter(prefix=TOPIC_PATH, responses={code: {"model": ErrorBody} for code in (409, 422, 503)})
    not_found = {404: {"model": ErrorBody}}

    @router.get("")
    def list_topics(query: Annotated[TopicListQuery, Query()]) -> TopicEnvelope[Page[TopicOverview]]:
        return service.list_topics(service.TopicRequest(repository, query), query)

    @router.get("/{topic_id}", responses=not_found)
    def topic(topic_id: Code, query: Annotated[TopicReference, Query()]) -> TopicEnvelope[TopicDetail]:
        return service.detail(service.TopicRequest(repository, query), topic_id)

    @router.get("/{topic_id}/timeline", responses=not_found)
    def topic_timeline(topic_id: Code, query: Annotated[TopicTimelineQuery, Query()]) -> TopicEnvelope[Page[TopicTimelineWindow]]:
        if query.start is not None and query.end is not None and query.start >= query.end:
            raise HTTPException(422, "invalid_time_range")
        return service.timeline(service.TopicRequest(repository, query), topic_id, query)

    @router.get("/{topic_id}/documents", responses=not_found)
    def topic_documents(topic_id: Code, query: Annotated[TopicDocumentsQuery, Query()]) -> TopicEnvelope[Page[TopicDocument]]:
        return service.documents(service.TopicRequest(repository, query), topic_id, query)

    @router.get("/{topic_id}/events", responses=not_found)
    def topic_events(topic_id: Code, query: Annotated[TopicPaging, Query()]) -> TopicEnvelope[TopicEventPage]:
        return service.events(service.TopicRequest(repository, query), topic_id, query)

    @router.get("/{topic_id}/industries", responses=not_found)
    def topic_industries(topic_id: Code, query: Annotated[TopicIndustryQuery, Query()]) -> TopicEnvelope[TopicIndustryGraph]:
        return service.industries(service.TopicRequest(repository, query), topic_id, query)

    return router


class TopicNoStore:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or not (path == TOPIC_PATH or path.startswith(TOPIC_PATH + "/")):
            await self.app(scope, receive, send)
            return

        async def send_no_store(message):
            if message["type"] == "http.response.start":
                headers = [(key, value) for key, value in message["headers"] if key.lower() != b"cache-control"]
                message = {**message, "headers": [*headers, (b"cache-control", b"no-store")]}
            await send(message)

        await self.app(scope, receive, send_no_store)
