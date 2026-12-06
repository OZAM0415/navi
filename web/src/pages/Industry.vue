<script setup lang="ts">
import { computed } from 'vue'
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
const { value, error, loading, retry } = useSnapshot(async (expected, signal) => {
  const options = { expected, signal }
  const events = (await call('/api/v1/events', { ...options, query: { limit: 100, sort: 'trend' } })).data
  const focus = (selected.value ? events.items.find(event => event.event_id === selected.value) : events.items[0])
    ?? (selected.value ? (await call('/api/v1/events/{event_id}', { ...options, eventId: selected.value })).data : undefined)
  const [direct, extended] = focus && expected.industry_generation ? await Promise.all([1, 2].map(max_hops =>
    optional(call('/api/v1/events/{event_id}/industries', {
      ...options, eventId: focus.event_id, query: { max_hops, node_limit: 33, edge_limit: max_hops === 1 ? 132 : 150, path_limit: 132 },
    }), ['industry_not_ready']))) : [null, null]
  return { focus, graph: direct?.data ?? null, extended: extended?.data ?? null, events: focus && !events.items.some(event => event.event_id === focus.event_id)
    ? [focus, ...events.items] : events.items, total: events.total }
}, [selected])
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
      <RouterLink v-if="value && value.total > value.events.length" class="panel-link" to="/events">나머지 사건 탐색 <Icon name="arrow" :size="15" /></RouterLink>
    </div>
    <DataState v-if="failure || loading || !value?.graph" :error="failure" :loading="loading" empty="게시된 산업 분석이 없습니다." @retry="refresh" />
    <IndustryGraph v-else :graph="value.graph" :extended-graph="value.extended" expanded />
  </Panel>
</template>
