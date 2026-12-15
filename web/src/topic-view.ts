import { onMounted, onScopeDispose, shallowRef } from 'vue'
import { ApiError } from './api.ts'
import { sameTopicSnapshot, topicReference, type TopicSnapshotRef } from './topic-api.ts'
import { topicRuntimeDataset } from './topic-mode.ts'

export type TopicReference = TopicSnapshotRef
type Anchor<A> = (expected: TopicReference | undefined, signal: AbortSignal) => Promise<A>
type Slice<P, A> = (expected: TopicReference, signal: AbortSignal, refreshed?: A) => Promise<P>

export function topicNavigation(reference: TopicReference | null) {
  if (!reference) return {}
  const { dataset, serving_generation, serving_publication } = reference
  return { topicSnapshot: { dataset, serving_generation, serving_publication } }
}

export function linkedTopicReference(): TopicReference | undefined {
  const reference = window.history.state?.topicSnapshot
  if (!reference || reference.dataset !== topicRuntimeDataset() || typeof reference.serving_generation !== 'string'
      || (reference.serving_publication !== null && typeof reference.serving_publication !== 'string')) return
  try {
    topicReference(reference)
    return reference
  } catch {
    return undefined
  }
}

export function createTopicView<A extends TopicReference, P extends TopicReference = A>(
  anchor: Anchor<A>, reset: () => void, visible?: Slice<P, A>, initial?: TopicReference,
) {
  const core = shallowRef<A | null>(null)
  const part = shallowRef<P | null>(null)
  const error = shallowRef<string | null>(null)
  const partError = shallowRef<string | null>(null)
  const loading = shallowRef(false)
  const partLoading = shallowRef(false)
  const changed = shallowRef(false)
  let reference = initial
  let pending: AbortController | undefined
  let waitingForManual = false

  function begin() {
    pending?.abort()
    pending = new AbortController()
    part.value = null
    partError.value = null
    return pending.signal
  }

  function verify(value: TopicReference, expected?: TopicReference) {
    if (expected && !sameTopicSnapshot(expected, value)) throw new ApiError('topic_snapshot_changed', 409)
  }

  function clearCore() {
    core.value = null
    part.value = null
    partError.value = null
  }

  async function execute({ reload, load, recovery = false }: {
    reload: boolean; load?: Slice<P, A>; recovery?: boolean
  }): Promise<void> {
    const signal = begin()
    loading.value = reload
    partLoading.value = Boolean(load)
    if (reload) {
      clearCore()
      error.value = null
    }
    try {
      if (reload) {
        const value = await anchor(reference, signal)
        if (signal.aborted) return
        verify(value, reference)
        const { dataset, serving_generation, serving_publication } = value
        reference = { dataset, serving_generation, serving_publication }
        core.value = value
        loading.value = false
      }
      if (load && reference) {
        const value = await load(reference, signal, reload ? core.value ?? undefined : undefined)
        if (signal.aborted) return
        verify(value, reference)
        part.value = value
      }
    } catch (cause) {
      if (signal.aborted) return
      const code = cause instanceof ApiError ? cause.code : 'backend_connection_failed'
      if (cause instanceof ApiError && cause.status === 409) {
        clearCore()
        reference = undefined
        changed.value = true
        reset()
        if (!recovery) await execute({ reload: true, load: visible, recovery: true })
        else {
          waitingForManual = true
          error.value = 'topic_snapshot_changed'
        }
      } else if (!core.value || code === 'topic_serving_not_ready') {
        clearCore()
        error.value = code
      } else partError.value = code
    } finally {
      if (!signal.aborted) {
        loading.value = false
        partLoading.value = false
      }
    }
  }

  function refresh(load = visible, manual = true) {
    if (waitingForManual && !manual) return
    if (manual) {
      changed.value = false
      waitingForManual = false
    }
    return execute({ reload: true, load })
  }

  function run(load?: Slice<P, A>) {
    if (!core.value || waitingForManual) return
    changed.value = false
    return execute({ reload: false, load })
  }

  return { core, part, error, partError, loading, partLoading, changed, refresh, run, dispose: () => pending?.abort() }
}

export function useTopicView<A extends TopicReference, P extends TopicReference = A>(
  anchor: Anchor<A>, reset: () => void, visible?: Slice<P, A>, initial?: TopicReference,
) {
  const view = createTopicView(anchor, reset, visible, initial)
  let timer: number | undefined
  onMounted(() => {
    void view.refresh()
    timer = window.setInterval(() => {
      if (!view.loading.value && !view.partLoading.value) void view.refresh(visible, false)
    }, 30_000)
  })
  onScopeDispose(() => {
    window.clearInterval(timer)
    view.dispose()
  })
  return view
}
