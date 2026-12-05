<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { call } from '../api.ts'
import { optional, session, useSnapshot } from '../data.ts'
import { label } from '../format.ts'
import Panel from '../components/Panel.vue'
import EventTable from '../components/EventTable.vue'
import Pagination from '../components/Pagination.vue'
import DataState from '../components/DataState.vue'

const route = useRoute()
const sort = ref(typeof route.query.sort === 'string' && ['trend', 'documents'].includes(route.query.sort) ? route.query.sort : 'recent')
const status = ref('')
const source = ref('')
const industry = ref('')
const offset = ref(0)
const limit = 12
watch([sort, status, source, industry, () => session.active.value?.serving_generation], () => { offset.value = 0 }, { flush: 'sync' })

const { value, loading, error, retry } = useSnapshot(async (expected, signal) => {
  const options = { expected, signal }
  const [events, sources, products] = await Promise.all([
    call('/api/v1/events', { ...options, query: { limit, offset: offset.value, status: status.value, source: source.value, industry_code: industry.value, sort: sort.value } }),
    call('/api/v1/sources', options),
    expected.industry_generation ? optional(call('/api/v1/industries', { ...options, query: { limit: 100 } }), ['industry_not_ready']) : null,
  ])
  const mappings = expected.industry_generation ? await Promise.all(events.data.items.map(async event => {
    const graph = await optional(call('/api/v1/events/{event_id}/industries', { ...options, eventId: event.event_id,
      query: { max_hops: 1, node_limit: 1, edge_limit: 1, path_limit: 1 } }), ['industry_not_ready'])
    return [event.event_id, graph?.data.mappings ?? []] as const
  })) : []
  return { page: events.data, sources: sources.data.filter(item => item.dataset === expected.dataset),
    products: products?.data.items ?? [], mappings: Object.fromEntries(mappings) }
}, [sort, status, source, industry, offset])

// Retain only lookup labels while loading another page, and clear them at a generation change.
const filters = ref<{ sources: NonNullable<typeof value.value>['sources']; products: NonNullable<typeof value.value>['products'] }>({ sources: [], products: [] })
watch(value, next => { if (next) filters.value = { sources: next.sources, products: next.products } })
watch(() => session.active.value?.serving_generation, () => { filters.value = { sources: [], products: [] } })
const failure = computed(() => error.value ?? (!session.active.value ? session.blockedReason.value : null))
function refresh() { void session.refresh(); retry() }
function reset() { status.value = source.value = industry.value = ''; sort.value = 'recent'; offset.value = 0 }
</script>

<template>
  <div class="page-heading"><div><h1>사건 탐색</h1><p>관측 사건을 상태, 출처 및 산업 분류로 조회합니다.</p></div></div>
  <Panel title="관측 사건" :subtitle="value ? `총 ${value.page.total}건` : undefined">
    <div class="filter-bar" aria-label="사건 필터">
      <label>상태<select v-model="status"><option value="">전체 상태</option><option v-for="state in ['emerging','rising','active','declining','dormant','reactivated']" :key="state" :value="state">{{ label(state) }}</option></select></label>
      <label>출처<select v-model="source"><option value="">전체 출처</option><option v-for="item in filters.sources" :value="item.source" :key="item.source">{{ item.name }}</option></select></label>
      <label>산업 분류<select v-model="industry" :disabled="!session.active.value?.industry_generation"><option value="">전체 산업</option><option v-for="item in filters.products" :value="item.industry_code" :key="item.industry_code">{{ item.industry_name }}</option></select></label>
      <label>정렬<select v-model="sort"><option value="recent">최근 관측순</option><option value="trend">트렌드 점수순</option><option value="documents">고유 문서순</option></select></label>
      <button type="button" class="button quiet" @click="reset">초기화</button>
    </div>
    <DataState v-if="failure || loading || !value || !value.page.items.length" :error="failure" :loading="loading" empty="조건에 맞는 사건이 없습니다." @retry="refresh" />
    <template v-else><EventTable :events="value.page.items" :mappings="value.mappings" /><Pagination :total="value.page.total" :offset="value.page.offset" :limit="value.page.limit" @move="offset = $event" /></template>
  </Panel>
</template>
