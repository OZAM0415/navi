<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { init, use, type ECharts } from 'echarts/core'
import { LineChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent, AriaComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { TimelineWindow } from '../generated/api.ts'
import { label } from '../format.ts'

use([LineChart, GridComponent, LegendComponent, TooltipComponent, AriaComponent, CanvasRenderer])
type ChartRow = Pick<TimelineWindow, 'window_start' | 'window_end' | 'document_count' | 'baseline_mean' | 'trend_score' | 'coverage_complete'>
const props = defineProps<{ rows: ChartRow[]; basis: string; observed?: boolean }>()
const element = ref<HTMLElement | null>(null)
const metric = ref<'mentions' | 'score'>('mentions')
let chart: ECharts | undefined
let resize: ResizeObserver | undefined

function values(field: 'document_count' | 'baseline_mean' | 'trend_score') {
  const points: [number, number | null][] = []
  let previousEnd = 0
  for (const row of props.rows) {
    const start = Date.parse(row.window_start)
    if (previousEnd && start > previousEnd) points.push([previousEnd, null])
    points.push([start, field === 'document_count' && !props.observed && !row.coverage_complete && row.document_count === 0 ? null : row[field] ?? null])
    previousEnd = Date.parse(row.window_end)
  }
  return points
}

function draw() {
  const count = metric.value === 'mentions'
  const data = values(count ? 'document_count' : 'trend_score')
  const baseline = values('baseline_mean')
  const countLabel = props.observed ? '관측 문서 수' : '고유 문서 수'
  chart?.setOption({
    animation: false, useUTC: true, backgroundColor: 'transparent', textStyle: { color: '#94A3B8', fontSize: 11 },
    aria: { enabled: true, label: { description: `${label(props.basis)}별 ${count ? countLabel + '와 과거 기준선' : '종합 트렌드 점수'} 차트` } },
    tooltip: { trigger: 'axis', renderMode: 'richText', backgroundColor: '#1E293B', borderColor: '#263244', textStyle: { color: '#F1F5F9' }, confine: true },
    legend: { bottom: 0, icon: 'roundRect', textStyle: { color: '#94A3B8' }, itemWidth: 14 },
    grid: { top: 21, right: 18, bottom: 52, left: 44 },
    xAxis: { type: 'time', minInterval: 1000, splitNumber: 6, axisLabel: { hideOverlap: true, color: '#94A3B8' },
      axisLine: { lineStyle: { color: '#263244' } }, splitLine: { show: false } },
    yAxis: { type: 'value', min: 0, max: count ? undefined : 100, minInterval: 1,
      axisLabel: { color: '#94A3B8' }, splitLine: { lineStyle: { color: '#263244', type: 'dashed' } } },
    series: [
      { name: count ? countLabel : '종합 점수 (100점)', data, type: 'line', symbol: 'circle', symbolSize: 7, connectNulls: false,
        itemStyle: { color: '#F97316' }, lineStyle: { color: '#F97316', width: 2 }, areaStyle: { color: '#F97316', opacity: 0.08 } },
      ...(count ? [{ name: '과거 기준선 평균', data: baseline, type: 'line', symbol: 'circle', symbolSize: 6, connectNulls: false,
        itemStyle: { color: '#38BDF8' }, lineStyle: { color: '#38BDF8', width: 1, type: 'dashed' } }] : []),
    ],
  }, { notMerge: true })
}

onMounted(() => {
  if (!element.value) return
  chart = init(element.value, undefined, { renderer: 'canvas' })
  resize = new ResizeObserver(() => chart?.resize())
  resize.observe(element.value)
  draw()
})
watch([() => props.rows, () => props.basis, metric], draw)
onBeforeUnmount(() => { resize?.disconnect(); chart?.dispose() })
</script>

<template>
  <div class="chart-toolbar">
    <span>{{ label(basis) }} · UTC</span>
    <div class="segmented" aria-label="차트 지표">
      <button type="button" :aria-pressed="metric === 'mentions'" @click="metric='mentions'">언급량</button>
      <button type="button" :aria-pressed="metric === 'score'" @click="metric='score'">종합 점수</button>
    </div>
  </div>
  <div ref="element" class="trend-chart" data-testid="trend-chart" role="img" :aria-label="`${label(basis)} 시계열`" />
  <p v-if="metric === 'score' && rows.every(row => row.trend_score == null)" class="panel-note">이 구간에는 계산 가능한 종합 점수가 없습니다.</p>
  <p v-else class="panel-note">결측 구간은 빈 구간으로 표시합니다. 관측 0건은 축의 0에 표시합니다.</p>
</template>
