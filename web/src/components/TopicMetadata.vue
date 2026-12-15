<script setup lang="ts">
import type { TopicMetadata } from '../topic-display.ts'
import { topicFeature } from '../topic-display.ts'
import { realTopicPreview } from '../topic-mode.ts'
import { generation, time } from '../format.ts'
import Badge from './Badge.vue'
import DataState from './DataState.vue'
import Icon from './Icon.vue'
import TopicStaleNotice from './TopicStaleNotice.vue'

defineProps<{
  core: TopicMetadata | null
  loading: boolean
  error: string | null
  changed: boolean
  hideFeatures?: boolean
  refreshLabel?: string
  demoText?: string
  analysisGenerations?: { topic_catalog_generation: string; topic_gold_generation: string }
}>()
defineEmits<{ refresh: [] }>()
const preview = realTopicPreview()
</script>

<template>
  <div class="topic-session">
    <div v-if="changed" class="generation-warning" data-testid="topic-snapshot-changed" role="status">
      <Icon name="warning" /> 게시물이 변경되었습니다. 첫 조회부터 다시 시작합니다.
    </div>
    <div v-if="preview" class="generation-warning" data-testid="topic-real-preview-banner" role="status">
      <Icon name="warning" /> <strong>실제 데이터 미리보기 · 품질 미검증</strong>
    </div>
    <div v-else-if="core?.dataset === 'mock'" class="demo-banner" data-testid="topic-demo-banner" role="status">
      <b>DEMO DATA</b><span>{{ demoText ?? '합성 Topic 게시물과 Mock 검색을 표시합니다.' }}</span>
    </div>
    <TopicStaleNotice v-if="core?.stale" />
    <dl v-if="core" class="topic-metadata" data-testid="topic-metadata">
      <div><dt>분석 기준 · UTC</dt><dd>{{ time(core.analysis_as_of) }}</dd></div>
      <div><dt>논리 세대</dt><dd :title="core.serving_generation" class="mono">{{ generation(core.serving_generation) }}</dd></div>
      <div><dt>물리 게시물</dt><dd :title="core.serving_publication ?? undefined" class="mono">{{ core.serving_publication ? core.serving_publication.slice(-10) : 'v1' }}</dd></div>
      <div><dt>데이터셋</dt><dd>{{ core.dataset }}</dd></div>
      <template v-if="!hideFeatures">
        <div v-for="(caption, key) in { industry: '산업', search: '검색' }" :key="key"><dt>{{ caption }}</dt><dd>
          <Badge :value="topicFeature(core.features[key]).text" :tone="topicFeature(core.features[key]).tone" />
        </dd></div>
      </template>
    </dl>
    <details v-if="analysisGenerations" class="topic-timeline-table">
      <summary>분석 세대</summary>
      <dl class="topic-record-ids">
        <div><dt>Catalog</dt><dd class="mono wrap">{{ analysisGenerations.topic_catalog_generation }}</dd></div>
        <div><dt>Gold</dt><dd class="mono wrap">{{ analysisGenerations.topic_gold_generation }}</dd></div>
      </dl>
    </details>
    <div v-if="error !== 'demo_disabled'" class="topic-refresh">
      <button type="button" class="button quiet" :disabled="loading" @click="$emit('refresh')">
        <Icon name="refresh" :size="15" /> {{ refreshLabel ?? 'Topic 갱신' }}
      </button>
    </div>
    <DataState v-if="loading || error" :loading="loading" :error="error" @retry="$emit('refresh')" />
  </div>
</template>
