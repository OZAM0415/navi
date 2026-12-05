<script setup lang="ts">
import { RouterLink } from 'vue-router'
import type { EventOverview, IndustryMapping } from '../generated/api.ts'
import { number, score, time } from '../format.ts'
import Badge from './Badge.vue'
import Icon from './Icon.vue'
defineProps<{ events: EventOverview[]; mappings?: Record<string, IndustryMapping[]>; compact?: boolean }>()
</script>

<template>
  <div class="table-scroll" tabindex="0" aria-label="사건 목록">
    <table class="data-table" :class="{ condensed: compact }">
      <thead><tr><th scope="col">사건명</th><th scope="col">상태</th><th scope="col" class="numeric">종합 점수</th><th scope="col">최근 관측 · UTC</th><th scope="col">관련 산업</th><th scope="col" class="numeric">문서</th></tr></thead>
      <tbody>
        <tr v-for="event in events" :key="event.event_id">
          <th scope="row"><RouterLink class="event-link" :to="{ name: 'event', params: { eventId: event.event_id } }">{{ event.title ?? '제목 미제공' }} <Icon name="chevron" :size="14" /></RouterLink></th>
          <td><Badge :value="event.status" /></td>
          <td class="numeric"><strong class="score" v-if="event.latest_window?.trend_score != null">{{ score(event.latest_window.trend_score) }}</strong><Badge v-else :value="event.analysis_status" /></td>
          <td class="muted nowrap">{{ time(event.last_observed_at) }}</td>
          <td><div class="chips"><span class="chip" v-for="industry in (mappings?.[event.event_id] ?? []).filter(item => item.industry_code).slice(0, 3)" :key="industry.industry_code ?? ''">{{ industry.industry_name }}</span><span v-if="!mappings?.[event.event_id]?.some(item => item.industry_code)" class="muted">—</span></div></td>
          <td class="numeric">{{ number(event.document_count) }}</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
