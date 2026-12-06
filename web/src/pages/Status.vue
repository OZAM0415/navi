<script setup lang="ts">
import { computed, shallowRef, watch } from 'vue'
import { call } from '../api.ts'
import { session, useSnapshot } from '../data.ts'
import { externalLink, label, number, time } from '../format.ts'
import type { Status } from '../generated/api.ts'
import Panel from '../components/Panel.vue'
import Badge from '../components/Badge.vue'
import DataState from '../components/DataState.vue'
import Icon from '../components/Icon.vue'

const props = withDefaults(defineProps<{ sourcesPage?: boolean }>(), { sourcesPage: false })
const { value: sources, error, loading, retry } = useSnapshot(async (expected, signal) =>
  (await call('/api/v1/sources', { expected, signal })).data, [() => props.sourcesPage], () => props.sourcesPage)
const publicStatus = session.status
const active = session.active
const health = shallowRef<'ok' | 'failed' | null>(null)
const readiness = shallowRef<Status | null>(null)
const readinessFailed = shallowRef(false)
watch([publicStatus, session.statusError, () => props.sourcesPage], (_current, _previous, onCleanup) => {
  if (props.sourcesPage) return
  const controller = new AbortController()
  if (session.statusError.value) { health.value = null; readiness.value = null }
  onCleanup(() => controller.abort())
  void call('/health', { signal: controller.signal }).then(() => { if (!controller.signal.aborted) health.value = 'ok' })
    .catch(() => { if (!controller.signal.aborted) health.value = 'failed' })
  void call('/ready', { signal: controller.signal }).then(result => {
    if (!controller.signal.aborted) { readiness.value = result; readinessFailed.value = false }
  }).catch(() => { if (!controller.signal.aborted) { readiness.value = null; readinessFailed.value = true } })
}, { immediate: true })
const failure = computed(() => error.value ?? (!active.value ? session.blockedReason.value : null))
const generations = computed(() => active.value ? [
  { title: 'Serving 세대', value: active.value.serving_generation },
  { title: 'Silver 스냅샷', value: active.value.silver_snapshot },
  { title: '사건 카탈로그', value: active.value.catalog_generation },
  { title: '트렌드 Gold', value: active.value.gold_generation },
  { title: '산업 Gold', value: active.value.industry_generation },
  { title: 'FAISS 검색', value: active.value.search_generation },
] : [])
function refresh() { void session.refresh(); retry() }
</script>

<template>
  <div class="page-heading"><div><h1>{{ sourcesPage ? '데이터 출처' : '시스템 상태' }}</h1>
    <p>{{ sourcesPage ? 'API가 보고한 수집 범위, 분석 상태 및 이용 제한' : 'Backend 준비 상태와 현재 게시된 분석 세대' }}</p></div>
    <button class="button" type="button" @click="refresh"><Icon name="refresh" :size="15" /> 갱신</button>
  </div>
  <Panel v-if="sourcesPage" title="등록 출처">
    <DataState v-if="failure || loading || !sources?.length" :error="failure" :loading="loading" empty="게시된 출처 정보가 없습니다." @retry="refresh" />
    <div v-else class="source-grid">
      <article class="source-card" v-for="item in sources" :key="`${item.dataset}:${item.source}`">
        <div class="source-card-top"><Icon name="sources" :size="23" /><div><h3>{{ item.name }}</h3><span class="mono muted">{{ item.source }}</span></div><span class="chip" :class="item.dataset === 'mock' ? 'warning' : ''">{{ item.dataset === 'mock' ? 'DEMO DATA' : '실제 출처' }}</span></div>
        <dl class="definition-grid">
          <div><dt>수집 상태</dt><dd><Badge :value="item.collection_state" /></dd></div>
          <div><dt>분석 상태</dt><dd><Badge :value="item.analysis_state" /></dd></div>
          <div><dt>임베딩 이용 범위</dt><dd><Badge :value="item.embedding_state" /></dd></div>
          <div><dt>고유 메타데이터</dt><dd>{{ item.metadata_count != null ? `${number(item.metadata_count)}건` : '—' }}</dd></div>
          <div v-if="item.coverage_start && item.coverage_end"><dt>조회 확인 구간</dt><dd>{{ item.coverage_start }} ~ {{ item.coverage_end }}</dd></div>
          <div v-if="item.used_calls != null"><dt>사용 · 잔여 호출</dt><dd>{{ number(item.used_calls) }}회 · {{ number(item.remaining_calls) }}회</dd></div>
          <div v-if="item.source_reported_zero_days != null"><dt>0건 응답 일수</dt><dd>{{ number(item.source_reported_zero_days) }}일</dd></div>
        </dl>
        <a v-if="externalLink(item.source_url)" class="panel-link" :href="externalLink(item.source_url)" target="_blank" rel="noopener noreferrer">공식 출처 <Icon name="link" :size="14" /></a>
      </article>
    </div>
  </Panel>
  <template v-else>
    <div v-if="session.statusError.value" class="generation-warning" role="status"><Icon name="warning" /> 현재 Backend 상태를 새로 확인하지 못했습니다.</div>
    <div class="analysis-grid">
      <Panel title="서비스 준비 상태" class="span-6">
        <dl class="status-rows">
          <div><dt>Backend 연결</dt><dd>{{ health === 'ok' ? '응답 확인' : health === 'failed' ? '연결 실패' : '확인 중' }}</dd></div>
          <div><dt>Serving 데이터</dt><dd><Badge v-if="readiness" :value="readiness.data_state" dots /><span v-else>{{ readinessFailed ? '확인 실패' : '확인 중' }}</span></dd></div>
          <div><dt>산업 관계</dt><dd>{{ readiness ? readiness.industry_available ? '게시됨' : '준비되지 않음' : '미확인' }}</dd></div>
          <div><dt>AI 검색 연동</dt><dd>{{ readiness ? label(readiness.search_state) : '미확인' }}</dd></div>
          <div><dt>검색 인덱스</dt><dd>{{ active?.search_generation ? '활성 세대에 연결됨' : '활성 인덱스 없음' }}</dd></div>
          <div><dt>분석 기준 · UTC</dt><dd>{{ time(active?.analysis_as_of) }}</dd></div>
        </dl>
      </Panel>
      <Panel title="분석 게시 세대" class="span-6">
        <dl v-if="generations.length" class="status-rows generation-rows"><div v-for="row in generations" :key="row.title"><dt>{{ row.title }}</dt><dd class="mono wrap">{{ row.value ?? '—' }}</dd></div></dl>
        <DataState v-else :error="session.blockedReason.value" empty="표시할 분석 세대가 없습니다." @retry="refresh" />
      </Panel>
    </div>
  </template>
</template>
