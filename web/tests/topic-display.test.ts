import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../src/api.ts'
import { createTopicView } from '../src/topic-view.ts'
import { matchesLinkedEvent, topicFeature, topicMetadata, type TopicMetadata } from '../src/topic-display.ts'

test('a Topic Event link requires both the recorded Event identity and catalog', () => {
  const response = { catalog_generation: 'catalog-1', data: { event_id: 'event-1' } }
  assert.equal(matchesLinkedEvent('event-1', 'catalog-1', response), true)
  assert.equal(matchesLinkedEvent('event-1', 'catalog-2', response), false)
  assert.equal(matchesLinkedEvent('event-2', 'catalog-1', response), false)
})

test('feature states distinguish unevaluated, ready and unavailable', () => {
  assert.equal(topicFeature(undefined).text, '미평가')
  assert.equal(topicFeature({ state: 'ready', generation: 'a' }).text, '준비 완료')
  assert.equal(topicFeature({ state: 'corrupt' }).text, '사용 불가')
})

const fresh: TopicMetadata = {
  dataset: 'mock', serving_generation: 'a'.repeat(64), serving_publication: null,
  analysis_as_of: '2026-01-01T00:00:00Z', stale: false,
  features: { industry: { state: 'ready', generation: 'b'.repeat(64) } },
}

test('visible Topic metadata shows stale from an accepted slice without replacing identity or dropping features', () => {
  const slice = { stale: true, features: { search: { state: 'not_ready' as const } } }
  assert.deepEqual(topicMetadata(fresh, slice), {
    ...fresh, stale: true, features: { ...fresh.features, ...slice.features },
  })
  assert.equal(fresh.stale, false)
})

test('fresh slices keep the warning for a stale anchor, and removed responses contribute nothing', () => {
  const stale = { ...fresh, stale: true }
  assert.equal(topicMetadata(stale, fresh)?.stale, true)
  assert.equal(topicMetadata(fresh, null)?.stale, false)
  assert.equal(topicMetadata(fresh, fresh)?.stale, false)
  assert.equal(topicMetadata(null, stale), null)
})

test('only adopted responses affect stale across replacement, aborted completion and 409', async () => {
  let anchors = 0
  let resets = 0
  const view = createTopicView(() => { anchors++; return Promise.resolve(fresh) }, () => { resets++ })
  const visible = () => topicMetadata(view.core.value, view.part.value)
  const late = Promise.withResolvers<TopicMetadata>()
  await view.refresh()
  await view.run(() => Promise.resolve({ ...fresh, stale: true }))
  assert.equal(visible()?.stale, true)
  assert.equal(anchors, 1)
  assert.equal(resets, 0)

  const obsolete = view.run(() => late.promise)
  assert.equal(visible()?.stale, false)
  await view.run(() => Promise.resolve(fresh))
  late.resolve({ ...fresh, stale: true })
  await obsolete
  assert.equal(visible()?.stale, false)
  assert.equal(anchors, 1)

  await view.run(() => Promise.resolve({ ...fresh, stale: true }))
  await view.run(() => Promise.reject(new ApiError('topic_snapshot_changed', 409)))
  assert.equal(visible()?.stale, false)
  assert.equal(view.part.value, null)
  assert.equal(anchors, 2)
  assert.equal(resets, 1)
})
