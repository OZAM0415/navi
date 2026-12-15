<script setup lang="ts">
import { computed, ref } from 'vue'
import DataState from '../components/DataState.vue'
import Pagination from '../components/Pagination.vue'
import Panel from '../components/Panel.vue'
import TopicDocuments from '../components/TopicDocuments.vue'
import TopicMetadata from '../components/TopicMetadata.vue'
import { number } from '../format.ts'
import { topicCall } from '../topic-api.ts'
import { requireTopicAccess, topicMetadata } from '../topic-display.ts'
import { useTopicView, type TopicReference } from '../topic-view.ts'

const endpoint = '/api/v1/topics/documents'
const limit = 20
const offset = ref(0)

function loadPage(expected: TopicReference | undefined, signal: AbortSignal, start: number) {
  requireTopicAccess()
  return topicCall(endpoint, { expected, signal, query: { limit, offset: start } })
}

const { core, part, error, partError, loading, partLoading, changed, refresh, run } = useTopicView(
  (expected, signal) => loadPage(expected, signal, 0),
  () => { offset.value = 0 },
  (expected, signal, first) => first && offset.value === 0
    ? Promise.resolve(first) : loadPage(expected, signal, offset.value),
)
const metadata = computed(() => topicMetadata(core.value, part.value))
const page = computed(() => part.value?.data)
const records = computed(() => page.value?.items.map(document => ({ document })) ?? [])

function refreshFirstPage() {
  offset.value = 0
  void refresh()
}

function move(start: number) {
  offset.value = start
  void run((expected, signal) => loadPage(expected, signal, start))
}
</script>

<template>
  <div data-testid="pipeline-documents">
    <div class="page-heading"><h1>수집 문서 탐색</h1></div>
    <TopicMetadata :core="metadata" :error="error" :loading="loading" :changed="changed" hide-features
                   refresh-label="새로고침" demo-text="합성 수집 문서를 표시합니다." @refresh="refreshFirstPage" />
    <Panel v-if="core" title="기사 목록" :subtitle="page?.total ? `총 ${number(page.total)}건` : undefined">
      <DataState v-if="partLoading || partError || !records.length" :loading="partLoading" :error="partError"
                 empty="조회 가능한 수집 문서가 없습니다 · 0건" @retry="move(offset)" />
      <TopicDocuments v-else :items="records" />
      <Pagination v-if="page" :total="page.total" :offset="page.offset" :limit="page.limit" @move="move" />
    </Panel>
  </div>
</template>
