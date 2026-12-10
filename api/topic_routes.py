"""Topic-only HTTP routes in the existing Backend app."""

from collections.abc import Callable
from threading import BoundedSemaphore
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query

from ai.consumer import EmbeddingClient
from analysis.topic_serving_store import INVALID
from api import topic_service as service
from api.topic_search_service import semantic_search
from api.schemas import Code, ErrorBody, Page
from api.topic_schemas import (
    TopicCandidateDocument, TopicCandidatePage, TopicCandidatePaging, TopicCandidateSummary,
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
    *, dataset: Literal["mock", "real"] = "mock", open_candidates: Callable[[], dict] | None = None,
) -> APIRouter:
    router = APIRouter(prefix=TOPIC_PATH, responses={code: {"model": ErrorBody} for code in (409, 422, 500, 503)})
    not_found = {404: {"model": ErrorBody}}

    def topic_request(reference: TopicReference) -> service.TopicRequest:
        return service.TopicRequest(repository, reference, dataset)

    @router.get("")
    def list_topics(query: Annotated[TopicListQuery, Query()]) -> TopicEnvelope[Page[TopicOverview]]:
        return service.list_topics(topic_request(query), query)

    @router.get("/candidates")
    def topic_candidates(query: Annotated[TopicCandidatePaging, Query()]) -> TopicCandidatePage:
        if open_candidates is None:
            raise HTTPException(503, "topic_candidates_unavailable")
        try:
            view = open_candidates()
            if view["dataset"] != dataset:
                raise ValueError("Candidate dataset differs from the selected profile")
        except INVALID:
            raise HTTPException(503, "topic_candidates_unavailable") from None
        generation = view["generation"]
        if query.candidate_generation is not None and query.candidate_generation != generation:
            raise HTTPException(409, "topic_candidate_snapshot_changed")
        groups = view["candidates"]
        items = [
            TopicCandidateSummary(
                candidate_id=group["candidate_id"], document_count=group["document_count"],
                min_similarity=group["min_similarity"], max_similarity=group["max_similarity"],
                documents=[
                    TopicCandidateDocument(
                        document_id=doc["doc_id"], document_revision=doc["revision_id"],
                        title=doc["title"], url=evidence_link(doc["canonical_url"]),
                    )
                    for doc in group["documents"]
                ],
            )
            for group in groups[query.offset:query.offset + query.limit]
        ]
        return TopicCandidatePage(
            dataset=dataset, candidate_generation=generation, topic_input_generation=view["topic_input_generation"],
            similarity_threshold=view["similarity_threshold"],
            data=Page(items=items, limit=query.limit, offset=query.offset, total=len(groups)),
        )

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


def evidence_link(value: str | None) -> str | None:
    if value is None or any(ord(character) < 33 or character == "\\" for character in value):
        return None
    try:
        parsed = urlsplit(value)
        if (parsed.scheme in ("http", "https") and parsed.hostname
                and parsed.username is None and parsed.password is None):
            return value
    except ValueError:
        pass
    return None


def is_topic_path(path: str) -> bool:
    return path == TOPIC_PATH or path.startswith(TOPIC_PATH + "/")


class TopicNoStore:
    def __init__(self, app, extra_paths: tuple[str, ...] = ()):
        self.app = app
        self.extra_paths = extra_paths

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or not (is_topic_path(scope["path"]) or scope["path"] in self.extra_paths):
            await self.app(scope, receive, send)
            return

        async def send_no_store(message):
            if message["type"] == "http.response.start":
                headers = [(key, value) for key, value in message["headers"] if key.lower() != b"cache-control"]
                message = {**message, "headers": [*headers, (b"cache-control", b"no-store")]}
            await send(message)

        await self.app(scope, receive, send_no_store)
