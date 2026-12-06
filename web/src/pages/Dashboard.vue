<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { call } from '../api.ts'
import { optional, session, useSnapshot } from '../data.ts'
import { number, ratio, score, time } from '../format.ts'
import Panel from '../components/Panel.vue'
import Icon from '../components/Icon.vue'
import Badge from '../components/Badge.vue'
import DataState from '../components/DataState.vue'
import EventTable from '../components/EventTable.vue'
import TrendChart from '../components/TrendChart.vue'
import IndustryGraph from '../components/IndustryGraph.vue'

const active = session.active
const period = ref(30)
const selected = ref<string | null>(null)
const { value, error, loading, retry } = useSnapshot(async (expected, signal) => {
  const options = { expected, signal }
  const [trends, recent, rising, industries] = await Promise.all([
    call('/api/v1/trends', { ...options, query: { limit: 5 } }),
    call('/api/v1/events', { ...options, query: { limit: 5, sort: 'recent' } }),
    call('/api/v1/events', { ...options, query: { limit: 1, status: 'rising' } }),
    expected.industry_generation ? optional(call('/api/v1/industries', { ...options, query: { limit: 1 } }), ['industry_not_ready']) : null,
  ])
  const focus = trends.data.items.find(item => item.event_id === selected.value) ?? trends.data.items[0]
  const range = { start: new Date(Date.parse(expected.analysis_as_of) - period.value * 86_400_000).toISOString(),
    end: expected.analysis_as_of, limit: 100 }
  const [timeline, graph] = focus ? await Promise.all([
    call('/api/v1/events/{event_id}/timeline', { ...options, eventId: focus.event_id, query: range }),
    expected.industry_generation ? optional(call('/api/v1/events/{event_id}/industries', {
      ...options, eventId: focus.event_id, query: { max_hops: 1, node_limit: 33, edge_limit: 70, path_limit: 70 },
    }), ['industry_not_ready']) : null,
  ]) : [null, null]
  return { trends: trends.data, recent: recent.data, rising: rising.data.total, industries: industries?.data.total ?? null,
    focus, timeline: timeline?.data.items ?? [], graph: graph?.data ?? null }
}, [period, selected])

const mappings = computed(() => (value.value?.graph?.mappings ?? []).filter(item => item.relevance_score != null)
  .sort((a, b) => (a.rank ?? Infinity) - (b.rank ?? Infinity)).slice(0, 5))
const failure = computed(() => error.value ?? (!active.value ? session.blockedReason.value : null))
const periods = [{ days: 7, label: '1주' }, { days: 30, label: '1개월' }, { days: 90, label: '3개월' }, { days: 180, label: '6개월' }, { days: 365, label: '1년' }]
const metrics = computed(() => [
  { title: '관측 사건 수', icon: 'events', value: value.value?.recent.total, unit: '건', note: '게시 세대 전체', css: 'orange' },
  { title: '급상승 사건 수', icon: 'trend', value: value.value?.rising, unit: '건', note: '사건 상태 기준', css: 'green' },
  { title: '고유 수집 문서 수', icon: 'document', value: null, unit: '', note: '전체 집계 미제공', css: 'sky' },
  { title: '연결 산업 수', icon: 'industry', value: value.value?.industries, unit: '개', note: '산업 Gold 상품분류', css: 'purple' },
])
function refresh() { void session.refresh(); retry() }
</script>

