import assert from 'node:assert/strict'
import test from 'node:test'
import captures from '../../contracts/api/topic_examples/http.json' with { type: 'json' }
import { TopicApiError, sameTopicSnapshot, topicCall, topicReference, type TopicRoute } from '../src/topic-api.ts'
import { realTopicPreview, topicQueryEnabled, topicRuntimeDataset } from '../src/topic-mode.ts'

const base = 'http://127.0.0.1'
const listRoute = '/api/v1/topics'
const articleListRoute = '/api/v1/topics/documents'
const detailRoute = '/api/v1/topics/{topic_id}'
const searchRoute = '/api/v1/topics/search'
const topicId = captures.detail.response.json.data.topic_id
const list = captures.list.response.json
const documentSearch = captures.search_documents.response.json

function hasError(code: string, status: number) {
  return (error: unknown) => error instanceof TopicApiError && error.code === code && error.status === status
}

test('the Topic client consumes all recorded A01 responses by method and HTTP status', async context => {
  for (const [name, { request, response }] of Object.entries(captures)) {
    const relative = new URL(request.path, base)
    const segment = relative.pathname.split('/')[4]
    const topicPath = segment && request.method === 'GET' && relative.pathname !== articleListRoute
    const route = (topicPath ? relative.pathname.replace(`/${segment}`, '/{topic_id}') : relative.pathname) as TopicRoute
    context.mock.method(globalThis, 'fetch', async (url, init) => {
      assert.equal(url, `${base}${request.path}`, name)
      assert.equal(init.method, request.method, name)
      assert.equal(init.cache, 'no-store', name)
      if ('json' in request) {
        assert.deepEqual(JSON.parse(init.body), request.json, name)
        assert.equal(init.headers['Content-Type'], 'application/json', name)
      }
      return Response.json(response.json, { status: response.status })
    })
    const result = topicCall(route, {
      base, topicId: topicPath ? segment : undefined, query: Object.fromEntries(relative.searchParams),
      body: 'json' in request ? request.json as never : undefined,
    })
    if ('error' in response.json) await assert.rejects(result, hasError(response.json.error.code, response.status), name)
    else assert.deepEqual(await result, response.json, name)
    context.mock.restoreAll()
  }
})

test('article paging sends both snapshot references and requires a document revision', async context => {
  const first = captures.documents.response.json
  const expected = { ...first, dataset: 'mock' as const, serving_publication: `${first.serving_generation}-${'a'.repeat(32)}` }
  const article = first.data.items[0]
  const page = { ...expected, data: { total: 3, limit: 1, offset: 1, items: [article] } }
  let body: unknown = page
  context.mock.method(globalThis, 'fetch', async (url, init) => {
    const requested = new URL(url)
    assert.equal(requested.pathname, articleListRoute)
    assert.equal(requested.searchParams.get('offset'), '1')
    assert.equal(requested.searchParams.get('serving_generation'), expected.serving_generation)
    assert.equal(requested.searchParams.get('serving_publication'), expected.serving_publication)
    assert.equal(init.method, 'GET')
    assert.equal(init.cache, 'no-store')
    return Response.json(body)
  })
  const read = () => topicCall(articleListRoute, { base, expected, query: { limit: 1, offset: 1 } })
  assert.deepEqual(await read(), page)
  body = { ...page, data: { ...page.data, items: [{ ...article, revision_id: null }] } }
  await assert.rejects(read, hasError('invalid_response', 200))
})

test('the generation pair is sent on pinned GET and POST and a null publication is omitted', async context => {
  const v1 = { ...list, dataset: 'mock' as const }
  const v2 = { ...v1, serving_publication: `${v1.serving_generation}-${'a'.repeat(32)}` }
  assert.deepEqual(topicReference(v1), { serving_generation: v1.serving_generation })
  assert.equal(sameTopicSnapshot(v1, v2), false)
  assert.equal(sameTopicSnapshot(v2, { ...v2 }), true)

  context.mock.method(globalThis, 'fetch', async (url, init) => {
    const query = new URL(url).searchParams
    assert.equal(init.method, 'GET')
    assert.equal(query.get('serving_generation'), v2.serving_generation)
    assert.equal(query.get('serving_publication'), v2.serving_publication)
    assert.equal(query.get('offset'), '0')
    return Response.json(v2)
  })
  await topicCall(listRoute, { base, query: { offset: 0 }, expected: v2 })
  context.mock.restoreAll()

  context.mock.method(globalThis, 'fetch', async (_url, init) => {
    assert.deepEqual(JSON.parse(init.body), { query: '합성', serving_generation: v1.serving_generation })
    return Response.json(documentSearch)
  })
  await topicCall(searchRoute, { base, body: { query: '합성', serving_publication: v2.serving_publication }, expected: v1 })
})

test('a server preview marker accepts real responses and rejects mock fallback', async context => {
  const real = { ...list, dataset: 'real' as const,
    serving_publication: `${list.serving_generation}-${'a'.repeat(32)}` }
  const fetch = context.mock.method(globalThis, 'fetch', async () => Response.json(real))
  await assert.rejects(topicCall(listRoute, { base }), hasError('invalid_response', 200))

  Object.defineProperty(globalThis, 'document', { configurable: true, value: {
    querySelector: (selector: string) => selector === 'meta[name="nabi-topic-preview"][content="real"]' ? {} : null,
  } })
  try {
    assert.deepEqual(await topicCall(listRoute, { base, expected: real }), real)
    const [url] = fetch.mock.calls.at(-1)!.arguments
    assert.equal(new URL(url).searchParams.get('serving_publication'), real.serving_publication)
    context.mock.restoreAll()
    context.mock.method(globalThis, 'fetch', async () => Response.json(list))
    await assert.rejects(topicCall(listRoute, { base }), hasError('invalid_response', 200))
  } finally {
    Reflect.deleteProperty(globalThis, 'document')
  }
})

