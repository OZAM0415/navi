import { computed, onScopeDispose, shallowRef, watch, type WatchSource } from 'vue'
import { ApiError, call } from './api.ts'
import type { Generation, Status } from './generated/api.ts'

const status = shallowRef<Status | null>(null)
const statusError = shallowRef<string | null>(null)
const allowDemo = import.meta.env.DEV || import.meta.env.VITE_ALLOW_DEMO === 'true'
const active = computed(() => {
  const value = status.value?.active
  return value?.dataset === 'mock' && !allowDemo ? null : value ?? null
})
const blockedDemo = computed(() => status.value?.active?.dataset === 'mock' && !allowDemo)
const blockedReason = computed(() => blockedDemo.value ? 'demo_disabled'
  : statusError.value ?? (status.value && !status.value.active ? 'serving_not_ready' : null))
let polling: Promise<void> | undefined

function refresh(): Promise<void> {
  if (!polling) polling = call('/api/v1/status').then(value => {
    status.value = value
    statusError.value = null
  }).catch(error => { statusError.value = errorCode(error) })
    .finally(() => { polling = undefined })
  return polling
}

export const session = { status, active, blockedDemo, blockedReason, statusError, refresh }

export function errorCode(error: unknown): string {
  return error instanceof ApiError ? error.code : 'backend_connection_failed'
}

export function useSnapshot<T>(load: (generation: Generation, signal: AbortSignal) => Promise<T>,
                               dependencies: WatchSource[] = [], enabled: () => boolean = () => true) {
  const value = shallowRef<T | null>(null)
  const error = shallowRef<string | null>(null)
  const loading = shallowRef(true)
  const revision = shallowRef(0)
  let request: AbortController | undefined
  const stop = watch([() => active.value?.serving_generation, revision, ...dependencies], () => {
    request?.abort()
    const controller = new AbortController()
    request = controller
    const generation = active.value
    value.value = null
    error.value = null
    loading.value = enabled()
    if (!generation || !enabled()) return
    load(generation, controller.signal).then(result => {
      if (!controller.signal.aborted) value.value = result
    }).catch(cause => {
      if (controller.signal.aborted) return
      error.value = errorCode(cause)
      if (error.value === 'generation_changed') void refresh()
    }).finally(() => { if (!controller.signal.aborted) loading.value = false })
  }, { immediate: true })
  onScopeDispose(() => { stop(); request?.abort() })
  return { value, error, loading, retry: () => revision.value++ }
}

export async function optional<T>(value: Promise<T>, codes: string[]): Promise<T | null> {
  try { return await value }
  catch (error) { if (codes.includes(errorCode(error))) return null; throw error }
}
