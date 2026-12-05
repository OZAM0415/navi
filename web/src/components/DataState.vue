<script setup lang="ts">
import Icon from './Icon.vue'
import { messages } from '../format.ts'
defineProps<{ loading?: boolean; error?: string | null; empty?: string; compact?: boolean }>()
defineEmits<{ retry: [] }>()
</script>

<template>
  <div v-if="error" :class="['data-state', { compact }]" role="status">
    <span class="state-symbol warn"><Icon name="warning" :size="19" /></span>
    <span>{{ messages[error] ?? '데이터를 불러올 수 없습니다.' }}</span>
    <button class="button quiet" type="button" @click="$emit('retry')">다시 확인</button>
  </div>
  <div v-else-if="loading" :class="['data-state', { compact }]" role="status" aria-busy="true">
    <span class="spinner" /> 분석 데이터를 불러오는 중입니다.
  </div>
  <div v-else :class="['data-state', { compact }]" role="status"><Icon name="events" />{{ empty ?? '표시할 데이터가 없습니다.' }}</div>
</template>
