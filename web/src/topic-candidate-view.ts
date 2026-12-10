import { shallowRef } from 'vue'
import { ApiError } from './api.ts'
import type { TopicCandidatesResponse } from './topic-api.ts'

export function createTopicCandidateView(fetchPage: (
  offset: number, generation: string | undefined, signal: AbortSignal,
) => Promise<TopicCandidatesResponse>) {
  const result = shallowRef<TopicCandidatesResponse | null>(null)
  const loading = shallowRef(false)
  const error = shallowRef<string | null>(null)
  const changed = shallowRef(false)
  let pending: AbortController | undefined
  let offset = 0
  let generation: string | undefined
  let waitingForManual = false

  async function load(nextOffset: number, expected: string | undefined, recovering = false): Promise<void> {
    pending?.abort()
    pending = new AbortController()
    const signal = pending.signal
    result.value = null
    loading.value = true
    error.value = null
    try {
      const page = await fetchPage(nextOffset, expected, signal)
      if (signal.aborted) return
      result.value = page
      offset = page.data.offset
      generation = page.candidate_generation
    } catch (cause) {
      if (signal.aborted) return
      const code = cause instanceof ApiError ? cause.code : 'backend_connection_failed'
      if (code === 'topic_candidate_snapshot_changed') {
        changed.value = true
        offset = 0
        generation = undefined
        if (!recovering) return await load(0, undefined, true)
        waitingForManual = true
      }
      error.value = code
    } finally {
      if (!signal.aborted) loading.value = false
    }
  }

  function refresh(manual = true) {
    if (!manual && (loading.value || waitingForManual)) return
    if (manual) {
      changed.value = false
      waitingForManual = false
    }
    return load(offset, generation)
  }

  return {
    result, loading, error, changed, refresh,
    move(nextOffset: number) {
      if (!result.value) return
      changed.value = false
      return load(nextOffset, generation)
    },
    dispose() {
      pending?.abort()
      result.value = null
      loading.value = false
    },
  }
}
