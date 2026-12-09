"""Typed v1 responses shared by the Serving reader and FastAPI OpenAPI."""

from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, computed_field

Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


class Record(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)


class Error(Record):
    code: str


class ErrorBody(Record):
    error: Error


class Generation(Record):
    dataset: Literal["real", "mock"]
    serving_generation: str
    gold_generation: str
    catalog_generation: str
    silver_snapshot: str
    industry_generation: str | None
    search_generation: str | None
    analysis_as_of: datetime
    scoring_version: str
    time_basis: str


class Envelope[T](Generation):
    stale: bool
    data: T


class Page[T](Record):
    items: list[T]
    limit: int
    offset: int
    total: int


class Paging(BaseModel):
    limit: Annotated[int, Query(ge=1, le=100)] = 20
    offset: Annotated[int, Query(ge=0)] = 0

    def page[T](self, records: list[T] | tuple[T, ...]) -> Page[T]:
        return Page(items=list(records[self.offset:self.offset + self.limit]), limit=self.limit,
                      offset=self.offset, total=len(records))


class Health(Record):
    status: Literal["ok"] = "ok"


class Status(Record):
    data_state: Literal["ready", "empty", "unavailable", "previous"]
    active: Generation | None
    loading_failed: bool
    events: int
    industry_available: bool
    search_state: Literal["index_unavailable", "ai_unconfigured", "ready_to_request"]


class Window(Record):
    event_id: str
    event_window_id: str
    window_start: datetime
    window_end: datetime
    document_count: int
    source_count: int
    covered_sources: int
    source_cohort_size: int
    coverage_complete: bool
    baseline_status: str
    baseline_mean: float | None = None
    baseline_total_documents: int | None = None
    baseline_windows_observed: int
    volume_score: float | None = None
    growth_score: float | None = None
    growth_raw_ratio: float | None = None
    diversity_score: float | None = None
    persistence_score: float | None = None
    recency_score: float | None = None
    confidence: float
    analysis_status: str
    trend_score: float | None = None


class WindowSource(Record):
    event_id: str
    event_window_id: str
    source: str
    source_covered: bool
    source_document_count: int | None = None
    source_observed_mentions: int
    source_feed_documents: int
    source_relative_rate: float | None = None
    coverage_evidence_refs: tuple[str, ...] = ()


class TimelineWindow(Window):
    sources: list[WindowSource]
    weights: dict[str, float]


class Event(Record):
    event_id: str
    title: str | None = None
    status: str
    representative_doc_id: str
    representative_revision_id: str
    first_observed_at: datetime
    last_observed_at: datetime
    document_count: int
    catalog_document_count: int
    sources: tuple[str, ...]


class EventOverview(Event):
    latest_window: Window | None
    analysis_status: str
    weights: dict[str, float]


class Document(Record):
    doc_id: str
    revision_id: str
    event_id: str | None = None
    title: str | None = None
    source: str
    source_record_id: str
    collection_id: str
    canonical_url: str | None = None
    bronze_sha256: str
    event_time: datetime | None = None
    published_at: datetime | None = None
    collected_at: datetime
    embedding_rights: str


class Source(Record):
    source: str
    name: str
    dataset: Literal["real", "mock"]
    collection_state: str
    analysis_state: str
    embedding_state: str
    metadata_count: int | None = None
    coverage_start: date | None = None
    coverage_end: date | None = None
    source_reported_zero_days: int | None = None
    used_calls: int | None = None
    remaining_calls: int | None = None
    source_url: str | None = None


class IndustrySource(Record):
    publisher: str
    distributor: str
    source_url: str
    source_sha256: str
    reference_year: int
    price_basis: str
    unit: str
    sheet: str
    classification: str
    limitations: tuple[str, ...]


class IndustryNode(IndustrySource):
    event_id: str
    industry_code: str
    industry_name: str
    is_mapped: bool

    @computed_field
    @property
    def id(self) -> str:
        return self.industry_code


class IndustryMapping(IndustrySource):
    event_id: str
    mapping_status: str
    mapping_algorithm_version: str
    industry_code: str | None = None
    industry_name: str | None = None
    relevance_score: float | None = None
    rank: int | None = None
    doc_id: str
    revision_id: str
    description: str | None = None
    description_ref: str | None = None
    profile_count: int
    official_product_count: int


class TradeLink(Record):
    supplier_code: str
    using_code: str
    amount_million_krw: int
    cell: str


class IndustryEdge(IndustrySource, TradeLink):
    event_id: str

    @computed_field
    @property
    def id(self) -> str:
        return self.cell

    @computed_field
    @property
    def source(self) -> str:
        return self.supplier_code

    @computed_field
    @property
    def target(self) -> str:
        return self.using_code


class IndustryPath(IndustrySource):
    event_id: str
    anchor_industry_code: str
    direction: Literal["supply_downstream", "demand_upstream", "within_industry"]
    hop_count: Literal[1, 2]
    path_codes: tuple[str, ...]
    route_id: str
    links: tuple[TradeLink, ...]


class IndustryGraph(Record):
    mappings: tuple[IndustryMapping, ...]
    nodes: list[IndustryNode]
    edges: list[IndustryEdge]
    paths: list[IndustryPath]
    max_hops: int
    node_limit: int
    edge_limit: int
    path_limit: int
    total_nodes: int
    total_edges: int
    total_paths: int
    truncated: bool


class IndustryProduct(IndustrySource):
    industry_code: str
    industry_name: str


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    target: Literal["documents", "events"] = "documents"
    top_k: int = Field(default=10, strict=True, ge=1, le=50)
    sources: tuple[Code, ...] = Field(default=(), max_length=10)
    event_id: Code | None = None
    industry_code: Code | None = None


class SearchMatch(Record):
    key: str
    document: Document
    event_id: str | None
    event_title: str | None
    cosine_similarity: float


class SearchResult(Record):
    target: Literal["documents", "events"]
    policy: Literal["cosine_similarity"] = "cosine_similarity"
    matches: list[SearchMatch]
