<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { topicCall } from '../topic-api.ts'
import { requireTopicAccess, topicMetadata } from '../topic-display.ts'
import { realTopicOperations, realTopicPreview, topicQueryEnabled, topicRuntimeDataset } from '../topic-mode.ts'
import { operationFeature } from '../operations-state.ts'
import { operationsFeatureMessage } from '../operations-display.ts'
import { linkedTopicReference, topicNavigation, useTopicView } from '../topic-view.ts'
import type { TopicResponses, TopicSearchRequest } from '../generated/topic-api.ts'
import DataState from '../components/DataState.vue'
import Panel from '../components/Panel.vue'
import TopicDocuments from '../components/TopicDocuments.vue'
import TopicMetadata from '../components/TopicMetadata.vue'

const props = defineProps<{ initialTopic: string }>()
const queryEnabled = topicQueryEnabled()
const operational = realTopicOperations()
const preview = realTopicPreview()
const real = topicRuntimeDataset() === 'real'
const query = ref('')
const target = ref<'documents' | 'topics'>('documents')
const sources = ref('')
const topicId = ref(props.initialTopic)
const topK = ref(10)
const localError = ref(false)
const submitted = ref(false)
const { core, part, error, partError, loading, partLoading, changed, refresh, run } =
  useTopicView<TopicResponses['/api/v1/topics'], TopicResponses['/api/v1/topics/search']>(
    (expected, signal) => {
      requireTopicAccess()
      return topicCall('/api/v1/topics', { expected, signal, query: { limit: 1, sort: 'trend' } })
    },
    () => {},
    undefined,
    linkedTopicReference(),
  )

const metadata = computed(() => topicMetadata(core.value, part.value))
const results = computed(() => part.value?.data)
const searchFeature = computed(() => operationFeature('topic_search', core.value))
const searchEnabled = computed(() => queryEnabled && (!operational || searchFeature.value?.state === 'healthy'))
watch([query, target, sources, topicId, topK], () => {
  localError.value = false
  submitted.value = false
  void run()
}, { flush: 'sync' })

function search() {
  if (!searchEnabled.value || !core.value) return
  const term = query.value.trim()
  const documentSources = sources.value.split(',').map(source => source.trim()).filter(Boolean)
  if (!term || [...term].length > 2000 || !Number.isInteger(topK.value) || topK.value < 1 || topK.value > 50
      || target.value === 'documents' && (documentSources.length > 10
        || documentSources.some(source => [...source].length > 128) || [...topicId.value.trim()].length > 128)) {
    localError.value = true
    void run()
    return
  }
  localError.value = false
  submitted.value = true
  const body: TopicSearchRequest = { query: term, top_k: topK.value, target: target.value }
  if (target.value === 'documents') {
    if (documentSources.length) body.sources = documentSources
    if (topicId.value.trim()) body.topic_id = topicId.value.trim()
  }
  void run((expected, signal) => topicCall('/api/v1/topics/search', { expected, signal, body }))
}
</script>

<template>
  <div data-testid="topic-search">
    <div class="page-heading">
      <div><h1>Topic 의미 검색</h1><p v-if="searchEnabled">문장을 입력해 의미가 가까운 Topic 또는 문서를 찾습니다.</p></div>
      <RouterLink class="button" to="/topics">Topic 목록</RouterLink>
    </div>
    <TopicMetadata :core="metadata" :error="error" :loading="loading" :changed="changed" @refresh="refresh()" />
    <Panel v-if="!searchEnabled" title="검색 상태">
      <DataState :empty="preview ? '실제 데이터 미리보기의 질의 임베딩은 비활성 상태입니다.'
        : !queryEnabled ? '웹의 실제 질의가 비활성화되어 있습니다.' : operationsFeatureMessage(searchFeature)" />
    </Panel>
    <Panel v-else-if="error !== 'demo_disabled'" title="검색 조건">
      <form data-testid="topic-search-form" class="topic-search-form" role="search" aria-label="Topic 의미 검색" @submit.prevent="search">
        <label class="topic-search-field"><span>검색 문장</span><input v-model="query" required maxlength="2000" aria-label="검색 문장" placeholder="검색할 주제나 문장" /></label>
        <p v-if="real" class="muted">검색 문장은 승인된 내부 CUDA 추론 API에서 처리됩니다.</p>
        <div class="topic-filters">
          <label>검색 대상<select v-model="target" aria-label="검색 대상"><option value="documents">문서</option><option value="topics">Topic</option></select></label>
          <label>결과 수<input v-model.number="topK" type="number" min="1" max="50" step="1" required aria-label="결과 수" /></label>
          <template v-if="target === 'documents'">
            <label>출처<input v-model="sources" aria-label="출처" placeholder="코드를 쉼표로 구분" maxlength="1290" /></label>
            <label>Topic ID<input v-model="topicId" maxlength="128" aria-label="Topic ID" placeholder="선택 사항" /></label>
          </template>
          <button type="submit" class="button primary" :disabled="!core">검색 실행</button>
        </div>
        <p v-if="localError" role="alert">검색 문장, 결과 수 및 출처·Topic ID의 입력 범위를 확인해 주세요.</p>
      </form>
    </Panel>
    <Panel v-if="core && submitted" title="검색 결과" class="topic-search-output" data-testid="topic-search-results">
      <DataState v-if="partLoading || partError" :loading="partLoading" :error="partError" @retry="search" />
      <template v-else-if="results?.matches.length">
        <template v-if="results.target === 'documents'">
          <p v-if="topicId.trim()" class="panel-note">
            <RouterLink class="panel-link" :to="{ name: 'topic-detail', params: { topicId: topicId.trim() }, state: topicNavigation(part) }">검색 범위의 Topic 상세</RouterLink>
          </p>
          <TopicDocuments :items="results.matches" />
        </template>
        <ol v-else class="topic-records">
          <li v-for="hit in results.matches" :key="hit.topic_id">
            <div class="topic-record-title"><span class="topic-rank" :aria-label="`순위 ${hit.rank}`">{{ hit.rank }}</span>
              <RouterLink class="panel-link mono wrap" :to="{ name: 'topic-detail', params: { topicId: hit.topic_id }, state: topicNavigation(part) }">{{ hit.topic_id }}</RouterLink>
              <span class="topic-match">코사인 유사도 <strong>{{ hit.cosine_similarity }}</strong></span>
            </div>
          </li>
        </ol>
      </template>
      <DataState v-else :empty="results ? '조건에 맞는 검색 결과가 없습니다.' : '검색 결과의 표시 범위가 만료되었습니다. 검색을 다시 실행해 주세요.'" />
    </Panel>
  </div>
</template>
