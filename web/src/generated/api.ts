// Generated from contracts/api/openapi.v1.json by npm run contracts.

export type Document = {
  doc_id: string
  revision_id: string
  event_id?: string | null
  title?: string | null
  source: string
  source_record_id: string
  collection_id: string
  canonical_url?: string | null
  bronze_sha256: string
  event_time?: string | null
  published_at?: string | null
  collected_at: string
  embedding_rights: string
}

export type Envelope_EventOverview_ = {
  dataset: "real" | "mock"
  serving_generation: string
  gold_generation: string
  catalog_generation: string
  silver_snapshot: string
  industry_generation: string | null
  search_generation: string | null
  analysis_as_of: string
  scoring_version: string
  time_basis: string
  stale: boolean
  data: EventOverview
}

export type Envelope_IndustryGraph_ = {
  dataset: "real" | "mock"
  serving_generation: string
  gold_generation: string
  catalog_generation: string
  silver_snapshot: string
  industry_generation: string | null
  search_generation: string | null
  analysis_as_of: string
  scoring_version: string
  time_basis: string
  stale: boolean
  data: IndustryGraph
}

export type Envelope_Page_Document__ = {
  dataset: "real" | "mock"
  serving_generation: string
  gold_generation: string
  catalog_generation: string
  silver_snapshot: string
  industry_generation: string | null
  search_generation: string | null
  analysis_as_of: string
  scoring_version: string
  time_basis: string
  stale: boolean
  data: Page_Document_
}

export type Envelope_Page_EventOverview__ = {
  dataset: "real" | "mock"
  serving_generation: string
  gold_generation: string
  catalog_generation: string
  silver_snapshot: string
  industry_generation: string | null
  search_generation: string | null
  analysis_as_of: string
  scoring_version: string
  time_basis: string
  stale: boolean
  data: Page_EventOverview_
}

export type Envelope_Page_IndustryProduct__ = {
  dataset: "real" | "mock"
  serving_generation: string
  gold_generation: string
  catalog_generation: string
  silver_snapshot: string
  industry_generation: string | null
  search_generation: string | null
  analysis_as_of: string
  scoring_version: string
  time_basis: string
  stale: boolean
  data: Page_IndustryProduct_
}

export type Envelope_Page_TimelineWindow__ = {
  dataset: "real" | "mock"
  serving_generation: string
  gold_generation: string
  catalog_generation: string
  silver_snapshot: string
  industry_generation: string | null
  search_generation: string | null
  analysis_as_of: string
  scoring_version: string
  time_basis: string
  stale: boolean
  data: Page_TimelineWindow_
}

export type Envelope_SearchResult_ = {
  dataset: "real" | "mock"
  serving_generation: string
  gold_generation: string
  catalog_generation: string
  silver_snapshot: string
  industry_generation: string | null
  search_generation: string | null
  analysis_as_of: string
  scoring_version: string
  time_basis: string
  stale: boolean
  data: SearchResult
}

export type Envelope_list_Source__ = {
  dataset: "real" | "mock"
  serving_generation: string
  gold_generation: string
  catalog_generation: string
  silver_snapshot: string
  industry_generation: string | null
  search_generation: string | null
  analysis_as_of: string
  scoring_version: string
  time_basis: string
  stale: boolean
  data: Array<Source>
}

export type Error = {
  code: string
}

export type ErrorBody = {
  error: Error
}

export type EventOverview = {
  event_id: string
  title?: string | null
  status: string
  representative_doc_id: string
  representative_revision_id: string
  first_observed_at: string
  last_observed_at: string
  document_count: number
  catalog_document_count: number
  sources: Array<string>
  latest_window: Window | null
  analysis_status: string
  weights: Record<string, number>
}

export type Generation = {
  dataset: "real" | "mock"
  serving_generation: string
  gold_generation: string
  catalog_generation: string
  silver_snapshot: string
  industry_generation: string | null
  search_generation: string | null
  analysis_as_of: string
  scoring_version: string
  time_basis: string
}

export type Health = {
  status?: "ok"
}

export type IndustryEdge = {
  supplier_code: string
  using_code: string
  amount_million_krw: number
  cell: string
  publisher: string
  distributor: string
  source_url: string
  source_sha256: string
  reference_year: number
  price_basis: string
  unit: string
  sheet: string
  classification: string
  limitations: Array<string>
  event_id: string
  id: string
  source: string
  target: string
}

export type IndustryGraph = {
  mappings: Array<IndustryMapping>
  nodes: Array<IndustryNode>
  edges: Array<IndustryEdge>
  paths: Array<IndustryPath>
  max_hops: number
  node_limit: number
  edge_limit: number
  path_limit: number
  total_nodes: number
  total_edges: number
  total_paths: number
  truncated: boolean
}

export type IndustryMapping = {
  publisher: string
  distributor: string
  source_url: string
  source_sha256: string
  reference_year: number
  price_basis: string
  unit: string
  sheet: string
  classification: string
  limitations: Array<string>
  event_id: string
  mapping_status: string
  mapping_algorithm_version: string
  industry_code?: string | null
  industry_name?: string | null
  relevance_score?: number | null
  rank?: number | null
  doc_id: string
  revision_id: string
  description?: string | null
  description_ref?: string | null
  profile_count: number
  official_product_count: number
}

