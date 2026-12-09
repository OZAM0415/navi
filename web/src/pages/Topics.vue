<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import type { TopicResponses } from '../generated/topic-api.ts'
import { topicCall } from '../topic-api.ts'
import { topicNavigation, useTopicView } from '../topic-view.ts'
import { requireTopicDemo } from '../topic-display.ts'
import { number, time } from '../format.ts'
import Panel from '../components/Panel.vue'
import TopicMetadata from '../components/TopicMetadata.vue'
import Badge from '../components/Badge.vue'
import DataState from '../components/DataState.vue'
import Pagination from '../components/Pagination.vue'

const limit = 20
const offset = ref(0)
const sort = ref('trend')
const source = ref('')
const industry = ref('')
const applied = ref({ sort: 'trend', source: '', industry_code: '' })
const { core, part, error, partError, loading, partLoading, changed, refresh, run } = useTopicView<TopicResponses['/api/v1/topics']>(
  (expected, signal) => {
    requireTopicDemo()
    return topicCall('/api/v1/topics', { expected, signal, query: { limit, sort: applied.value.sort } })
  },
  () => { offset.value = 0 },
  (expected, signal, refreshed) => {
    if (offset.value === 0 && !applied.value.source && !applied.value.industry_code && refreshed) {
      return Promise.resolve(refreshed)
    }
    return topicCall('/api/v1/topics', { expected, signal, query: { limit, offset: offset.value, ...applied.value } })
  },
)
const page = computed(() => part.value?.data)
const metadata = computed(() => core.value && { ...core.value, features: { ...core.value.features, ...part.value?.features } })

function apply() {
  offset.value = 0
  applied.value = { sort: sort.value, source: source.value.trim(), industry_code: industry.value.trim() }
  void refresh()
}

function move(value: number) {
  offset.value = value
  void run((expected, signal) => topicCall('/api/v1/topics', {
    expected, signal, query: { limit, offset: value, ...applied.value },
  }))
}
</script>

<template>
  <div data-testid="topic-list">
    <div class="page-heading">
      <div><h1>Topic 대시보드</h1><p>관심이 변하는 Topic을 찾고 소속 문서와 산업 관계를 살펴봅니다.</p></div>
      <RouterLink class="button" :to="{ name: 'topic-search', state: topicNavigation(core) }">Topic 의미 검색</RouterLink>
    </div>
    <TopicMetadata :core="metadata" :error="error" :loading="loading" :changed="changed" @refresh="refresh()" />
    <Panel v-if="core" title="Topic 목록">
      <form class="topic-filters" aria-label="Topic 목록 필터" @submit.prevent="apply">
        <label>정렬<select v-model="sort" aria-label="정렬"><option value="trend">트렌드 점수</option><option value="recent">최근 언급</option><option value="documents">문서 수</option></select></label>
        <label>출처<input v-model="source" aria-label="출처" maxlength="128" placeholder="정확한 출처 코드" /></label>
        <label>산업 코드<input v-model="industry" aria-label="산업 코드" maxlength="128" placeholder="정확한 산업 코드" /></label>
        <button class="button" type="submit">적용</button>
      </form>
      <DataState v-if="partLoading || partError || !page?.items.length" :loading="partLoading" :error="partError"
                 empty="조건에 맞는 Topic이 없습니다." @retry="move(offset)" />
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
  </div>
</template>
