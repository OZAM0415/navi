import assert from 'node:assert/strict'
import { test } from 'node:test'
import { matchesLinkedEvent, topicFeature } from '../src/topic-display.ts'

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