export type IndustryNode = {
  publisher: string
  distributor: string
  source_url: string
  source_sha256: string
  reference_year: number
  price_basis: string
  unit: string
  sheet: string
  classification: string
  limitations: Array<string>
  event_id: string
  industry_code: string
  industry_name: string
  is_mapped: boolean
  id: string
}

export type IndustryPath = {
  publisher: string
  distributor: string
  source_url: string
  source_sha256: string
  reference_year: number
  price_basis: string
  unit: string
  sheet: string
  classification: string
  limitations: Array<string>
  event_id: string
  anchor_industry_code: string
  direction: "supply_downstream" | "demand_upstream" | "within_industry"
  hop_count: 1 | 2
  path_codes: Array<string>
  route_id: string
  links: Array<TradeLink>
}

export type IndustryProduct = {
  publisher: string
  distributor: string
  source_url: string
  source_sha256: string
  reference_year: number
  price_basis: string
  unit: string
  sheet: string
  classification: string
  limitations: Array<string>
  industry_code: string
  industry_name: string
}

export type Page_Document_ = {
  items: Array<Document>
  limit: number
  offset: number
  total: number
}

export type Page_EventOverview_ = {
  items: Array<EventOverview>
  limit: number
  offset: number
  total: number
}

export type Page_IndustryProduct_ = {
  items: Array<IndustryProduct>
  limit: number
  offset: number
  total: number
}

export type Page_TimelineWindow_ = {
  items: Array<TimelineWindow>
  limit: number
  offset: number
  total: number
}

export type SearchMatch = {
  key: string
  document: Document
  event_id: string | null
  event_title: string | null
  cosine_similarity: number
}

export type SearchRequest = {
  query: string
  target?: "documents" | "events"
  top_k?: number
  sources?: Array<string>
  event_id?: string | null
  industry_code?: string | null
}

export type SearchResult = {
  target: "documents" | "events"
  policy?: "cosine_similarity"
  matches: Array<SearchMatch>
}

export type Source = {
  source: string
  name: string
  dataset: "real" | "mock"
  collection_state: string
  analysis_state: string
  embedding_state: string
  metadata_count?: number | null
  coverage_start?: string | null
  coverage_end?: string | null
  source_reported_zero_days?: number | null
  used_calls?: number | null
  remaining_calls?: number | null
  source_url?: string | null
}

export type Status = {
  data_state: "ready" | "empty" | "unavailable" | "previous"
  active: Generation | null
  loading_failed: boolean
  events: number
  industry_available: boolean
  search_state: "index_unavailable" | "ai_unconfigured" | "ready_to_request"
}

export type TimelineWindow = {
  event_id: string
  event_window_id: string
  window_start: string
  window_end: string
  document_count: number
  source_count: number
  covered_sources: number
  source_cohort_size: number
  coverage_complete: boolean
  baseline_status: string
  baseline_mean?: number | null
  baseline_total_documents?: number | null
  baseline_windows_observed: number
  volume_score?: number | null
  growth_score?: number | null
  growth_raw_ratio?: number | null
  diversity_score?: number | null
  persistence_score?: number | null
  recency_score?: number | null
  confidence: number
  analysis_status: string
  trend_score?: number | null
  sources: Array<WindowSource>
  weights: Record<string, number>
}

export type TradeLink = {
  supplier_code: string
  using_code: string
  amount_million_krw: number
  cell: string
}

export type Window = {
  event_id: string
  event_window_id: string
  window_start: string
  window_end: string
  document_count: number
  source_count: number
  covered_sources: number
  source_cohort_size: number
  coverage_complete: boolean
  baseline_status: string
  baseline_mean?: number | null
  baseline_total_documents?: number | null
  baseline_windows_observed: number
  volume_score?: number | null
  growth_score?: number | null
  growth_raw_ratio?: number | null
  diversity_score?: number | null
  persistence_score?: number | null
  recency_score?: number | null
  confidence: number
  analysis_status: string
  trend_score?: number | null
}

export type WindowSource = {
  event_id: string
  event_window_id: string
  source: string
  source_covered: boolean
  source_document_count?: number | null
  source_observed_mentions: number
  source_feed_documents: number
  source_relative_rate?: number | null
  coverage_evidence_refs?: Array<string>
}

export type Responses = {
  '/health': Health
  '/ready': Status
  '/api/v1/status': Status
  '/api/v1/events': Envelope_Page_EventOverview__
  '/api/v1/trends': Envelope_Page_EventOverview__
  '/api/v1/events/{event_id}': Envelope_EventOverview_
  '/api/v1/events/{event_id}/timeline': Envelope_Page_TimelineWindow__
  '/api/v1/events/{event_id}/documents': Envelope_Page_Document__
  '/api/v1/events/{event_id}/industries': Envelope_IndustryGraph_
  '/api/v1/industries': Envelope_Page_IndustryProduct__
  '/api/v1/sources': Envelope_list_Source__
  '/api/v1/search': Envelope_SearchResult_
}
