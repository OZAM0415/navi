// Generated from contracts/api/openapi.topic.v1.json by npm run contracts.

export type ComponentStatus = {
  name: string
  state?: "healthy" | "running" | "pending" | "disabled" | "blocked" | "failed" | "unknown"
  evidence?: "response" | "configuration" | "ledger" | "publication" | "probe" | "none"
  reason?: string | null
  observed_at?: string | null
  counts?: Record<string, number>
  generation?: string | null
  publication?: string | null
  analysis_as_of?: string | null
  published_at?: string | null
  schedule?: string | null
}

export type DocumentReference = {
  source: string
  doc_id: string
  revision_id: string
}

export type FeatureUnavailable = {
  state: "not_ready" | "corrupt" | "stale_parent" | "unavailable"
}

export type IndustryMappingStatus = {
  mapping_status: "mapped" | "inactive" | "no_match" | "insufficient_evidence"
  reason_code: string | null
  eligible_document_count: number
  profile_count: number
  official_product_count: number
  candidate_count: number
  mapped_count: number
}

export type IndustryProvenance = {
  publisher: string
  distributor: string
  source_url: string
  source_sha256: string
  reference_year: number
  price_basis: string
  unit: string
  sheet: string
}

export type IndustryReady = {
  state: "ready"
  generation: string
}

export type JobStatus = {
  name: string
  state?: "healthy" | "running" | "pending" | "disabled" | "blocked" | "failed" | "unknown"
  result?: "succeeded" | "running" | "skipped" | "blocked" | "failed" | "interrupted" | null
  reason?: string | null
  started_at?: string | null
  finished_at?: string | null
  last_success_at?: string | null
  elapsed_seconds?: number | null
}

export type OperationsStatus = {
  dataset?: "real"
  checked_at: string
  components: Array<ComponentStatus>
  jobs: Array<JobStatus>
}

export type Page_SingletonTopicOverview_ = {
  items: Array<SingletonTopicOverview>
  limit: number
  offset: number
  total: number
}

export type Page_TopicCandidateSummary_ = {
  items: Array<TopicCandidateSummary>
  limit: number
  offset: number
  total: number
}

export type Page_TopicDocument_ = {
  items: Array<TopicDocument>
  limit: number
  offset: number
  total: number
}

export type Page_TopicOverview_ = {
  items: Array<TopicOverview>
  limit: number
  offset: number
  total: number
}

export type Page_TopicTimelineWindow_ = {
  items: Array<TopicTimelineWindow>
  limit: number
  offset: number
  total: number
}

export type SearchReady = {
  state: "ready"
  generation: string
  publication: string
}

export type SingletonTopicDetail = {
  topic_id: string
  representative: DocumentReference
  representative_title: string | null
  document_count: number
  sources: Array<string>
  first_discovered_at: string
  updated_at: string
  documents: Array<TopicDocument>
}

export type SingletonTopicOverview = {
  topic_id: string
  representative: DocumentReference
  representative_title: string | null
  document_count: number
  sources: Array<string>
  first_discovered_at: string
  updated_at: string
}

export type TopicCandidateDocument = {
  document_id: string | null
  document_revision: string | null
  title: string | null
  url: string | null
}

export type TopicCandidatePage = {
  dataset: "mock" | "real"
  candidate_generation: string
  topic_input_generation: string
  similarity_threshold: number
  data: Page_TopicCandidateSummary_
}

export type TopicCandidateSummary = {
  candidate_id: string
  document_count: number
  min_similarity: number
  max_similarity: number
  documents: Array<TopicCandidateDocument>
}

export type TopicDetail = {
  topic_id: string
  status: string
  catalog_document_count: number
  undated_eligible_document_count: number
  first_dated_window: string | null
  latest_window: TopicWindow | null
  industry: IndustryMappingStatus | null
  event_links_status: "linked" | "not_linked"
}

export type TopicDocument = {
  source: string
  doc_id: string
  revision_id: string
  title: string | null
  canonical_url: string | null
}

export type TopicEnvelope_Annotated_Union_TopicSearchTopics__TopicSearchDocuments___FieldInfo_annotation_NoneType__required_True__discriminator__target____ = {
  dataset: "mock" | "real"
  serving_generation: string
  serving_publication: string | null
  topic_gold_generation: string
  topic_catalog_generation: string
  topic_input_generation: string
  silver_snapshot: string
  analysis_as_of: string
  input_as_of: string
  published_at: string
  stale: boolean
  features: TopicFeatures
  data: TopicSearchTopics | TopicSearchDocuments
}

export type TopicEnvelope_Page_SingletonTopicOverview__ = {
  dataset: "mock" | "real"
  serving_generation: string
  serving_publication: string | null
  topic_gold_generation: string
  topic_catalog_generation: string
  topic_input_generation: string
  silver_snapshot: string
  analysis_as_of: string
  input_as_of: string
  published_at: string
  stale: boolean
  features: TopicFeatures
  data: Page_SingletonTopicOverview_
}

