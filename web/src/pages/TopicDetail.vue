<script setup lang="ts">
import { computed, defineAsyncComponent, ref } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { ApiError, call } from '../api.ts'
import { topicCall } from '../topic-api.ts'
import { linkedTopicReference, topicNavigation, useTopicView, type TopicReference } from '../topic-view.ts'
import { matchesLinkedEvent, requireTopicAccess, topicMetadata, topicSourceLabel } from '../topic-display.ts'
import { realTopicOperations, realTopicPreview, topicQueryEnabled } from '../topic-mode.ts'
import { operationFeature } from '../operations-state.ts'
import { operationsFeatureMessage } from '../operations-display.ts'
import { generation, label, number, time } from '../format.ts'
import type { TopicResponses } from '../generated/topic-api.ts'
import Panel from '../components/Panel.vue'
import Badge from '../components/Badge.vue'
import Icon from '../components/Icon.vue'
import DataState from '../components/DataState.vue'
import Pagination from '../components/Pagination.vue'
import TrendChart from '../components/TrendChart.vue'
import TopicMetadata from '../components/TopicMetadata.vue'
import TopicDocuments from '../components/TopicDocuments.vue'

const TopicIndustryGraph = defineAsyncComponent(() => import('../components/TopicIndustryGraph.vue'))
const id = String(useRoute().params.topicId ?? '')
const operational = realTopicOperations()
const queryEnabled = topicQueryEnabled()
const tabs = { timeline: '시계열', documents: '관련 문서', events: '관련 사건', industries: '산업 관계' } as const
type Tab = keyof typeof tabs
const selected = ref<Tab>('timeline')
const offset = ref(0)
const hops = ref<1 | 2>(1)
const source = ref('')
const start = ref('')
const end = ref('')
const filters = ref({ source: '', start: '', end: '' })
const limit = 10

type Part = (
  | ({ kind: 'timeline' } & TopicResponses['/api/v1/topics/{topic_id}/timeline'])
  | ({ kind: 'documents' } & TopicResponses['/api/v1/topics/{topic_id}/documents'])
  | ({ kind: 'industries' } & TopicResponses['/api/v1/topics/{topic_id}/industries'])
  | ({ kind: 'events'; checked: Array<{ valid: boolean; title: string | null }> } & TopicResponses['/api/v1/topics/{topic_id}/events'])
)
const { core, part, error, partError, loading, partLoading, changed, refresh, run } = useTopicView(
  (expected, signal) => {
    requireTopicAccess()
    return topicCall('/api/v1/topics/{topic_id}', { topicId: id, expected, signal })
  },
  () => { offset.value = 0; hops.value = 1 },
  loadPart,
  linkedTopicReference(),
)

const rows = computed(() => part.value?.kind === 'timeline' ? part.value.data.items : [])
const plotted = computed(() => rows.value.map(row => ({ ...row, document_count: row.observed_document_count })))
const metadata = computed(() => topicMetadata(core.value, part.value))
const page = computed(() => part.value?.kind === 'industries' ? undefined : part.value?.data)
const industryFeature = computed(() => operationFeature('industry_gold', core.value))
const industryEnabled = computed(() => core.value !== null && allowsIndustry(core.value))
const searchEnabled = computed(() => !operational || queryEnabled && operationFeature('topic_search', core.value)?.state === 'healthy')

function allowsIndustry(expected: TopicReference) {
  if (!operational) return true
  const feature = core.value?.features.industry
  return operationFeature('industry_gold', expected)?.state === 'healthy' && (!feature || feature.state === 'ready')
}

