<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import Panel from './Panel.vue'
import DataState from './DataState.vue'
import { topicCandidatesCall } from '../topic-api.ts'
import { createTopicCandidateView } from '../topic-candidate-view.ts'
import { generation, number, ratio } from '../format.ts'

const { result, loading, error, refresh, dispose } = createTopicCandidateView((offset, generation, signal) =>
  topicCandidatesCall({ limit: 3, offset, generation, signal }))
let timer: number | undefined
onMounted(() => {
  void refresh(false)
  timer = window.setInterval(() => { if (!document.hidden) void refresh(false) }, 30_000)
})
onUnmounted(() => { window.clearInterval(timer); dispose() })
</script>

<template>
  <Panel title="Topic 후보" class="spaced-panel" data-testid="topic-candidate-overview">
    <template #action><RouterLink class="panel-link" to="/topics/candidates">후보 목록과 기사 보기</RouterLink></template>
    <p class="panel-note">유사 문서 두 건 이상을 묶은 실험 결과입니다. 확정 및 트렌드 검증 전의 후보입니다.</p>
    <DataState v-if="loading || error || !result?.data.items.length" :loading="loading" :error="error"
               empty="현재 문서에서 생성된 후보가 없습니다." compact @retry="refresh()" />
    <template v-else>
      <p class="muted">후보 {{ number(result.data.total) }}개 · 최소 그룹화 기준 {{ ratio(result.similarity_threshold) }}</p>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th scope="col">후보</th><th scope="col">그룹 문서 수</th><th scope="col">최소–최대 유사도</th></tr></thead>
          <tbody><tr v-for="group in result.data.items" :key="group.candidate_id">
            <th scope="row" class="mono" :title="group.candidate_id">{{ generation(group.candidate_id) }}</th>
            <td>{{ number(group.document_count) }}건</td><td>{{ ratio(group.min_similarity) }}–{{ ratio(group.max_similarity) }}</td>
          </tr></tbody>
        </table>
      </div>
    </template>
  </Panel>
</template>
