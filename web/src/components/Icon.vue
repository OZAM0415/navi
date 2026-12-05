<script setup lang="ts">
const props = withDefaults(defineProps<{ name: string; size?: number }>(), { size: 18 })
const paths: Record<string, string[]> = {
  dashboard: ['M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z'],
  events: ['M12 3 2.5 8l9.5 5 9.5-5-9.5-5Z', 'm3 12 9 5 9-5M3 16l9 5 9-5'],
  industry: ['M10 5h4m-7 5 3-3m4 0 3 3M8 17h8', 'M9 5a2 2 0 1 1 4 0 2 2 0 0 1-4 0ZM4 17a2 2 0 1 1 4 0 2 2 0 0 1-4 0Zm12 0a2 2 0 1 1 4 0 2 2 0 0 1-4 0Z', 'm7 9-2 5m12-5 2 5'],
  search: ['M15.5 15.5 21 21a.7.7 0 0 0 1-1l-5.5-5.5', 'M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0Z'],
  sources: ['M5 7c0 1.7 3.1 3 7 3s7-1.3 7-3-3.1-3-7-3-7 1.3-7 3Zm0 0v10c0 1.7 3.1 3 7 3s7-1.3 7-3V7M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3'],
  status: ['M2 12h4l3-7 5 14 3-7h5'],
  trend: ['m3 17 5-5 4 3 8-9m-5 0h5v5'],
  document: ['M6 3h8l4 4v14H6zM14 3v5h4M9 12h6m-6 4h6'],
  clock: ['M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z', 'M12 7v5l4 2'],
  refresh: ['M20 8a8 8 0 0 0-14-2L3 9m0-5v5h5m-4 7a8 8 0 0 0 14 2l3-3m0 5v-5h-5'],
  arrow: ['M4 12h15m-6-6 6 6-6 6'],
  chevron: ['m9 5 7 7-7 7'],
  warning: ['M12 3 2 21h20L12 3Zm0 6v5m0 3v.2'],
  link: ['M13 5h6v6m0-6-9 9m7 0v5H5V7h5'],
  minus: ['M5 12h14'], plus: ['M5 12h14M12 5v14'], fit: ['M9 4H4v5m11-5h5v5m0 6v5h-5M4 15v5h5'],
}
</script>

<template>
  <svg viewBox="0 0 24 24" :width="props.size" :height="props.size" fill="none" stroke="currentColor" stroke-width="1.6"
       stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path v-for="path in paths[props.name] ?? paths.status" :key="path" :d="path" />
  </svg>
</template>
