import assert from 'node:assert/strict'
import test from 'node:test'
import { ApiError } from '../src/api.ts'
import { topicCandidatesCall } from '../src/topic-api.ts'
import { createTopicCandidateView } from '../src/topic-candidate-view.ts'

const base = 'http://127.0.0.1'
const generation = 'a'.repeat(64)
const document = { document_id: 'doc-a', document_revision: 'rev-a', title: '정책 기사', url: null }
const candidate = {
  candidate_id: 'c'.repeat(64), document_count: 2, min_similarity: 0.71, max_similarity: 0.71,
  documents: [document, { ...document, document_id: 'doc-b', title: null }],
}
const response = {
  dataset: 'mock' as const, candidate_generation: generation, topic_input_generation: 'b'.repeat(64),
  similarity_threshold: 0.60, data: { items: [candidate], offset: 0, limit: 20, total: 21 },
}

function hasError(code: string, status: number) {
  return (error: unknown) => error instanceof ApiError && error.code === code && error.status === status
}

test('candidate pagination uses its own exact generation and never caches evidence', async context => {
  const page = { ...response, data: { ...response.data, offset: 20 } }
  context.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(url, `${base}/api/v1/topics/candidates?limit=20&offset=20&candidate_generation=${generation}`)
    assert.equal(init.method, 'GET')
    assert.equal(init.cache, 'no-store')
    return Response.json(page)
  })
  assert.deepEqual(await topicCandidatesCall({ base, limit: 20, offset: 20, generation }), page)
})

test('candidate responses require exact dataset, generation, and evidence schema', async context => {
  for (const invalid of [
    { ...response, dataset: 'real' },
    { ...response, candidate_generation: 'invalid' },
    { ...response, similarity_threshold: 2 },
    { ...response, data: { ...response.data, items: [{ ...candidate, document_count: 1 }] } },
    { ...response, data: { ...response.data, items: [{ ...candidate, min_similarity: 0.8 }] } },
    { ...response, data: { ...response.data, items: [{ ...candidate, documents: [{ ...document, title: undefined }] }] } },
  ]) {
    context.mock.method(globalThis, 'fetch', async () => Response.json(invalid))
    await assert.rejects(topicCandidatesCall({ base, limit: 20, offset: 0 }), hasError('invalid_response', 200))
    context.mock.restoreAll()
  }
  context.mock.method(globalThis, 'fetch', async () => Response.json(response))
  await assert.rejects(topicCandidatesCall({ base, limit: 20, offset: 0, generation: 'd'.repeat(64) }),
    hasError('topic_candidate_snapshot_changed', 409))
})

test('candidate refresh removes the previous evidence and ignores a superseded response', async () => {
  const delayed = Promise.withResolvers<typeof response>()
  const refreshed = { ...response, data: { ...response.data, items: [], total: 0 } }
  const expected: Array<AbortSignal> = []
  const view = createTopicCandidateView((_offset, _generation, signal) => {
    expected.push(signal)
    return expected.length === 2 ? delayed.promise : Promise.resolve(expected.length === 1 ? response : refreshed)
  })
  await view.refresh()
  assert.deepEqual(view.result.value, response)
  const stale = view.refresh()
  assert.equal(view.result.value, null)
  await view.refresh()
  assert.equal(expected[1].aborted, true)
  delayed.resolve(response)
  await stale
  assert.deepEqual(view.result.value, refreshed)
  assert.equal(view.loading.value, false)
})

test('candidate pagination discards old evidence and restarts once after a snapshot change', async () => {
  const requests: Array<[number, string | undefined]> = []
  const next = { ...response, candidate_generation: 'd'.repeat(64) }
  const view = createTopicCandidateView((offset, generation) => {
    requests.push([offset, generation])
    if (offset > 0) {
      assert.equal(view.result.value, null)
      return Promise.reject(new ApiError('topic_candidate_snapshot_changed', 409))
    }
    return Promise.resolve(requests.length === 1 ? response : next)
  })
  await view.refresh()
  await view.move(20)
  assert.deepEqual(requests, [[0, undefined], [20, generation], [0, undefined]])
  assert.deepEqual(view.result.value, next)
  assert.equal(view.changed.value, true)
})
