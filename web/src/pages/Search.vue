<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { call } from '../api.ts'
import { optional, session, useSnapshot } from '../data.ts'
import { externalLink, label, ratio, time } from '../format.ts'
import type { SearchRequest } from '../generated/api.ts'
import Panel from '../components/Panel.vue'
import DataState from '../components/DataState.vue'
import Icon from '../components/Icon.vue'

const route = useRoute()
const text = ref('')
const target = ref<'documents' | 'events'>('documents')
const topK = ref(10)
const source = ref('')
const industry = ref('')
const eventId = ref('')
const submission = shallowRef<SearchRequest | null>(null)
const notice = ref(false)
const { value: filters } = useSnapshot(async (expected, signal) => {
  const options = { expected, signal }
  const [sources, products] = await Promise.all([call('/api/v1/sources', options), expected.industry_generation
    ? optional(call('/api/v1/industries', { ...options, query: { limit: 100 } }), ['industry_not_ready']) : null])
  return { sources: sources.data.filter(item => item.dataset === expected.dataset), products: products?.data.items ?? [] }
})
const { value, error, loading, retry } = useSnapshot(async (expected, signal) => {
  if (!submission.value) throw new Error('Missing query')
  return (await call('/api/v1/search', { expected, signal, body: submission.value })).data
}, [submission], () => submission.value !== null)
watch(() => session.active.value?.serving_generation, (next, earlier) => {
  if (earlier && next !== earlier && submission.value) { submission.value = null; notice.value = true }
}, { flush: 'sync' })
const unavailable = computed(() => !session.active.value ? session.blockedReason.value : session.status.value?.search_state === 'ai_unconfigured'
  ? 'embedding_unavailable' : !session.active.value.search_generation ? 'search_index_not_ready' : null)
function submit() {
  const query = text.value.trim()
  if (!query || query.length > 2000 || !Number.isInteger(topK.value) || topK.value < 1 || topK.value > 50 || unavailable.value) return
  notice.value = false
  submission.value = { query, target: target.value, top_k: topK.value, sources: source.value ? [source.value] : [],
    industry_code: industry.value || null, event_id: eventId.value.trim() || null }
}
watch(() => route.query.q, q => {
  if (typeof q !== 'string') return
  text.value = q.slice(0, 2000)
  submit()
}, { immediate: true })
function refresh() { void session.refresh(); if (submission.value) retry() }
</script>

<template>
  <div class="page-heading"><div><h1>의미 검색</h1><p>사건 또는 문서를 벡터 유사도로 조회하고 출처 근거를 확인합니다.</p></div></div>
  <Panel title="검색 조건">
    <form class="search-form" @submit.prevent="submit">
      <label class="search-input"><span>검색 문장</span><input v-model="text" maxlength="2000" required placeholder="검색할 사건이나 정책을 문장으로 입력" /></label>
      <div class="filter-bar">
        <label>대상<select v-model="target"><option value="documents">문서</option><option value="events">사건</option></select></label>
        <label>결과 개수 (Top-K)<input v-model.number="topK" type="number" min="1" max="50" required /></label>
        <label>출처<select v-model="source"><option value="">전체 출처</option><option v-for="item in filters?.sources ?? []" :key="item.source" :value="item.source">{{ item.name }}</option></select></label>
        <label>산업<select v-model="industry" :disabled="!session.active.value?.industry_generation"><option value="">전체 산업</option><option v-for="item in filters?.products ?? []" :key="item.industry_code" :value="item.industry_code">{{ item.industry_name }}</option></select></label>
        <label>사건 ID<input v-model="eventId" maxlength="128" placeholder="선택 필터" /></label>
        <button class="button primary" type="submit" :disabled="Boolean(unavailable)"><Icon name="search" :size="16" /> 검색</button>
      </div>
    </form>
  </Panel>
  <Panel title="검색 결과" :subtitle="value ? `${value.matches.length}건 · ${value.target === 'events' ? '사건' : '문서'}` : undefined" class="spaced-panel">
    <DataState v-if="unavailable || error || loading || !value?.matches.length" :error="unavailable ?? error" :loading="loading && Boolean(submission)"
               :empty="notice ? '새 세대가 적용되었습니다. 검색을 다시 실행해 주세요.' : submission ? '조건에 맞는 검색 결과가 없습니다.' : '검색 문장을 입력해 검색을 실행하세요.'" @retry="refresh" />
    <template v-else>
      <p class="panel-note search-note">코사인 유사도는 입력 문장과 결과의 벡터 유사성입니다.</p>
      <ol class="search-results">
        <li v-for="hit in value.matches" :key="hit.key">
          <div><h3>{{ (value.target === 'events' ? hit.event_title : hit.document.title) ?? hit.document.source_record_id }}</h3>
            <p>{{ hit.document.source }} · 원천 ID {{ hit.document.source_record_id }} · 리비전 {{ hit.document.revision_id }} · {{ label(hit.document.embedding_rights) }}</p>
            <p>수집 관측 {{ time(hit.document.collected_at) }} UTC</p>
            <div class="evidence-actions">
              <RouterLink v-if="hit.event_id" class="panel-link" :to="{ name:'event', params:{eventId:hit.event_id} }">관련 사건 <Icon name="arrow" :size="14" /></RouterLink>
              <a v-if="externalLink(hit.document.canonical_url)" class="panel-link" :href="externalLink(hit.document.canonical_url)" target="_blank" rel="noopener noreferrer">원천 링크 <Icon name="link" :size="14" /></a>
              <details><summary>원천 근거</summary><dl class="definition-grid"><div><dt>문서 ID</dt><dd class="mono wrap">{{ hit.document.doc_id }}</dd></div><div><dt>수집 세트</dt><dd>{{ hit.document.collection_id }}</dd></div><div><dt>Bronze SHA-256</dt><dd class="mono wrap">{{ hit.document.bronze_sha256 }}</dd></div></dl></details>
            </div>
          </div>
          <div class="similarity"><strong>{{ ratio(hit.cosine_similarity) }}</strong><small>코사인 유사도</small></div>
        </li>
      </ol>
    </template>
  </Panel>
</template>
