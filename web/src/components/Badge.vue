<script setup lang="ts">
import { colors, label } from '../format.ts'
defineProps<{ value?: string | null; dots?: boolean }>()
</script>
<template><span :class="['badge', colors(value)]"><i v-if="dots" class="dot" />{{ label(value) }}</span></template>
