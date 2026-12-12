<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import Panel from '../components/Panel.vue'
import TopicDocuments from '../components/TopicDocuments.vue'
import TopicMetadata from '../components/TopicMetadata.vue'
import { number, time } from '../format.ts'
import { topicCall } from '../topic-api.ts'
import { requireTopicAccess, topicSourceLabel } from '../topic-display.ts'
import { linkedTopicReference, useTopicView } from '../topic-view.ts'

const props = defineProps<{ topicId: string }>()
const { core, error, loading, changed, refresh } = useTopicView(
  (expected, signal) => {
    requireTopicAccess()
    return topicCall('/api/v2/topics/{topic_id}', { topicId: props.topicId, expected, signal })
  },
  () => {},
  undefined,
  linkedTopicReference(),
)
const topic = computed(() => core.value?.data)
</script>

<template>
  <div data-testid="singleton-topic-detail">
    <div class="page-heading">
      <h1>{{ topic?.representative_title ?? 'Topic 상세' }}</h1>
      <RouterLink class="button quiet" to="/topics">Topic 목록</RouterLink>
    </div>
    <TopicMetadata :core="core" :error="error" :loading="loading" :changed="changed" hide-features
                   :analysis-generations="core ?? undefined" demo-text="합성 기사에서 생성한 Topic을 표시합니다." @refresh="refresh()" />
    <template v-if="topic">
      <Panel title="Topic 정보">
        <dl class="topic-record-ids">
          <div><dt>Topic ID</dt><dd class="mono wrap">{{ topic.topic_id }}</dd></div>
          <div><dt>생성 근거</dt><dd>적격 기사 한 건</dd></div>
          <div><dt>출처</dt><dd>{{ topic.sources.map(topicSourceLabel).join(', ') }}</dd></div>
          <div><dt>첫 발견 기준 · UTC</dt><dd>{{ time(topic.first_discovered_at) }}</dd></div>
          <div><dt>최신 갱신 기준 · UTC</dt><dd>{{ time(topic.updated_at) }}</dd></div>
        </dl>
      </Panel>
      <Panel title="소속 기사" :subtitle="`${number(topic.document_count)}건`">
        <TopicDocuments :items="topic.documents.map(document => ({ document }))" />
      </Panel>
    </template>
  </div>
</template>
