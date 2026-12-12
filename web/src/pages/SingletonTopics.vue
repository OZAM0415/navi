<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import DataState from '../components/DataState.vue'
import Pagination from '../components/Pagination.vue'
import Panel from '../components/Panel.vue'
import TopicMetadata from '../components/TopicMetadata.vue'
import { number } from '../format.ts'
import { topicCall } from '../topic-api.ts'
import { requireTopicAccess, topicMetadata, topicSourceLabel } from '../topic-display.ts'
import { topicNavigation, useTopicView, type TopicReference } from '../topic-view.ts'

const limit = 20
const offset = ref(0)
function load(expected: TopicReference | undefined, signal: AbortSignal, start: number) {
  requireTopicAccess()
  return topicCall('/api/v2/topics', { expected, signal, query: { limit, offset: start } })
}
const { core, part, error, loading, partError, partLoading, changed, refresh, run } = useTopicView(
  (expected, signal) => load(expected, signal, 0),
  () => { offset.value = 0 },
  (expected, signal, first) => first && offset.value === 0
    ? Promise.resolve(first) : load(expected, signal, offset.value),
)
const metadata = computed(() => topicMetadata(core.value, part.value))
const page = computed(() => part.value?.data)
function move(start: number) {
  offset.value = start
  void run((expected, signal) => load(expected, signal, start))
}
</script>

<template>
  <div data-testid="singleton-topics">
    <div class="page-heading">
      <h1>Topic 탐색</h1>
      <RouterLink class="button quiet" to="/topics/confirmed">기존 확정 Topic</RouterLink>
    </div>
    <TopicMetadata :core="metadata" :error="error" :loading="loading" :changed="changed" hide-features
                   :analysis-generations="core ?? undefined" demo-text="합성 기사에서 생성한 Topic을 표시합니다." @refresh="refresh()" />
    <Panel v-if="core" title="기사 기반 Topic" :subtitle="page ? `총 ${number(page.total)}개` : undefined">
      <DataState v-if="partLoading || partError || !page?.items.length" :loading="partLoading" :error="partError"
                 empty="생성된 Topic이 없습니다." @retry="move(offset)" />
      <div v-else class="table-scroll">
        <table class="data-table topic-table">
          <thead><tr><th scope="col">Topic</th><th scope="col">소속 기사</th><th scope="col">출처</th></tr></thead>
          <tbody>
            <tr v-for="topic in page.items" :key="topic.topic_id">
              <th scope="row">
                <RouterLink class="panel-link wrap" :to="{ name: 'singleton-topic', params: { topicId: topic.topic_id }, state: topicNavigation(part) }">
                  {{ topic.representative_title ?? '제목 미제공' }}
                </RouterLink>
              </th>
              <td>{{ number(topic.document_count) }}건</td>
              <td>{{ topic.sources.map(topicSourceLabel).join(', ') }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <Pagination v-if="page" :offset="page.offset" :limit="page.limit" :total="page.total" @move="move" />
    </Panel>
  </div>
</template>