export type TopicEnvelope_Page_TopicDocument__ = {
  dataset: "mock" | "real"
  serving_generation: string
  serving_publication: string | null
  topic_gold_generation: string
  topic_catalog_generation: string
  topic_input_generation: string
  silver_snapshot: string
  analysis_as_of: string
  input_as_of: string
  published_at: string
  stale: boolean
  features: TopicFeatures
  data: Page_TopicDocument_
}

export type TopicEnvelope_Page_TopicOverview__ = {
  dataset: "mock" | "real"
  serving_generation: string
  serving_publication: string | null
  topic_gold_generation: string
  topic_catalog_generation: string
  topic_input_generation: string
  silver_snapshot: string
  analysis_as_of: string
  input_as_of: string
  published_at: string
  stale: boolean
  features: TopicFeatures
  data: Page_TopicOverview_
}

export type TopicEnvelope_Page_TopicTimelineWindow__ = {
  dataset: "mock" | "real"
  serving_generation: string
  serving_publication: string | null
  topic_gold_generation: string
  topic_catalog_generation: string
  topic_input_generation: string
  silver_snapshot: string
  analysis_as_of: string
  input_as_of: string
  published_at: string
  stale: boolean
  features: TopicFeatures
  data: Page_TopicTimelineWindow_
}

export type TopicEnvelope_SingletonTopicDetail_ = {
  dataset: "mock" | "real"
  serving_generation: string
  serving_publication: string | null
  topic_gold_generation: string
  topic_catalog_generation: string
  topic_input_generation: string
  silver_snapshot: string
  analysis_as_of: string
  input_as_of: string
  published_at: string
  stale: boolean
  features: TopicFeatures
  data: SingletonTopicDetail
}

export type TopicEnvelope_TopicDetail_ = {
  dataset: "mock" | "real"
  serving_generation: string
  serving_publication: string | null
  topic_gold_generation: string
  topic_catalog_generation: string
  topic_input_generation: string
  silver_snapshot: string
  analysis_as_of: string
  input_as_of: string
  published_at: string
  stale: boolean
  features: TopicFeatures
  data: TopicDetail
}

export type TopicEnvelope_TopicEventPage_ = {
  dataset: "mock" | "real"
  serving_generation: string
  serving_publication: string | null
  topic_gold_generation: string
  topic_catalog_generation: string
  topic_input_generation: string
  silver_snapshot: string
  analysis_as_of: string
  input_as_of: string
  published_at: string
  stale: boolean
  features: TopicFeatures
  data: TopicEventPage
}

export type TopicEnvelope_TopicIndustryGraph_ = {
  dataset: "mock" | "real"
  serving_generation: string
  serving_publication: string | null
  topic_gold_generation: string
  topic_catalog_generation: string
  topic_input_generation: string
  silver_snapshot: string
  analysis_as_of: string
  input_as_of: string
  published_at: string
  stale: boolean
  features: TopicFeatures
  data: TopicIndustryGraph
}

export type TopicEventLink = {
  event_generation: string
  event_id: string
  evidence: Array<DocumentReference>
}

export type TopicEventPage = {
  items: Array<TopicEventLink>
  limit: number
  offset: number
  total: number
  event_links_status: "linked" | "not_linked"
}

export type TopicFeatures = {
  industry?: IndustryReady | FeatureUnavailable
  search?: SearchReady | FeatureUnavailable
}

export type TopicIndustryEdge = {
  source_sha256: string
  cell: string
  supplier_code: string
  using_code: string
  amount_million_krw: number
  id: string
  source: string
  target: string
}

export type TopicIndustryEvidence = {
  source: string
  doc_id: string
  revision_id: string
  document_relevance_score: number
  evidence_rank: number
}

export type TopicIndustryGraph = {
  status: IndustryMappingStatus
  provenance: IndustryProvenance
  mappings: Array<TopicIndustryMapping>
  nodes: Array<TopicIndustryNode>
  edges: Array<TopicIndustryEdge>
  paths: Array<TopicIndustryPath>
  max_hops: number
  node_limit: number
  edge_limit: number
  path_limit: number
  total_nodes: number
  total_edges: number
  total_paths: number
  truncated: boolean
}

export type TopicIndustryMapping = {
  industry_code: string
  industry_name: string
  relevance_score: number
  rank: number
  evidence: Array<TopicIndustryEvidence>
}

export type TopicIndustryNode = {
  industry_code: string
  industry_name: string
  is_mapped: boolean
  id: string
}

export type TopicIndustryPath = {
  route_id: string
  anchor_industry_code: string
  direction: "supply_downstream" | "demand_upstream" | "within_industry"
  hop_count: 1 | 2
  path_codes: Array<string>
  edge_ids: Array<string>
}

