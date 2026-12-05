<script setup lang="ts">
import type { Document } from '../generated/api.ts'
import { externalLink, time } from '../format.ts'
import Badge from './Badge.vue'
import Icon from './Icon.vue'
defineProps<{ docs: Document[] }>()
</script>
<template>
  <ul class="evidence-list" v-if="docs.length">
    <li v-for="doc in docs" :key="`${doc.doc_id}:${doc.revision_id}`">
      <span class="evidence-icon"><Icon name="document" /></span>
      <div>
        <a v-if="externalLink(doc.canonical_url)" :href="externalLink(doc.canonical_url)" rel="noopener noreferrer" target="_blank">{{ doc.title ?? doc.source_record_id }} <Icon name="link" :size="13" /></a>
        <strong v-else>{{ doc.title ?? doc.source_record_id }}</strong>
        <p>{{ doc.source }} · 원천 ID {{ doc.source_record_id }} · 리비전 {{ doc.revision_id }}</p>
        <p>수집 {{ time(doc.collected_at) }} · 게시 {{ time(doc.published_at) }} · 발생 {{ time(doc.event_time) }} · UTC</p>
        <details><summary>문서 계보</summary><dl class="definition-grid"><div><dt>문서 ID</dt><dd class="mono wrap">{{ doc.doc_id }}</dd></div><div><dt>수집 세트</dt><dd class="mono wrap">{{ doc.collection_id }}</dd></div><div><dt>Bronze SHA-256</dt><dd class="mono wrap">{{ doc.bronze_sha256 }}</dd></div></dl></details>
      </div>
      <Badge :value="doc.embedding_rights" />
    </li>
  </ul>
  <div v-else class="data-state compact">현재 페이지에 표시할 근거 문서가 없습니다.</div>
</template>
