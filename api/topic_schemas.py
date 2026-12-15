"""Topic HTTP input and allowlisted output models."""

from datetime import datetime
from typing import Annotated, Literal, Self, TypedDict

from fastapi import Query
from pydantic import (
    AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, computed_field, model_validator,
)

from analysis.search_contract import HASH
from analysis.topic_serving_store import PUBLICATION, PublicationRef
from api.schemas import Code, Page, Paging, Record

ServingGeneration = Annotated[str, StringConstraints(pattern=f"^{HASH.pattern}$")]
ServingPublication = Annotated[str, StringConstraints(pattern=f"^{PUBLICATION.pattern}$")]
EventLinksStatus = Literal["linked", "not_linked"]


def parse_query_datetime(value: str | datetime) -> datetime:
    return datetime.fromisoformat(value) if isinstance(value, str) else value


TopicQueryDatetime = Annotated[AwareDatetime, BeforeValidator(parse_query_datetime)]


class TopicReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    serving_generation: ServingGeneration | None = None
    serving_publication: ServingPublication | None = None

    @model_validator(mode="after")
    def check_reference(self) -> Self:
        if self.serving_generation is not None:
            PublicationRef(self.serving_generation, self.serving_publication)
        elif self.serving_publication is not None:
            raise ValueError("A publication requires its logical generation")
        return self


class TopicPaging(TopicReference, Paging):
    @model_validator(mode="after")
    def check_paging_reference(self) -> Self:
        if self.offset and self.serving_generation is None:
            raise ValueError("An offset requires its logical generation")
        return self


class TopicCandidatePaging(Paging):
    model_config = ConfigDict(extra="forbid")
    candidate_generation: ServingGeneration | None = None

    @model_validator(mode="after")
    def check_paging_reference(self) -> Self:
        if self.offset and self.candidate_generation is None:
            raise ValueError("An offset requires the candidate generation")
        return self


class TopicCandidateDocument(Record):
    document_id: str | None
    document_revision: str | None
    title: str | None
    url: str | None


class TopicCandidateSummary(Record):
    candidate_id: ServingGeneration
    document_count: Annotated[int, Field(ge=2)]
    min_similarity: Annotated[float, Field(ge=-1, le=1)]
    max_similarity: Annotated[float, Field(ge=-1, le=1)]
    documents: list[TopicCandidateDocument]


class TopicCandidatePage(Record):
    dataset: Literal["mock", "real"]
    candidate_generation: ServingGeneration
    topic_input_generation: ServingGeneration
    similarity_threshold: Annotated[float, Field(ge=0, le=1)]
    data: Page[TopicCandidateSummary]


class TopicListQuery(TopicPaging):
    source: Code | None = None
    industry_code: Code | None = None
    sort: Literal["recent", "trend", "documents"] = "recent"


class TopicTimelineQuery(TopicPaging):
    source: Code | None = None
    start: TopicQueryDatetime | None = None
    end: TopicQueryDatetime | None = None


class TopicDocumentsQuery(TopicPaging):
    source: Code | None = None


class TopicIndustryQuery(TopicReference):
    max_hops: Annotated[int, Query(ge=1, le=2)] = 2
    node_limit: Annotated[int, Query(ge=1, le=100)] = 40
    edge_limit: Annotated[int, Query(ge=1, le=500)] = 150
    path_limit: Annotated[int, Query(ge=1, le=500)] = 100


class IndustryReady(Record):
    state: Literal["ready"]
    generation: str


class SearchReady(IndustryReady):
    publication: str


class FeatureUnavailable(Record):
    state: Literal["not_ready", "corrupt", "stale_parent", "unavailable"]


IndustryFeature = Annotated[IndustryReady | FeatureUnavailable, Field(discriminator="state")]
SearchFeature = Annotated[SearchReady | FeatureUnavailable, Field(discriminator="state")]


class TopicFeatures(TypedDict, total=False):
    industry: IndustryFeature
    search: SearchFeature


class TopicEnvelope[T](Record):
    dataset: Literal["mock", "real"]
    serving_generation: ServingGeneration
    serving_publication: ServingPublication | None
    topic_gold_generation: str
    topic_catalog_generation: str
    topic_input_generation: str
    silver_snapshot: str
    analysis_as_of: AwareDatetime
    input_as_of: AwareDatetime
    published_at: AwareDatetime
    stale: bool
    features: TopicFeatures
    data: T


class TopicWindow(Record):
    topic_id: str
    topic_window_id: str
    window_start: AwareDatetime
    window_end: AwareDatetime
    observed_document_count: int
    document_count: int | None
    observed_source_count: int
    covered_sources: int
    source_cohort_size: int
    coverage_complete: bool
    last_mention_at: AwareDatetime | None
    baseline_windows_observed: int
    baseline_total_documents: int | None
    baseline_mean: float | None
    baseline_status: str
    persistence_windows_observed: int
    active_windows: int
    growth_raw_ratio: float | None
    volume_score: float | None
    growth_score: float | None
    diversity_score: float | None
    persistence_score: float | None
    recency_score: float | None
    trend_score: float | None
    confidence: float
    diversity_status: str
    analysis_status: str
    scoring_version: str
    verified_publisher_count: int
    participating_publisher_count: int
    publisher_cohort_size: int
    publisher_participation_rate: float | None
    publisher_participation_status: str


