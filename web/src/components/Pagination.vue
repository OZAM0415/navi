<script setup lang="ts">
import Icon from './Icon.vue'
import { number } from '../format.ts'
const props = defineProps<{ total: number; offset: number; limit: number }>()
const emit = defineEmits<{ move: [offset: number] }>()
</script>
<template>
  <nav v-if="props.total" class="pagination" aria-label="결과 페이지">
    <span>총 {{ number(total) }}건 · {{ number(offset + 1) }}–{{ number(Math.min(offset + limit, total)) }}건</span>
    <div class="pagination-controls">
      <button class="button icon-only" aria-label="이전 페이지" :disabled="offset === 0" @click="emit('move', Math.max(0, offset - limit))"><Icon name="chevron" class="rotate" :size="15" /></button>
      <span>{{ Math.floor(offset / limit) + 1 }} / {{ Math.ceil(total / limit) }}</span>
      <button class="button icon-only" aria-label="다음 페이지" :disabled="offset + limit >= total" @click="emit('move', offset + limit)"><Icon name="chevron" :size="15" /></button>
    </div>
  </nav>
</template>