test('an operational real Topic marker does not enter isolated preview and requires query opt-in', async context => {
  const realMarker = 'meta[name="nabi-topic-dataset"][content="real"]'
  const queryMarker = 'meta[name="nabi-topic-query"][content="enabled"]'
  const markers = new Set([realMarker])
  Object.defineProperty(globalThis, 'document', { configurable: true, value: {
    querySelector: (selector: string) => markers.has(selector) ? {} : null,
  } })
  try {
    const real = { ...list, dataset: 'real' as const }
    context.mock.method(globalThis, 'fetch', async () => Response.json(real))
    assert.equal(realTopicPreview(), false)
    assert.equal(topicRuntimeDataset(), 'real')
    assert.deepEqual(await topicCall(listRoute, { base }), real)
    assert.equal(topicQueryEnabled(), false)
    markers.add(queryMarker)
    assert.equal(topicQueryEnabled(), true)
    markers.add('meta[name="nabi-topic-preview"][content="real"]')
    assert.equal(topicQueryEnabled(), false)
  } finally {
    Reflect.deleteProperty(globalThis, 'document')
  }
})

test('a same-generation replacement in a successful pinned response invalidates the snapshot', async context => {
  const expected = { ...list, dataset: 'mock' as const, serving_publication: `${list.serving_generation}-${'a'.repeat(32)}` }
  const replacement = { ...expected, serving_publication: `${list.serving_generation}-${'b'.repeat(32)}` }
  context.mock.method(globalThis, 'fetch', async () => Response.json(replacement))
  await assert.rejects(topicCall(listRoute, { base, expected }), hasError('topic_snapshot_changed', 409))
})

test('Topic runtime validation rejects malformed snapshots, feature arms, and search arms', async context => {
  const invalid: Array<[TopicRoute, unknown]> = [
    [listRoute, { ...list, serving_generation: 'A'.repeat(64) }],
    [listRoute, { ...list, serving_publication: undefined }],
    [listRoute, { ...list, serving_publication: `${'a'.repeat(64)}-${'a'.repeat(32)}` }],
    [listRoute, { ...list, analysis_as_of: '2026-12-08' }],
    [listRoute, { ...list, data: null }],
    [listRoute, { ...list, features: { industry: { state: 'ready' } } }],
    [listRoute, { ...list, features: { industry: { state: 'different' } } }],
    [searchRoute, { ...documentSearch, features: { search: { state: 'ready', generation: 'index-id' } } }],
    [searchRoute, { ...documentSearch, data: { ...documentSearch.data, target: 'topics' } }],
    [searchRoute, { ...documentSearch, data: { ...documentSearch.data, matches: [{ rank: 1, cosine_similarity: null }] } }],
  ]
  for (const [route, response] of invalid) {
    context.mock.method(globalThis, 'fetch', async () => Response.json(response))
    await assert.rejects(topicCall(route, { base, body: route === searchRoute ? { query: '합성' } : undefined }),
      hasError('invalid_response', 200))
    context.mock.restoreAll()
  }
})

test('the response Topic and semantic search target must match the requested subject', async context => {
  context.mock.method(globalThis, 'fetch', async () => Response.json(captures.detail.response.json))
  await assert.rejects(topicCall(detailRoute, { base, topicId: 'topic-other' }), hasError('invalid_response', 200))
  context.mock.restoreAll()

  context.mock.method(globalThis, 'fetch', async () => Response.json(documentSearch))
  await assert.rejects(topicCall(searchRoute, { base, body: { query: '합성', target: 'topics' } }), hasError('invalid_response', 200))
})

test('Topic identifiers use one encoded path segment and reserved search is exclusively POST', async context => {
  const expected = { ...captures.detail.response.json, data: { ...captures.detail.response.json.data, topic_id: 'topic 가나다' } }
  const fetch = context.mock.method(globalThis, 'fetch', async url => {
    assert.equal(url, `${base}/api/v1/topics/topic%20%EA%B0%80%EB%82%98%EB%8B%A4`)
    return Response.json(expected)
  })
  for (const id of ['', '.', '..', 'topic/x', 'topic\\x', 'search', 'a'.repeat(129)]) {
    await assert.rejects(topicCall(detailRoute, { base, topicId: id }), hasError('invalid_topic_id', 422))
  }
  assert.equal(fetch.mock.callCount(), 0)
  assert.deepEqual(await topicCall(detailRoute, { base, topicId: expected.data.topic_id }), expected)
})

test('cancellation is preserved and Topic service errors stay distinct', async context => {
  const controller = new AbortController()
  const reason = new DOMException('Replaced by a different request', 'AbortError')
  context.mock.method(globalThis, 'fetch', async (_url, init) => {
    controller.abort(reason)
    init.signal.throwIfAborted()
  })
  await assert.rejects(topicCall(detailRoute, { base, topicId, signal: controller.signal }), error => error === reason)
  context.mock.restoreAll()

  context.mock.method(globalThis, 'fetch', async () => Response.json({ error: { code: 'industry_not_ready' } }, { status: 503 }))
  await assert.rejects(topicCall('/api/v1/topics/{topic_id}/industries', { base, topicId }), hasError('industry_not_ready', 503))
})
