import { shallowRef } from 'vue'
import { ApiError } from './api.ts'
import type { OperationsStatus } from './generated/topic-api.ts'
import type { TopicSnapshotRef } from './topic-api.ts'

const result = shallowRef<OperationsStatus | null>(null)
const loading = shallowRef(false)
const error = shallowRef<string | null>(null)
let pending: AbortController | undefined

async function refresh() {
  pending?.abort()
  pending = new AbortController()
  const { signal } = pending
  loading.value = true
  try {
    const { operationsStatusCall } = await import('./topic-api.ts')
    const status = await operationsStatusCall(signal)
    if (signal.aborted) return
    result.value = status
    error.value = null
  } catch (cause) {
    if (signal.aborted) return
    result.value = null
    error.value = cause instanceof ApiError ? cause.code : 'backend_connection_failed'
  } finally {
    if (!signal.aborted) loading.value = false
  }
}

function dispose() {
  pending?.abort()
  result.value = null
  loading.value = false
  error.value = null
}

export function matchesOperationsPublication(status: OperationsStatus | null, reference: TopicSnapshotRef | null) {
  const published = status?.components.find(entry => entry.name === 'topic_serving')
  return Boolean(reference?.dataset === 'real' && published?.state === 'healthy'
    && published.generation === reference.serving_generation && published.publication === reference.serving_publication)
}

export function operationFeature(name: 'industry_gold' | 'topic_search', reference: TopicSnapshotRef | null) {
  const feature = result.value?.components.find(entry => entry.name === name)
  return feature?.state === 'disabled' || matchesOperationsPublication(result.value, reference) ? feature : undefined
}

export const operations = { result, loading, error, refresh, dispose }
