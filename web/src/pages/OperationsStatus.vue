<script setup lang="ts">
import { computed } from 'vue'
import Panel from '../components/Panel.vue'
import Icon from '../components/Icon.vue'
import DataState from '../components/DataState.vue'
import { operations } from '../operations-state.ts'
import { operationEvidence, operationNames, operationReason, operationResults, operationStates } from '../operations-display.ts'
import { generation, number, time } from '../format.ts'
import { topicQueryEnabled } from '../topic-mode.ts'
import type { ComponentStatus } from '../generated/topic-api.ts'

const { result, loading, error, refresh } = operations
const serviceNames = new Set(['backend', 'topic_serving', 'event_serving'])
const services = computed(() => result.value?.components.filter(row => serviceNames.has(row.name)) ?? [])
const queryEnabled = topicQueryEnabled()
const pipeline = computed(() => result.value?.components.filter(row => !serviceNames.has(row.name)).map(
  (row): ComponentStatus => row.name === 'topic_search' && !queryEnabled
    ? { ...row, state: 'disabled', evidence: 'configuration', reason: 'web_query_disabled', generation: null, publication: null }
    : row,
) ?? [])
const metrics: Record<string, Record<string, string>> = {
  bronze: { documents: '마지막 검증 수집 슬롯', input_count: 'Silver에서 확인한 입력' },
  silver: { input_count: '처리 입력', document_revision_count: '새 문서 리비전',
    duplicate_count: '중복', quarantine_count: '격리' },
  embedding: { queue_candidates: '현재 대기열', legacy_queue_count: '이전 대기열 항목',
    embedded: '새 임베딩', already_embedded: '재사용 벡터', already_failed: '기존 영구 실패',
    deferred: '재시도 대기', retryable_error: '일시 실패', permanent_error: '새 영구 실패',
    invalid_silver_item: '입력 검증 실패' },
  topic_input: { documents: '분석 대상' },
  topic_candidates: { candidates: '후보' },
  catalog: { topics: '확정 Topic', pending: '할당 대기' },
  topic_serving: { documents: '분석 대상', topics: '확정 Topic' },
  event_serving: { events: '게시된 Event' },
}

function stageMetrics(row: ComponentStatus) {
  if (row.name === 'embedding' && row.counts?.queue_candidates == null && row.counts?.already_final != null) {
    return {
      embedded: '새 임베딩', already_final: '이전 종료 합계', deferred: '재시도 대기',
      permanent_error: '영구 실패',
    }
  }
  return metrics[row.name]
}
</script>

