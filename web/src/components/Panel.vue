<script setup lang="ts">
defineProps<{ title: string; subtitle?: string }>()
</script>
<template>
  <section class="panel">
    <div class="panel-head"><div><h2>{{ title }}</h2><p v-if="subtitle">{{ subtitle }}</p></div><slot name="action" /></div>
    <slot />
  </section>
</template>
