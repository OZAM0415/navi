<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import type { TopicResponses } from '../generated/topic-api.ts'
import { ApiError } from '../api.ts'
import { topicCall } from '../topic-api.ts'
import { topicNavigation, useTopicView, type TopicReference } from '../topic-view.ts'
import { requireTopicAccess, topicMetadata } from '../topic-display.ts'
import { matchesOperationsPublication, operationFeature, operations } from '../operations-state.ts'
import { operationsFeatureMessage } from '../operations-display.ts'
import { realTopicOperations, topicQueryEnabled } from '../topic-mode.ts'
import { number, time } from '../format.ts'
import Panel from '../components/Panel.vue'
import TopicMetadata from '../components/TopicMetadata.vue'
import TopicCandidateOverview from '../components/TopicCandidateOverview.vue'
import Badge from '../components/Badge.vue'
import DataState from '../components/DataState.vue'
import Pagination from '../components/Pagination.vue'

const limit = 20
const operational = realTopicOperations()
const queryEnabled = topicQueryEnabled()
const offset = ref(0)
const sort = ref('trend')
const source = ref('')
const industry = ref('')
const applied = ref({ sort: 'trend', source: '', industry_code: '' })
const { core, part, error, partError, loading, partLoading, changed, refresh, run } = useTopicView<TopicResponses['/api/v1/topics']>(
  (expected, signal) => {
    requireTopicAccess()
    return topicCall('/api/v1/topics', { expected, signal, query: { limit, sort: applied.value.sort } })
  },
  () => { offset.value = 0 },
  (expected, signal, refreshed) => {
    if (offset.value === 0 && !applied.value.source && !applied.value.industry_code && refreshed) {
      return Promise.resolve(refreshed)
    }
    return filteredPage(expected, signal, offset.value)
  },
)
const page = computed(() => part.value?.data)
const metadata = computed(() => topicMetadata(core.value, part.value))
const industryFeature = computed(() => operationFeature('industry_gold', core.value))
const searchFeature = computed(() => operationFeature('topic_search', core.value))
const industryEnabled = computed(() => !operational || industryFeature.value?.state === 'healthy')
const searchEnabled = computed(() => !operational || queryEnabled && searchFeature.value?.state === 'healthy')
const publication = computed(() => operations.result.value?.components.find(row => row.name === 'topic_serving'))
const servingPending = computed(() => operational && error.value === 'topic_serving_not_ready' && publication.value?.state === 'pending')
const documentCount = computed(() => matchesOperationsPublication(operations.result.value, core.value)
  ? publication.value?.counts?.documents : undefined)
const empty = computed(() => {
  if (!operational || page.value?.total !== 0 || applied.value.source || applied.value.industry_code) {
    return '조건에 맞는 Topic이 없습니다.'
  }
  return documentCount.value === 0 ? '현재 게시물의 분석 대상 문서가 없습니다.'
    : '이 게시물의 확정 Topic은 0개입니다.'
})

function filteredPage(expected: TopicReference, signal: AbortSignal, nextOffset: number) {
  if (operational && applied.value.industry_code && operationFeature('industry_gold', expected)?.state !== 'healthy') {
    throw new ApiError('industry_not_ready')
  }
  return topicCall('/api/v1/topics', { expected, signal, query: { limit, offset: nextOffset, ...applied.value } })
}

function apply() {
  offset.value = 0
  applied.value = { sort: sort.value, source: source.value.trim(), industry_code: industryEnabled.value ? industry.value.trim() : '' }
  void refresh()
}

function move(value: number) {
  offset.value = value
  void run((expected, signal) => filteredPage(expected, signal, value))
}
</script>

<template>
  <div data-testid="topic-list">
    <div class="page-heading">
      <div><h1>Topic 대시보드</h1><p>{{ operational ? '확정 Topic과 유사 문서의 탐색 후보를 살펴봅니다.' : '관심이 변하는 Topic을 찾고 소속 문서와 산업 관계를 살펴봅니다.' }}</p></div>
      <RouterLink v-if="searchEnabled" class="button" :to="{ name: 'topic-search', state: topicNavigation(core) }">Topic 의미 검색</RouterLink>
    </div>
    <TopicMetadata :core="metadata" :error="servingPending ? null : error" :loading="loading" :changed="changed"
                   :hide-features="operational" @refresh="refresh()" />
    <DataState v-if="servingPending" empty="분석 게시물이 준비될 때까지 기다리고 있습니다." compact />
    <div v-if="operational" class="topic-operation-features" data-testid="topic-operation-features">
      <span><strong>검색</strong> · {{ searchEnabled ? '준비 완료' : !queryEnabled ? '웹의 실제 질의가 비활성화되어 있습니다.' : operationsFeatureMessage(searchFeature) }}</span>
      <span><strong>산업 분석</strong> · {{ industryEnabled ? '준비 완료' : operationsFeatureMessage(industryFeature) }}</span>
    </div>
    <Panel v-if="core" :title="operational ? '확정 Topic' : 'Topic 목록'">
      <form class="topic-filters" aria-label="Topic 목록 필터" @submit.prevent="apply">
        <label>정렬<select v-model="sort" aria-label="정렬"><option value="trend">트렌드 점수</option><option value="recent">최근 언급</option><option value="documents">문서 수</option></select></label>
        <label>출처<input v-model="source" aria-label="출처" maxlength="128" placeholder="정확한 출처 코드" /></label>
        <label>산업 코드<input v-model="industry" aria-label="산업 코드" maxlength="128" placeholder="정확한 산업 코드" :disabled="!industryEnabled" /></label>
        <button class="button" type="submit">적용</button>
      </form>
      <DataState v-if="partLoading || partError || !page?.items.length" :loading="partLoading" :error="partError"
                 :empty="empty" @retry="move(offset)" />
      <template v-else>
        <div class="table-scroll">
          <table class="data-table topic-table">
            <thead><tr><th scope="col">Topic</th><th scope="col">상태</th><th scope="col">트렌드 점수</th><th scope="col">소속 문서</th><th scope="col">최근 언급 · UTC</th></tr></thead>
            <tbody>
              <tr v-for="topic in page.items" :key="topic.topic_id">
                <th scope="row"><RouterLink class="panel-link mono wrap" :to="{ name: 'topic-detail', params: { topicId: topic.topic_id }, state: topicNavigation(part) }">{{ topic.topic_id }}</RouterLink></th>
                <td><Badge :value="topic.status" /></td>
                <td>{{ topic.latest_window?.trend_score == null ? '미확인' : number(topic.latest_window.trend_score) }}</td>
                <td>{{ number(topic.catalog_document_count) }}</td>
                <td>{{ time(topic.latest_window?.last_mention_at) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
      <Pagination v-if="page" :offset="page.offset" :limit="page.limit" :total="page.total" @move="move" />
    </Panel>
    <TopicCandidateOverview v-if="operational" />
  </div>
</template>