<template>
  <div data-testid="operations-status">
    <div class="page-heading">
      <div>
        <h1>시스템 상태</h1>
        <p>서비스 응답, 분석 게시물과 Job 실행 기록을 확인합니다.</p>
      </div>
      <button class="button" type="button" :disabled="loading" @click="refresh()"><Icon name="refresh" :size="15" /> 갱신</button>
    </div>
    <DataState v-if="error || !result" :loading="loading || !error" :error="error" @retry="refresh()" />
    <template v-else>
      <p class="muted" data-testid="operations-checked-at">조회 시각 · UTC {{ time(result.checked_at) }}</p>
      <div class="analysis-grid operations-services">
        <Panel v-for="row in services" :key="row.name" :title="operationNames[row.name]" class="span-4" :data-testid="`operations-${row.name}`">
          <div class="operations-state">
            <span class="badge" :class="operationStates[row.state ?? 'unknown'].tone">{{ operationStates[row.state ?? 'unknown'].text }}</span>
            <span class="muted">{{ operationEvidence[row.evidence ?? 'none'] }}</span>
          </div>
          <p v-if="operationReason(row.reason)" class="panel-note">{{ operationReason(row.reason) }}</p>
          <dl v-if="row.generation || row.observed_at" class="status-rows">
            <div v-if="row.generation"><dt>세대</dt><dd class="mono" :title="row.generation">{{ generation(row.generation) }}</dd></div>
            <div v-if="row.publication"><dt>활성 게시물</dt><dd class="mono" :title="row.publication">{{ row.publication.slice(-12) }}</dd></div>
            <div v-if="row.analysis_as_of"><dt>분석 기준 · UTC</dt><dd>{{ time(row.analysis_as_of) }}</dd></div>
            <div v-if="row.published_at"><dt>게시 시각 · UTC</dt><dd>{{ time(row.published_at) }}</dd></div>
            <div v-if="row.observed_at"><dt>최근 확인 · UTC</dt><dd>{{ time(row.observed_at) }}</dd></div>
            <div v-for="(caption, field) in metrics[row.name]" :key="field"><dt>{{ caption }}</dt>
              <dd>{{ row.counts?.[field] == null ? '미확인' : number(row.counts[field]) }}</dd>
            </div>
          </dl>
        </Panel>
      </div>

      <Panel title="파이프라인">
        <p class="panel-note">건수는 확인한 게시물 또는 마지막 성공 기록의 범위입니다. GPU 연결은 배치의 마지막 준비 점검 결과입니다.</p>
        <div class="table-scroll">
          <table class="data-table">
            <thead><tr><th scope="col">단계</th><th scope="col">상태와 근거</th><th scope="col">건수와 게시 정보</th></tr></thead>
            <tbody>
              <tr v-for="row in pipeline" :key="row.name" :data-testid="`operations-${row.name}`">
                <th scope="row">{{ operationNames[row.name] }}</th>
                <td>
                  <div class="operations-state">
                    <span class="badge" :class="operationStates[row.state ?? 'unknown'].tone">{{ operationStates[row.state ?? 'unknown'].text }}</span>
                    <span class="muted">{{ operationEvidence[row.evidence ?? 'none'] }}</span>
                  </div>
                  <p v-if="operationReason(row.reason)">{{ operationReason(row.reason) }}</p>
                  <small v-if="row.observed_at" class="muted">최근 확인 · UTC {{ time(row.observed_at) }}</small>
                </td>
                <td>
                  <div v-for="(caption, field) in stageMetrics(row)" :key="field">
                    {{ caption }} <strong>{{ row.counts?.[field] == null ? '미확인' : number(row.counts[field]) }}</strong>
                  </div>
                  <div v-if="row.name === 'collector'">수집 주기 · UTC <span class="mono">{{ row.schedule ?? '미확인' }}</span></div>
                  <div v-if="row.generation">세대 <span class="mono" :title="row.generation">{{ generation(row.generation) }}</span></div>
                  <div v-if="row.publication">게시물 <span class="mono" :title="row.publication">{{ row.publication.slice(-12) }}</span></div>
                  <span v-if="!metrics[row.name] && row.name !== 'collector' && !row.generation" class="muted">—</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </Panel>

      <Panel title="Job 실행 원장">
        <p class="panel-note">시각은 UTC입니다. 실행 중은 원장에 남은 기록이며, —는 확인할 시각이 없는 경우입니다.</p>
        <div class="table-scroll">
          <table class="data-table" data-testid="operations-jobs">
            <thead><tr><th scope="col">Job</th><th scope="col">최근 결과</th><th scope="col">실행 시작</th><th scope="col">최근 기록</th>
              <th scope="col">마지막 성공</th><th scope="col">소요 시간</th><th scope="col">사유</th></tr></thead>
            <tbody>
              <tr v-for="job in result.jobs" :key="job.name">
                <th scope="row">{{ operationNames[job.name] }}</th>
                <td>
                  <span class="badge" :class="operationStates[job.state ?? 'unknown'].tone">{{ operationStates[job.state ?? 'unknown'].text }}</span>
                  <small v-if="job.result" class="muted"> {{ operationResults[job.result] }}</small>
                </td>
                <td>{{ time(job.started_at) }}</td><td>{{ time(job.finished_at ?? job.started_at) }}</td><td>{{ time(job.last_success_at) }}</td>
                <td>{{ job.elapsed_seconds == null ? '미확인' : `${number(job.elapsed_seconds)}초` }}</td>
                <td>{{ operationReason(job.reason) || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </Panel>
    </template>
  </div>
</template>
