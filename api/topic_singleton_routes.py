"""Read the R01b publication without changing the v1 Topic API."""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import AwareDatetime

from analysis.topic_serving_store import INVALID, PublicationRef
from analysis.topic_singletons import SingletonSnapshotChanged
from api.schemas import ErrorBody, Page, Record
from api.topic_routes import TOPIC_V2_PATH
from api.topic_schemas import DocumentReference, TopicDocument, TopicEnvelope, TopicPaging, TopicReference
from api.topic_service import evidence_link


class SingletonTopicOverview(Record):
    topic_id: str
    representative: DocumentReference
    representative_title: str | None
    document_count: int
    sources: list[str]
    first_discovered_at: AwareDatetime
    updated_at: AwareDatetime


class SingletonTopicDetail(SingletonTopicOverview):
    documents: list[TopicDocument]


def singleton_router(open_topics: Callable[[PublicationRef | None], dict] | None) -> APIRouter:
    router = APIRouter(prefix=TOPIC_V2_PATH, responses={code: {"model": ErrorBody} for code in (409, 422, 500, 503)})

    def read(query: TopicReference) -> dict:
        if open_topics is None:
            raise HTTPException(503, "topic_serving_not_ready")
        expected = (
            PublicationRef(query.serving_generation, query.serving_publication)
            if query.serving_generation is not None else None
        )
        try:
            return open_topics(expected)
        except SingletonSnapshotChanged:
            raise HTTPException(409, "topic_snapshot_changed") from None
        except INVALID:
            raise HTTPException(503, "topic_serving_not_ready") from None

    @router.get("")
    def singleton_topics(query: Annotated[TopicPaging, Query()]) -> TopicEnvelope[Page[SingletonTopicOverview]]:
        snapshot = read(query)
        page = query.page(snapshot.pop("topics"))
        return TopicEnvelope(
            **snapshot, data=Page(
                items=[SingletonTopicOverview.model_validate(row) for row in page.items],
                offset=page.offset, limit=page.limit, total=page.total,
            ),
        )

    @router.get("/{topic_id}", responses={404: {"model": ErrorBody}})
    def singleton_topic(topic_id: str, query: Annotated[TopicReference, Query()]) -> TopicEnvelope[SingletonTopicDetail]:
        snapshot = read(query)
        for row in snapshot.pop("topics"):
            if row["topic_id"] == topic_id:
                documents = [
                    TopicDocument.model_validate({**doc, "canonical_url": evidence_link(doc["canonical_url"])})
                    for doc in row["documents"]
                ]
                return TopicEnvelope(**snapshot, data=SingletonTopicDetail.model_validate({**row, "documents": documents}))
        raise HTTPException(404, "topic_not_found")

    return router
