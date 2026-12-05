<script setup lang="ts">
import type { EventOverview } from '../generated/api.ts'
import { number, percent, ratio, score } from '../format.ts'
import Badge from './Badge.vue'
defineProps<{ event: EventOverview }>()
const fields = [
  { name: '절대 언급량', key: 'volume', field: 'volume_score' },
  { name: '증가 추세', key: 'growth', field: 'growth_score' },
  { name: '출처 다양성', key: 'diversity', field: 'diversity_score' },
  { name: '지속성', key: 'persistence', field: 'persistence_score' },
  { name: '최신성', key: 'recency', field: 'recency_score' },
] as const
</script>

<template>
  <div class="breakdown">
    <div class="breakdown-summary">
      <div><span>종합 트렌드 점수</span><strong class="score">{{ score(event.latest_window?.trend_score) }} <small>/ 100</small></strong></div>
      <Badge :value="event.analysis_status" dots />
    </div>
    <div class="component-scores" aria-label="구성 점수와 가중치">
      <div class="score-labels"><span>구성 요소</span><span>요소 점수</span><span>가중치</span></div>
      <div v-for="field in fields" :key="field.key" class="score-line">
        <span>{{ field.name }}</span><div class="bar-val"><span class="meter" aria-hidden="true"><i v-if="event.latest_window?.[field.field] != null" :style="{ width: `${100 * event.latest_window[field.field]!}%` }" /></span><b>{{ ratio(event.latest_window?.[field.field]) }}</b></div><span>{{ percent(event.weights[field.key]) }}</span>
      </div>
    </div>
    <dl class="definition-grid">
      <div><dt>분석 신뢰도</dt><dd>{{ percent(event.latest_window?.confidence) }}</dd></div>
      <div><dt>과거 기준선 평균</dt><dd>{{ number(event.latest_window?.baseline_mean) }}<span v-if="event.latest_window?.baseline_mean != null">건</span></dd></div>
      <div><dt>기준선 관측 창</dt><dd>{{ number(event.latest_window?.baseline_windows_observed) }}</dd></div>
      <div><dt>기준선 상태</dt><dd><Badge :value="event.latest_window?.baseline_status ?? event.analysis_status" /></dd></div>
    </dl>
    <p class="panel-note">요소 점수는 0–1 범위입니다. 종합 점수는 Backend의 가중 결과이며 분석 신뢰도는 별도 지표입니다.</p>
  </div>
</template>
