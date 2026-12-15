<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { ApiError, call } from '../api.ts'
import { optional, session, useSnapshot } from '../data.ts'
import { matchesLinkedEvent } from '../topic-display.ts'
import { number, time } from '../format.ts'
import Panel from '../components/Panel.vue'
import Badge from '../components/Badge.vue'
import Icon from '../components/Icon.vue'
import DataState from '../components/DataState.vue'
import ScoreBreakdown from '../components/ScoreBreakdown.vue'
import TrendChart from '../components/TrendChart.vue'
import IndustryGraph from '../components/IndustryGraph.vue'
import EvidencePanel from '../components/EvidencePanel.vue'
import Pagination from '../components/Pagination.vue'

const route = useRoute()
const id = computed(() => String(route.params.eventId ?? ''))
const linkedCatalog = computed(() => typeof route.query.catalog === 'string' ? route.query.catalog : '')
const offset = ref(0)
const limit = 12
watch([id, () => session.active.value?.serving_generation], () => { offset.value = 0 }, { flush: 'sync' })
const { value, error, loading, retry } = useSnapshot(async (expected, signal) => {
  const options = { eventId: id.value, expected, signal }
  // Topic navigation pins the Event identity before any related evidence is displayed.
  const pinnedEvent = linkedCatalog.value ? await call('/api/v1/events/{event_id}', options) : undefined
  if (pinnedEvent && !matchesLinkedEvent(id.value, linkedCatalog.value, pinnedEvent)) throw new ApiError('topic_event_snapshot_changed')
  const [event, timeline, direct, extended] = await Promise.all([
    pinnedEvent ?? call('/api/v1/events/{event_id}', options),
    call('/api/v1/events/{event_id}/timeline', { ...options, query: { limit: 100 } }),
    ...[1, 2].map(max_hops => expected.industry_generation ? optional(call('/api/v1/events/{event_id}/industries', {
      ...options, query: { max_hops, node_limit: 33, edge_limit: 132, path_limit: 132 },
    }), ['industry_not_ready']) : null),
  ])
  return { event: event.data, rows: timeline.data.items, timelineTotal: timeline.data.total, basis: timeline.time_basis, graph: direct?.data ?? null, extended: extended?.data ?? null }
}, [id, linkedCatalog])
const docs = useSnapshot(async (expected, signal) => (await call('/api/v1/events/{event_id}/documents', {
  eventId: id.value, expected, signal, query: { limit, offset: offset.value },
})).data, [id, offset])
const { value: documents, loading: docsLoading, error: docsError } = docs
const failure = computed(() => error.value ?? (!session.active.value ? session.blockedReason.value : null))
function refresh() { void session.refresh(); retry() }
</script>
<template>
  <nav class="breadcrumb" aria-label="현재 경로"><RouterLink to="/events">사건 탐색</RouterLink><Icon name="chevron" :size="12" /><span>사건 상세</span></nav>
  <DataState v-if="failure || loading || !value" :error="failure" :loading="loading" @retry="refresh" />
  <template v-else>
    <div class="page-heading">
      <div><h1>{{ value.event.title ?? '제목 미제공' }}</h1><p class="mono wrap">{{ value.event.event_id }}</p></div>
      <div class="heading-actions"><Badge :value="value.event.status" dots /><Badge :value="value.event.analysis_status" /></div>
    </div>
    <div class="observations">
      <div><span>최초 관측 · UTC</span><strong>{{ time(value.event.first_observed_at) }}</strong></div>
      <div><span>최근 관측 · UTC</span><strong>{{ time(value.event.last_observed_at) }}</strong></div>
      <div><span>고유 문서</span><strong>{{ number(value.event.document_count) }}건</strong></div>
      <div><span>출처</span><strong>{{ value.event.sources.join(', ') || '—' }}</strong></div>
    </div>
    <div class="analysis-grid">
      <Panel title="사건 시계열" class="span-8">
        <TrendChart v-if="value.rows.length" :rows="value.rows" :basis="value.basis" />
        <DataState v-else empty="게시된 시계열이 없습니다." />
        <p v-if="value.timelineTotal > value.rows.length" class="panel-note">총 {{ value.timelineTotal }}개 시간창 중 {{ value.rows.length }}개 표시</p>
      </Panel>
      <Panel title="트렌드 점수 구성" subtitle="분석 점수와 근거" class="span-4"><ScoreBreakdown :event="value.event" /></Panel>
      <Panel title="산업 관계 네트워크" subtitle="공급 → 사용 · 공식 산업연관표" class="span-12">
        <template #action><RouterLink class="panel-link" :to="{ name:'industry', query:{event:id} }">그래프 분석 <Icon name="arrow" :size="16" /></RouterLink></template>
        <IndustryGraph v-if="value.graph" :graph="value.graph" :extended-graph="value.extended" />
        <DataState v-else empty="현재 세대에 산업 분석이 없습니다." />
      </Panel>
      <Panel title="근거 문서" :subtitle="documents ? `총 ${documents.total}건` : undefined" class="span-12">
        <DataState v-if="docsError || docsLoading || !documents" :error="docsError" :loading="docsLoading" @retry="docs.retry" />
        <template v-else><EvidencePanel :docs="documents.items" /><Pagination :offset="documents.offset" :total="documents.total" :limit="documents.limit" @move="offset = $event" /></template>
      </Panel>
    </div>
  </template>
</template>
