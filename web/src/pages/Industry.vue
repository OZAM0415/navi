<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { call } from '../api.ts'
import { optional, session, useSnapshot } from '../data.ts'
import IndustryGraph from '../components/IndustryGraph.vue'
import Panel from '../components/Panel.vue'
import DataState from '../components/DataState.vue'
import Icon from '../components/Icon.vue'

const route = useRoute()
const router = useRouter()
const selected = computed(() => typeof route.query.event === 'string' ? route.query.event : '')
const hops = ref(2)
const { value, error, loading, retry } = useSnapshot(async (expected, signal) => {
  const options = { expected, signal }
  const events = (await call('/api/v1/events', { ...options, query: { limit: 100, sort: 'trend' } })).data
  const focus = (selected.value ? events.items.find(event => event.event_id === selected.value) : events.items[0])
    ?? (selected.value ? (await call('/api/v1/events/{event_id}', { ...options, eventId: selected.value })).data : undefined)
  const graph = focus && expected.industry_generation ? await optional(call('/api/v1/events/{event_id}/industries', {
    ...options, eventId: focus.event_id, query: { max_hops: hops.value, node_limit: 12, edge_limit: 24, path_limit: 24 },
  }), ['industry_not_ready']) : null
  return { focus, graph: graph?.data ?? null, events: focus && !events.items.some(event => event.event_id === focus.event_id)
    ? [focus, ...events.items] : events.items, total: events.total }
}, [selected, hops])
const failure = computed(() => error.value ?? (!session.active.value ? session.blockedReason.value : null))
function refresh() { void session.refresh(); retry() }
function select(event: Event) { void router.replace({ name: 'industry', query: { event: (event.target as HTMLSelectElement).value } }) }
</script>

<template>
  <div class="page-heading"><div><h1>산업 관계 분석</h1><p>사건별 산업 관련성과 공식 공급·사용 거래를 확인합니다.</p></div></div>
  <Panel title="산업 연결 네트워크" :subtitle="value?.focus?.title ?? undefined">
    <template #action><RouterLink v-if="value?.focus" class="panel-link" :to="{ name: 'event', params: { eventId: value.focus.event_id } }">사건 상세 <Icon name="arrow" :size="15" /></RouterLink></template>
    <div class="filter-bar graph-filters">
      <label>사건<select :value="value?.focus?.event_id" :disabled="!value?.events.length" @change="select"><option v-if="!value?.events.length" value="">사건을 선택하세요</option><option v-for="event in value?.events" :key="event.event_id" :value="event.event_id">{{ event.title ?? event.event_id }}</option></select></label>
      <label>연결 범위<select v-model.number="hops"><option :value="1">직접 연결 · 1홉</option><option :value="2">직접 및 간접 · 최대 2홉</option></select></label>
      <RouterLink v-if="value && value.total > value.events.length" class="panel-link" to="/events">나머지 사건 탐색 <Icon name="arrow" :size="15" /></RouterLink>
    </div>
    <DataState v-if="failure || loading || !value?.graph" :error="failure" :loading="loading" empty="게시된 산업 분석이 없습니다." @retry="refresh" />
    <IndustryGraph v-else :graph="value.graph" />
  </Panel>
</template>