export type TopicOverview = {
  topic_id: string
  status: string
  catalog_document_count: number
  undated_eligible_document_count: number
  first_dated_window: string | null
  latest_window: TopicWindow | null
}

export type TopicSearchDocumentHit = {
  rank: number
  cosine_similarity: number
  document: TopicDocument
}

export type TopicSearchDocuments = {
  target: "documents"
  policy?: "cosine_similarity"
  matches: Array<TopicSearchDocumentHit>
}

export type TopicSearchRequest = {
  serving_generation?: string | null
  serving_publication?: string | null
  query: string
  target?: "documents" | "topics"
  top_k?: number
  sources?: Array<string>
  topic_id?: string | null
}

export type TopicSearchTopicHit = {
  rank: number
  cosine_similarity: number
  topic_id: string
}

export type TopicSearchTopics = {
  target: "topics"
  policy?: "cosine_similarity"
  matches: Array<TopicSearchTopicHit>
}

export type TopicTimelineWindow = {
  topic_id: string
  topic_window_id: string
  window_start: string
  window_end: string
  observed_document_count: number
  document_count: number | null
  observed_source_count: number
  covered_sources: number
  source_cohort_size: number
  coverage_complete: boolean
  last_mention_at: string | null
  baseline_windows_observed: number
  baseline_total_documents: number | null
  baseline_mean: number | null
  baseline_status: string
  persistence_windows_observed: number
  active_windows: number
  growth_raw_ratio: number | null
  volume_score: number | null
  growth_score: number | null
  diversity_score: number | null
  persistence_score: number | null
  recency_score: number | null
  trend_score: number | null
  confidence: number
  diversity_status: string
  analysis_status: string
  scoring_version: string
  verified_publisher_count: number
  participating_publisher_count: number
  publisher_cohort_size: number
  publisher_participation_rate: number | null
  publisher_participation_status: string
  sources: Array<TopicWindowSource>
  publishers: Array<TopicWindowPublisher>
}

export type TopicWindow = {
  topic_id: string
  topic_window_id: string
  window_start: string
  window_end: string
  observed_document_count: number
  document_count: number | null
  observed_source_count: number
  covered_sources: number
  source_cohort_size: number
  coverage_complete: boolean
  last_mention_at: string | null
  baseline_windows_observed: number
  baseline_total_documents: number | null
  baseline_mean: number | null
  baseline_status: string
  persistence_windows_observed: number
  active_windows: number
  growth_raw_ratio: number | null
  volume_score: number | null
  growth_score: number | null
  diversity_score: number | null
  persistence_score: number | null
  recency_score: number | null
  trend_score: number | null
  confidence: number
  diversity_status: string
  analysis_status: string
  scoring_version: string
  verified_publisher_count: number
  participating_publisher_count: number
  publisher_cohort_size: number
  publisher_participation_rate: number | null
  publisher_participation_status: string
}

export type TopicWindowPublisher = {
  topic_window_id: string
  window_start: string
  window_end: string
  publisher_id: string | null
  publisher_observed_mentions: number
  publisher_document_count: number | null
  publisher_relative_rate: number | null
}

export type TopicWindowSource = {
  topic_window_id: string
  window_start: string
  window_end: string
  source: string
  source_observed_mentions: number
  source_document_count: number | null
  source_relative_rate: number | null
}

export type TopicResponses = {
  '/api/v1/topics': TopicEnvelope_Page_TopicOverview__
  '/api/v1/topics/documents': TopicEnvelope_Page_TopicDocument__
  '/api/v1/topics/candidates': TopicCandidatePage
  '/api/v1/topics/search': TopicEnvelope_Annotated_Union_TopicSearchTopics__TopicSearchDocuments___FieldInfo_annotation_NoneType__required_True__discriminator__target____
  '/api/v1/topics/{topic_id}': TopicEnvelope_TopicDetail_
  '/api/v1/topics/{topic_id}/timeline': TopicEnvelope_Page_TopicTimelineWindow__
  '/api/v1/topics/{topic_id}/documents': TopicEnvelope_Page_TopicDocument__
  '/api/v1/topics/{topic_id}/events': TopicEnvelope_TopicEventPage_
  '/api/v1/topics/{topic_id}/industries': TopicEnvelope_TopicIndustryGraph_
  '/api/v2/topics': TopicEnvelope_Page_SingletonTopicOverview__
  '/api/v2/topics/{topic_id}': TopicEnvelope_SingletonTopicDetail_
  '/api/v1/operations/status': OperationsStatus
}

export type TopicEnvelope = TopicResponses[Exclude<keyof TopicResponses, '/api/v1/topics/candidates' | '/api/v1/operations/status'>]

export type TopicIndustryResponse = TopicResponses['/api/v1/topics/{topic_id}/industries']

export type TopicSearchResult = TopicResponses['/api/v1/topics/search']['data']
