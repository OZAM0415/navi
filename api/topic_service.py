"""Compose public Topic responses using only finalized S01 parts."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlsplit

from fastapi import HTTPException

from analysis.topic_serving_inputs import document_key
from analysis.topic_serving_store import INDUSTRY_KEYS
from api.schemas import Page
from api.topic_graph import industry_graph
from api.topic_schemas import (
    IndustryMappingStatus, TopicDetail, TopicDocument, TopicDocumentsQuery, TopicEnvelope, TopicEventLink,
    TopicEventPage, TopicIndustryGraph, TopicIndustryQuery, TopicListQuery, TopicOverview, TopicPaging,
    TopicReference, TopicTimelineQuery, TopicTimelineWindow,
)
from api.topic_serving import ActiveTopicRepository, TopicServingPart

FEATURE_ERRORS = {"industry": "industry_not_ready", "search": "search_index_not_ready"}
PARENT_FIELDS = ("dataset", "topic_gold_generation", "topic_catalog_generation", "topic_input_generation", "silver_snapshot")


@dataclass(frozen=True)
class FinalizedTopic:
    parts: dict
    features: dict
    _references: dict

    def rows(self, name: str) -> list[dict]:
        return self.parts[name]["rows"]

    def topic(self, topic_id: str) -> dict:
        for topic in self.parts["overview"]["topics"]:
            if topic["topic_id"] == topic_id:
                return topic
        raise HTTPException(404, "topic_not_found")

    def require_feature(self, name: str) -> None:
        if self.features.get(name, {}).get("state") != "ready":
            raise HTTPException(503, FEATURE_ERRORS[name])

    def envelope[T](self, data: T) -> TopicEnvelope[T]:
        overview = self.parts["overview"]
        return TopicEnvelope(
            **{field: overview["parent"][field] for field in PARENT_FIELDS},
            serving_generation=overview["serving_generation"], serving_publication=overview.get("serving_publication"),
            **overview["freshness"], stale=overview["fallback"], features=self.features, data=data,
        )

    def industry_provenance(self) -> dict:
        return self._references["industry"]["table"]


class TopicRequest:
    def __init__(self, repository: ActiveTopicRepository | None, reference: TopicReference,
                 dataset: Literal["mock", "real"]) -> None:
        view = repository.open_active(allow_fallback=True) if repository is not None else None
        if view is None or view.embedding_space.dataset != dataset:
            raise HTTPException(503, "topic_serving_not_ready")
        self.view = view
        self._overview = view.overview_part()
        if (reference.serving_generation is not None
                and (reference.serving_generation, reference.serving_publication) != (view.generation, view.publication)):
            self.finish({})
            raise HTTPException(409, "topic_snapshot_changed")

    def read(self, *tables: str, topic_id: str | None = None) -> dict[str, TopicServingPart]:
        return {table: self.view.read_part(table, topic_id=topic_id) for table in tables}

    def finish(self, parts: dict[str, TopicServingPart]) -> FinalizedTopic:
        checked = self.view.finalize_response({**parts, "overview": self._overview})
        if checked["status"] != "ready":
            raise HTTPException(503, "topic_serving_not_ready")
        refs = checked["feature_references"]
        features = {}
        for name, state in checked["features"].items():
            feature = {"state": state}
            if state == "ready":
                feature["generation"] = refs[name]["generation"]
                if name == "search":
                    feature["publication"] = refs[name]["publication"]
            features[name] = feature
        return FinalizedTopic(checked["parts"], features, refs)


def _descending(value: datetime | float | None) -> float:
    if value is None:
        return float("inf")
    return -(value.timestamp() if isinstance(value, datetime) else value)


def list_topics(context: TopicRequest, query: TopicListQuery) -> TopicEnvelope[Page[TopicOverview]]:
    tables = []
    if query.source is not None:
        tables.append("topic_documents")
    if query.industry_code is not None:
        tables.append("topic_industries")
    checked = context.finish(context.read(*tables))
    rows = checked.parts["overview"]["topics"]
    if query.source is not None:
        ids = {row["topic_id"] for row in checked.rows("topic_documents") if row["source"] == query.source}
        rows = [row for row in rows if row["topic_id"] in ids]
    if query.industry_code is not None:
        checked.require_feature("industry")
        ids = {row["topic_id"] for row in checked.rows("topic_industries") if row["industry_code"] == query.industry_code}
        rows = [row for row in rows if row["topic_id"] in ids]

    def sort_key(topic: TopicOverview):
        window = topic.latest_window
        if query.sort == "documents":
            value = topic.catalog_document_count
        elif query.sort == "trend":
            value = window.trend_score if window else None
        else:
            value = window.last_mention_at if window else None
        return _descending(value), topic.topic_id

    topics = sorted((TopicOverview.model_validate(row) for row in rows), key=sort_key)
    return checked.envelope(query.page(topics))


def detail(context: TopicRequest, topic_id: str) -> TopicEnvelope[TopicDetail]:
    checked = context.finish(context.read("topic_events", "topic_industry_status", topic_id=topic_id))
    topic = checked.topic(topic_id)
    status = checked.parts.get("topic_industry_status", {}).get("rows", [])
    return checked.envelope(TopicDetail(
        **topic, industry=IndustryMappingStatus.model_validate(status[0]) if status else None,
        event_links_status=checked.parts["topic_events"]["event_links_status"],
    ))


def timeline(context: TopicRequest, topic_id: str, query: TopicTimelineQuery) -> TopicEnvelope[Page[TopicTimelineWindow]]:
    parts = context.read("topic_windows", topic_id=topic_id)
    parts.update(context.read("topic_window_sources", "topic_window_publishers"))
    checked = context.finish(parts)
    checked.topic(topic_id)

    sources, publishers = defaultdict(list), defaultdict(list)
    for row in checked.rows("topic_window_sources"):
        if query.source is None or row["source"] == query.source:
            sources[row["topic_window_id"]].append(row)
    for row in checked.rows("topic_window_publishers"):
        publishers[row["topic_window_id"]].append(row)
    windows = []
    for row in checked.rows("topic_windows"):
        window_id = row["topic_window_id"]
        start = datetime.fromisoformat(row["window_start"]).astimezone(UTC)
        if (query.start is None or query.start <= start) and (query.end is None or start < query.end):
            windows.append(TopicTimelineWindow(
                **row, sources=sorted(sources[window_id], key=lambda source: source["source"]),
                publishers=sorted(publishers[window_id], key=lambda publisher: (publisher["publisher_id"] is None,
                                                                                publisher["publisher_id"])),
            ))
    windows.sort(key=lambda window: (window.window_start, window.topic_window_id))
    return checked.envelope(query.page(windows))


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


def list_documents(context: TopicRequest, query: TopicPaging) -> TopicEnvelope[Page[TopicDocument]]:
    checked = context.finish(context.read("documents"))
    rows = sorted(checked.rows("documents"), key=lambda row: (row["source"], row["doc_id"], row["revision_id"]))
    page = query.page(rows)
    items = [
        TopicDocument.model_validate({**row, "canonical_url": evidence_link(row["canonical_url"])})
        for row in page.items
    ]
    return checked.envelope(Page(items=items, limit=page.limit, offset=page.offset, total=page.total))


def documents(context: TopicRequest, topic_id: str, query: TopicDocumentsQuery) -> TopicEnvelope[Page[TopicDocument]]:
    parts = context.read("topic_documents", topic_id=topic_id)
    parts.update(context.read("documents"))
    checked = context.finish(parts)
    checked.topic(topic_id)
    refs = {document_key(row) for row in checked.rows("topic_documents")
            if query.source is None or row["source"] == query.source}
    rows = [TopicDocument.model_validate(row) for row in checked.rows("documents") if document_key(row) in refs]
    rows.sort(key=lambda row: (row.source, row.doc_id, row.revision_id))
    return checked.envelope(query.page(rows))


def events(context: TopicRequest, topic_id: str, query: TopicPaging) -> TopicEnvelope[TopicEventPage]:
    checked = context.finish(context.read("topic_events", topic_id=topic_id))
    checked.topic(topic_id)
    links = sorted(checked.rows("topic_events"), key=lambda row: (row["event_generation"], row["event_id"]))
    page = query.page([TopicEventLink.model_validate(link) for link in links])
    return checked.envelope(TopicEventPage(
        items=page.items, limit=page.limit, offset=page.offset, total=page.total,
        event_links_status=checked.parts["topic_events"]["event_links_status"],
    ))


def industries(context: TopicRequest, topic_id: str, query: TopicIndustryQuery) -> TopicEnvelope[TopicIndustryGraph]:
    checked = context.finish(context.read(*INDUSTRY_KEYS, topic_id=topic_id))
    checked.topic(topic_id)
    checked.require_feature("industry")
    try:
        graph = industry_graph(checked.parts, checked.industry_provenance(), max_hops=query.max_hops,
                               node_limit=query.node_limit, edge_limit=query.edge_limit, path_limit=query.path_limit)
    except (KeyError, TypeError, ValueError):
        raise HTTPException(503, FEATURE_ERRORS["industry"]) from None
    return checked.envelope(graph)
