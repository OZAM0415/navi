<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import DataState from '../components/DataState.vue'
import Pagination from '../components/Pagination.vue'
import Panel from '../components/Panel.vue'
import { externalLink, generation, number, ratio } from '../format.ts'
import { topicCandidatesCall } from '../topic-api.ts'
import { createTopicCandidateView } from '../topic-candidate-view.ts'
import { requireTopicAccess } from '../topic-display.ts'

const { result, loading, error, changed, refresh, move, dispose } = createTopicCandidateView((offset, generation, signal) => {
  requireTopicAccess()
  return topicCandidatesCall({ limit: 20, offset, generation, signal })
})
let timer: number | undefined

function onVisibilityChange() {
  if (document.hidden) dispose()
  else void refresh(false)
}

onMounted(() => {
  onVisibilityChange()
  document.addEventListener('visibilitychange', onVisibilityChange)
  timer = window.setInterval(() => { if (!document.hidden) void refresh(false) }, 30_000)
})
onUnmounted(() => {
  document.removeEventListener('visibilitychange', onVisibilityChange)
  window.clearInterval(timer)
  dispose()
})
</script>

<template>
  <div data-testid="topic-candidates">
    <div class="page-heading">
      <div>
        <h1>Topic 후보</h1>
        <p>유사한 문서 두 건 이상을 모은 실험 결과입니다. 독립 출처 확인을 마친 Topic은 별도로 볼 수 있습니다.</p>
      </div>
      <RouterLink class="button" :to="{ name: 'topics' }">확정 Topic 목록</RouterLink>
    </div>
    <div v-if="result?.dataset === 'mock'" class="demo-banner" role="status"><b>DEMO DATA</b><span>합성 문서로 게시한 Topic 후보입니다.</span></div>
    <div v-if="changed && result" class="generation-warning" role="status">후보 게시물이 변경되어 첫 페이지를 조회했습니다.</div>
    <Panel title="후보 목록">
      <template #action><button type="button" class="button quiet" @click="refresh()">새로고침</button></template>
      <p v-if="result" class="topic-candidate-summary">
        그룹화 기준 {{ ratio(result.similarity_threshold) }} ·
        <span :title="result.candidate_generation">후보 세대 {{ generation(result.candidate_generation) }}</span>
      </p>
      <DataState v-if="loading || error || !result?.data.items.length" :loading="loading" :error="error"
                 empty="현재 확인된 Topic 후보가 없습니다." @retry="refresh()" />
      <template v-else>
        <div class="table-scroll">
          <table class="data-table topic-table">
            <thead><tr><th scope="col">후보 ID</th><th scope="col">문서 수</th><th scope="col">최소 유사도</th><th scope="col">최대 유사도</th><th scope="col">기사</th></tr></thead>
            <tbody>
              <tr v-for="candidate in result.data.items" :key="candidate.candidate_id">
                <th scope="row" class="mono wrap" :title="candidate.candidate_id">{{ generation(candidate.candidate_id) }}</th>
                <td>{{ number(candidate.document_count) }}</td>
                <td>{{ ratio(candidate.min_similarity) }}</td>
                <td>{{ ratio(candidate.max_similarity) }}</td>
                <td>
                  <ul v-if="candidate.documents.some(article => article.title || externalLink(article.url))" class="topic-candidate-articles">
                    <template v-for="(article, index) in candidate.documents" :key="index">
                      <li v-if="article.title || externalLink(article.url)">
                        <a v-if="externalLink(article.url)" :href="externalLink(article.url)" target="_blank" rel="noopener noreferrer">{{ article.title ?? '원문 열기' }} ↗</a>
                        <span v-else>{{ article.title }}</span>
                      </li>
                    </template>
                  </ul>
                  <span v-else>표시 가능한 기사 없음</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <Pagination :offset="result.data.offset" :limit="result.data.limit" :total="result.data.total" @move="move" />
      </template>
    </Panel>
  </div>
</template>