function utc(value: string) {
  return /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T00:00:00Z` : undefined
}

async function loadPart(expected: TopicReference, signal: AbortSignal): Promise<Part> {
  const options = { topicId: id, expected, signal }
  const paging = { limit, offset: offset.value }
  switch (selected.value) {
    case 'timeline':
      return { kind: 'timeline', ...await topicCall('/api/v1/topics/{topic_id}/timeline', {
        ...options, query: { ...paging, source: filters.value.source, start: utc(filters.value.start), end: utc(filters.value.end) },
      }) }
    case 'documents':
      return { kind: 'documents', ...await topicCall('/api/v1/topics/{topic_id}/documents', { ...options, query: { ...paging, source: filters.value.source } }) }
    case 'industries':
      if (!allowsIndustry(expected)) throw new ApiError('industry_not_ready')
      return { kind: 'industries', ...await topicCall('/api/v1/topics/{topic_id}/industries', {
        ...options, query: hops.value === 1
          ? { max_hops: 1 }
          : { max_hops: 2, node_limit: 100, edge_limit: 500, path_limit: 500 },
      }) }
    case 'events': {
      const response = await topicCall('/api/v1/topics/{topic_id}/events', { ...options, query: paging })
      const checked = await Promise.all(response.data.items.map(async event => {
        if (realTopicPreview()) return { valid: false, title: null }
        try {
          const detail = await call('/api/v1/events/{event_id}', { eventId: event.event_id, signal })
          const valid = detail.dataset === response.dataset && matchesLinkedEvent(event.event_id, event.event_generation, detail)
          return { valid, title: valid ? detail.data.title ?? null : null }
        } catch (error) {
          if (signal.aborted) throw error
          return { valid: false, title: null }
        }
      }))
      return { kind: 'events', ...response, checked }
    }
  }
}

function select(value: Tab) {
  if (selected.value === value) return
  selected.value = value
  if (value === 'industries') hops.value = 1
  offset.value = 0
  void run(loadPart)
}

function changeHops(value: 1 | 2) {
  if (hops.value === value) return
  hops.value = value
  void run(loadPart)
}

function apply() {
  offset.value = 0
  filters.value = { source: source.value.trim(), start: start.value, end: end.value }
  void run(loadPart)
}

function move(value: number) {
  offset.value = value
  void run(loadPart)
}
</script>

<template>
  <div data-testid="topic-detail">
    <nav class="breadcrumb" aria-label="현재 경로"><RouterLink to="/topics">Topic 대시보드</RouterLink><Icon name="chevron" :size="12" /><span>Topic 상세</span></nav>
    <div class="page-heading">
      <div><h1 class="wrap">{{ core?.data.topic_id ?? 'Topic 상세' }}</h1><p v-if="core">Topic 개요와 게시된 분석 근거</p></div>
      <Badge v-if="core" :value="core.data.status" dots />
    </div>
    <TopicMetadata :core="metadata" :error="error" :loading="loading" :changed="changed" @refresh="refresh()" />
    <template v-if="core">
      <div class="observations">
        <div><span>소속 문서</span><strong>{{ number(core.data.catalog_document_count) }}건</strong></div>
        <div><span>분석 시각 미확인 문서</span><strong>{{ number(core.data.undated_eligible_document_count) }}건</strong></div>
        <div><span>최초 분석 창 · UTC</span><strong>{{ time(core.data.first_dated_window) }}</strong></div>
        <div><span>산업 매핑</span><strong>{{ core.data.industry ? label(core.data.industry.mapping_status) : '미확인' }}</strong></div>
      </div>
      <nav class="topic-tabs segmented" aria-label="Topic 상세 보기">
        <button v-for="(caption, key) in tabs" :key="key" type="button" :aria-pressed="selected === key" @click="select(key)">{{ caption }}</button>
      </nav>
      <Panel :title="tabs[selected]" :data-testid="`topic-${selected}`">
        <template v-if="selected === 'documents' && searchEnabled" #action>
          <RouterLink class="panel-link" :to="{ name: 'topic-search', query: { topic: id }, state: topicNavigation(part ?? core) }">이 Topic 내 문서 검색</RouterLink>
        </template>
        <form v-if="selected === 'timeline' || selected === 'documents'" class="topic-filters" @submit.prevent="apply">
          <label>출처<input v-model="source" maxlength="128" aria-label="출처" placeholder="정확한 출처 코드" /></label>
          <label v-if="selected === 'timeline'">시작일 · UTC<input v-model="start" type="date" /></label>
          <label v-if="selected === 'timeline'">종료일 · UTC (미포함)<input v-model="end" type="date" /></label>
          <button class="button" type="submit">적용</button>
        </form>
        <DataState v-if="selected === 'industries' && !industryEnabled"
                   :empty="industryFeature?.state === 'healthy' ? '현재 Topic의 산업 분석을 검증하지 못했습니다.' : operationsFeatureMessage(industryFeature)" />
        <TopicIndustryGraph v-else-if="selected === 'industries'" :graph="part?.kind === 'industries' ? part : undefined"
                            :hops="hops" :loading="partLoading" :error="partError" :stale="metadata?.stale"
                            @change-hops="changeHops" @retry="run(loadPart)" />
        <DataState v-else-if="partLoading || partError || !part" :loading="partLoading" :error="partError" @retry="run(loadPart)" />
        <template v-else-if="part.kind === 'timeline'">
          <template v-if="rows.length">
            <TrendChart :rows="plotted" basis="분석 창" observed />
            <details class="topic-timeline-table"><summary>시간창 수치와 출처·발행기관</summary>
              <div class="table-scroll"><table class="data-table">
                <thead><tr><th scope="col">분석 창 · UTC</th><th scope="col">관측 문서</th><th scope="col">분석 문서</th><th scope="col">기준선</th><th scope="col">트렌드</th><th scope="col">출처·발행기관</th></tr></thead>
                <tbody><tr v-for="row in rows" :key="row.topic_window_id">
                  <th scope="row">{{ time(row.window_start) }} – {{ time(row.window_end) }}</th>
                  <td>{{ number(row.observed_document_count) }}</td><td>{{ row.document_count == null ? '미확인' : number(row.document_count) }}</td>
                  <td>{{ row.baseline_mean == null ? '미확인' : number(row.baseline_mean) }}</td><td>{{ row.trend_score == null ? label(row.analysis_status) : number(row.trend_score) }}</td>
                  <td>
                    <div v-for="entry in row.sources" :key="entry.source">{{ topicSourceLabel(entry.source) }} · 관측 {{ number(entry.source_observed_mentions) }}건</div>
                    <div v-for="publisher in row.publishers" :key="publisher.publisher_id ?? ''">{{ publisher.publisher_id ?? '미확인 발행기관' }} · 관측 {{ number(publisher.publisher_observed_mentions) }}건</div>
                  </td>
                </tr></tbody>
              </table></div>
            </details>
          </template>
          <DataState v-else empty="조건에 맞는 분석 창이 없습니다." />
        </template>
        <template v-else-if="part.kind === 'documents'">
          <TopicDocuments v-if="part.data.items.length" :items="part.data.items.map(document => ({ document }))" />
          <DataState v-else empty="조건에 맞는 소속 문서가 없습니다." />
        </template>
        <template v-else-if="part.kind === 'events'">
          <ul v-if="part.data.items.length" class="topic-records">
            <li v-for="(connection, index) in part.data.items" :key="JSON.stringify([connection.event_generation, connection.event_id])">
              <template v-if="part.checked[index]?.valid">
                <RouterLink class="panel-link" :to="{ name:'event', params:{eventId:connection.event_id}, query:{catalog:connection.event_generation} }">{{ part.checked[index].title ?? connection.event_id }}</RouterLink>
                <p class="muted mono wrap">Catalog {{ generation(connection.event_generation) }} · {{ connection.event_id }}</p>
                <p v-for="proof in connection.evidence" :key="JSON.stringify([proof.source, proof.doc_id, proof.revision_id])" class="mono wrap">{{ topicSourceLabel(proof.source) }} · {{ proof.doc_id }} · {{ proof.revision_id }}</p>
                <p v-if="!connection.evidence.length" class="muted">표시할 수 있는 근거가 없습니다.</p>
              </template>
              <p v-else data-testid="topic-event-mismatch" role="status">정확한 사건 세대를 확인할 수 없습니다.</p>
            </li>
          </ul>
          <DataState v-else empty="게시된 사건 연결이 없습니다." />
        </template>
        <Pagination v-if="page" :offset="page.offset" :limit="page.limit" :total="page.total" @move="move" />
      </Panel>
    </template>
  </div>
</template>