class TopicWindowSource(Record):
    topic_window_id: str
    window_start: AwareDatetime
    window_end: AwareDatetime
    source: str
    source_observed_mentions: int
    source_document_count: int | None
    source_relative_rate: float | None


class TopicWindowPublisher(Record):
    topic_window_id: str
    window_start: AwareDatetime
    window_end: AwareDatetime
    publisher_id: str | None
    publisher_observed_mentions: int
    publisher_document_count: int | None
    publisher_relative_rate: float | None


class TopicTimelineWindow(TopicWindow):
    sources: list[TopicWindowSource]
    publishers: list[TopicWindowPublisher]


class TopicOverview(Record):
    topic_id: str
    status: str
    catalog_document_count: int
    undated_eligible_document_count: int
    first_dated_window: AwareDatetime | None
    latest_window: TopicWindow | None


class IndustryMappingStatus(Record):
    mapping_status: Literal["mapped", "inactive", "no_match", "insufficient_evidence"]
    reason_code: str | None
    eligible_document_count: int
    profile_count: int
    official_product_count: int
    candidate_count: int
    mapped_count: int


class TopicDetail(TopicOverview):
    industry: IndustryMappingStatus | None
    event_links_status: EventLinksStatus


class DocumentReference(Record):
    source: str
    doc_id: str
    revision_id: str


class TopicDocument(DocumentReference):
    title: str | None
    canonical_url: str | None


class TopicEventLink(Record):
    event_generation: str
    event_id: str
    evidence: list[DocumentReference]


class TopicEventPage(Page[TopicEventLink]):
    event_links_status: EventLinksStatus


class IndustryProvenance(Record):
    publisher: str
    distributor: str
    source_url: str
    source_sha256: str
    reference_year: int
    price_basis: str
    unit: str
    sheet: str


class TopicIndustryEvidence(DocumentReference):
    document_relevance_score: float
    evidence_rank: int


class TopicIndustryMapping(Record):
    industry_code: str
    industry_name: str
    relevance_score: float
    rank: int
    evidence: list[TopicIndustryEvidence]


class TopicIndustryNode(Record):
    industry_code: str
    industry_name: str
    is_mapped: bool

    @computed_field
    @property
    def id(self) -> str:
        return self.industry_code


class TopicIndustryEdge(Record):
    source_sha256: str
    cell: str
    supplier_code: str
    using_code: str
    amount_million_krw: int

    @computed_field
    @property
    def id(self) -> str:
        return f"{self.source_sha256}:{self.cell}"

    @computed_field
    @property
    def source(self) -> str:
        return self.supplier_code

    @computed_field
    @property
    def target(self) -> str:
        return self.using_code


class TopicIndustryPath(Record):
    route_id: str
    anchor_industry_code: str
    direction: Literal["supply_downstream", "demand_upstream", "within_industry"]
    hop_count: Literal[1, 2]
    path_codes: tuple[str, ...]
    edge_ids: tuple[str, ...]


class TopicIndustryGraph(Record):
    status: IndustryMappingStatus
    provenance: IndustryProvenance
    mappings: list[TopicIndustryMapping]
    nodes: list[TopicIndustryNode]
    edges: list[TopicIndustryEdge]
    paths: list[TopicIndustryPath]
    max_hops: int
    node_limit: int
    edge_limit: int
    path_limit: int
    total_nodes: int
    total_edges: int
    total_paths: int
    truncated: bool


class TopicSearchRequest(TopicReference):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    target: Literal["documents", "topics"] = "documents"
    top_k: int = Field(default=10, strict=True, ge=1, le=50)
    sources: tuple[Code, ...] = Field(default=(), max_length=10)
    topic_id: Code | None = None

    @model_validator(mode="after")
    def check_target_filters(self) -> Self:
        if self.target == "topics" and self.model_fields_set & {"sources", "topic_id"}:
            raise ValueError("Topic search does not support document filters")
        return self


class TopicSearchTopicHit(Record):
    rank: int
    cosine_similarity: float
    topic_id: str


class TopicSearchDocumentHit(Record):
    rank: int
    cosine_similarity: float
    document: TopicDocument


class TopicSearchTopics(Record):
    target: Literal["topics"]
    policy: Literal["cosine_similarity"] = "cosine_similarity"
    matches: list[TopicSearchTopicHit]


class TopicSearchDocuments(Record):
    target: Literal["documents"]
    policy: Literal["cosine_similarity"] = "cosine_similarity"
    matches: list[TopicSearchDocumentHit]


TopicSearchResult = Annotated[TopicSearchTopics | TopicSearchDocuments, Field(discriminator="target")]
