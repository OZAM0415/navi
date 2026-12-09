import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../src/api.ts'
import { createTopicView } from '../src/topic-view.ts'

const a = { dataset: 'mock' as const, serving_generation: 'a'.repeat(64), serving_publication: null, data: 'first' }
const b = { ...a, serving_publication: `${a.serving_generation}-${'b'.repeat(32)}`, data: 'recovered' }
function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(complete => { resolve = complete })
  return { promise, resolve }
}

test('a physical publication mismatch clears all slices and restarts once without repeating a POST', async () => {
  let loads = 0
  let resets = 0
  let posts = 0
  const view = createTopicView(() => Promise.resolve(loads++ === 0 ? a : b), () => { resets++ })
  await view.refresh()
  await view.run(() => { posts++; return Promise.resolve({ ...b, data: 'wrong publication' }) })
  assert.equal(view.core.value?.data, 'recovered')
  assert.equal(view.part.value, null)
  assert.equal(view.changed.value, true)
  assert.equal(resets, 1)
  assert.equal(loads, 2)
  assert.equal(posts, 1)
})

test('repeated conflicts in a recovery stop automatic reload until manually retried', async () => {
  let loads = 0
  const conflict = () => Promise.reject(new ApiError('topic_snapshot_changed', 409))
  const view = createTopicView(() => ++loads === 2 ? conflict() : Promise.resolve(a), () => {})
  await view.refresh()
  await view.run(conflict)
  assert.equal(loads, 2)
  assert.equal(view.error.value, 'topic_snapshot_changed')
  assert.equal(view.core.value, null)
  await view.refresh(conflict, false)
  assert.equal(loads, 2)
  await view.refresh()
  assert.equal(loads, 3)
})

test('superseded requests lose both results and errors even when the loader ignores abortion', async () => {
  const old = deferred<typeof a>()
  const view = createTopicView(() => Promise.resolve(a), () => {})
  await view.refresh()
  let oldSignal: AbortSignal | undefined
  const previous = view.run((_, signal) => { oldSignal = signal; return old.promise })
  await view.run(() => Promise.resolve({ ...a, data: 'current' }))
  assert.equal(oldSignal?.aborted, true)
  old.resolve(b)
  await previous
  assert.equal(view.part.value?.data, 'current')
  assert.equal(view.changed.value, false)
})

test('an obsolete conflict cannot restart the view or finish the newer loading state', async () => {
  const obsolete = Promise.withResolvers<typeof a>()
  const current = deferred<typeof a>()
  let anchors = 0
  let resets = 0
  const view = createTopicView(() => { anchors++; return Promise.resolve(a) }, () => { resets++ })
  await view.refresh()
  const previous = view.run(() => obsolete.promise)
  const pending = view.run(() => current.promise)

  obsolete.reject(new ApiError('topic_snapshot_changed', 409))
  await previous
  assert.equal(view.partLoading.value, true)
  assert.equal(view.partError.value, null)
  assert.equal(view.changed.value, false)
  assert.equal(anchors, 1)
  assert.equal(resets, 0)

  current.resolve({ ...a, data: 'current' })
  await pending
  assert.equal(view.partLoading.value, false)
  assert.equal(view.part.value?.data, 'current')
})

test('rights refresh empties the previous slice, even when the reference is unchanged', async () => {
  const refreshed = deferred<typeof a>()
  let loads = 0
  const view = createTopicView(() => loads++ === 0 ? Promise.resolve(a) : refreshed.promise, () => {})
  await view.refresh()
  await view.run(() => Promise.resolve({ ...a, data: 'previously visible' }))
  const pending = view.refresh(undefined, false)
  assert.equal(view.part.value, null)
  assert.equal(view.core.value, null)
  refreshed.resolve(a)
  await pending
  assert.equal(view.part.value, null)
  assert.equal(view.core.value?.data, 'first')
})

test('a selected feature failure preserves the core, while a common failure clears it', async () => {
  const view = createTopicView(() => Promise.resolve(a), () => {})
  await view.refresh()
  await view.run(() => Promise.reject(new ApiError('industry_not_ready', 503)))
  assert.equal(view.core.value?.data, 'first')
  assert.equal(view.partError.value, 'industry_not_ready')
  await view.run(() => Promise.reject(new ApiError('topic_serving_not_ready', 503)))
  assert.equal(view.core.value, null)
  assert.equal(view.part.value, null)
  assert.equal(view.error.value, 'topic_serving_not_ready')
})

test('a related route starts with the source publication and recovers once from its replacement', async () => {
  const references: unknown[] = []
  const view = createTopicView(expected => {
    references.push(expected)
    return expected ? Promise.reject(new ApiError('topic_snapshot_changed', 409)) : Promise.resolve(b)
  }, () => {}, undefined, a)
  await view.refresh()
  assert.deepEqual(references, [a, undefined])
  assert.equal(view.core.value?.serving_publication, b.serving_publication)
  assert.equal(view.changed.value, true)
})
