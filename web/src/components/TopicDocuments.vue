<script setup lang="ts">
import type { TopicDocument } from '../generated/topic-api.ts'
import { externalLink } from '../format.ts'
import { topicSourceLabel } from '../topic-display.ts'
defineProps<{ items: Array<{ document: TopicDocument; rank?: number; cosine_similarity?: number }> }>()
</script>

<template>
  <ul class="topic-records">
    <li v-for="{ document, rank, cosine_similarity } in items" :key="JSON.stringify([document.source, document.doc_id, document.revision_id])">
      <div class="topic-record-title">
        <span v-if="rank != null" class="topic-rank" :aria-label="`순위 ${rank}`">{{ rank }}</span>
        <a v-if="externalLink(document.canonical_url)" :href="externalLink(document.canonical_url)" target="_blank" rel="noopener noreferrer">{{ document.title ?? '원문 열기' }} ↗</a>
        <strong v-else>{{ document.title ?? '제목 미제공' }}</strong>
        <span v-if="cosine_similarity != null" class="topic-match">코사인 유사도 <strong>{{ cosine_similarity }}</strong></span>
      </div>
      <dl class="topic-record-ids mono"><div><dt>출처</dt><dd>{{ topicSourceLabel(document.source) }}</dd></div><div><dt>문서</dt><dd>{{ document.doc_id }}</dd></div><div><dt>리비전</dt><dd>{{ document.revision_id }}</dd></div></dl>
    </li>
  </ul>
</template>