<template>
  <div class="page-heading">
    <div><h1>산업 이슈 대시보드</h1><p>분석 기준 {{ time(active?.analysis_as_of) }} <span class="mono">UTC</span></p></div>
    <div class="heading-actions"><span class="small-label">시계열 기간</span><div class="segmented" aria-label="시계열 기간">
      <button v-for="item in periods" :key="item.days" type="button" :aria-pressed="period === item.days" @click="period = item.days">{{ item.label }}</button>
    </div></div>
  </div>
  <div class="kpi-grid" aria-label="주요 분석 지표">
    <article v-for="metric in metrics" :key="metric.title" class="metric-card">
      <div :class="['metric-icon', metric.css]"><Icon :name="metric.icon" :size="21" /></div>
      <div><h2>{{ metric.title }}</h2><strong>{{ number(metric.value) }}<small v-if="metric.value != null"> {{ metric.unit }}</small></strong><p>{{ metric.note }}</p></div>
    </article>
  </div>
  <DataState v-if="failure || loading || !value" :error="failure" :loading="loading" @retry="refresh" />
  <template v-else>
    <div class="analysis-grid">
      <Panel title="주요 사건 트렌드" :subtitle="value.focus?.title ?? '선택 사건의 시계열'" class="span-8">
        <TrendChart v-if="value.timeline.length" :rows="value.timeline" :basis="active?.time_basis ?? ''" />
        <DataState v-else empty="선택한 기간에 게시된 시계열이 없습니다." />
      </Panel>
      <Panel title="주요 트렌드 순위" subtitle="종합 점수 · 100점 만점" class="span-4 ranking-panel">
        <ol v-if="value.trends.items.length" class="rank-list">
          <li v-for="(item, index) in value.trends.items" :key="item.event_id">
            <button type="button" :aria-pressed="value.focus?.event_id === item.event_id" @click="selected = item.event_id">
              <span class="rank-index">{{ String(index+1).padStart(2, '0') }}</span>
              <span class="rank-title"><strong>{{ item.title ?? '제목 미제공' }}</strong><small><Badge :value="item.analysis_status" /></small></span>
              <strong class="score">{{ score(item.latest_window?.trend_score) }}</strong><Icon name="chevron" :size="14" />
            </button>
          </li>
        </ol>
        <DataState v-else empty="순위를 표시할 사건이 없습니다." compact />
        <RouterLink class="panel-link" to="/events?sort=trend">전체 사건 <Icon name="arrow" :size="15" /></RouterLink>
      </Panel>
      <Panel title="산업 연관 네트워크" subtitle="선택 사건의 공식 중간거래 관계" class="span-8">
        <template #action><RouterLink v-if="value.focus" class="panel-link" :to="{ name: 'industry', query: { event: value.focus.event_id } }">그래프 상세 <Icon name="arrow" :size="15" /></RouterLink></template>
        <IndustryGraph v-if="value.graph" :graph="value.graph" compact />
        <DataState v-else empty="현재 선택한 사건에 게시된 산업 네트워크가 없습니다." />
      </Panel>
      <Panel title="선택 사건 · 관련 산업" subtitle="의미 매핑 관련성" class="span-4">
        <div v-if="value.focus" class="selected-event">
          <RouterLink :to="{ name:'event', params:{eventId:value.focus.event_id} }">{{ value.focus.title ?? '제목 미제공' }}</RouterLink>
          <Badge :value="value.focus.status" />
        </div>
        <ol v-if="mappings.length" class="mapping-bars">
          <li v-for="item in mappings" :key="item.industry_code ?? ''"><div><span>{{ item.industry_name }} <small>{{ item.industry_code }}</small></span><strong>{{ ratio(item.relevance_score) }}</strong></div>
            <span class="meter"><i :style="{ width: `${100 * Math.max(0, Math.min(1, item.relevance_score ?? 0))}%` }" /></span></li>
        </ol>
        <DataState v-else empty="현재 게시된 산업 매핑 근거가 없습니다." compact />
      </Panel>
      <Panel title="최근 주요 사건" class="span-12">
        <template #action><RouterLink to="/events" class="panel-link">사건 탐색 <Icon name="arrow" :size="15" /></RouterLink></template>
        <EventTable v-if="value.recent.items.length" :events="value.recent.items" compact :mappings="value.focus ? { [value.focus.event_id]: mappings } : {}" />
        <DataState v-else empty="관측된 사건이 없습니다." compact />
      </Panel>
    </div>
  </template>
</template>
