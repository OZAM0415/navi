import assert from 'node:assert/strict'
import { PassThrough, Readable } from 'node:stream'
import test from 'node:test'
import { createApiProxy } from '../api-proxy.mjs'

const proxy = createApiProxy('http://127.0.0.1:18092')

async function request(path: string, method = 'GET', chunks: Buffer[] = [], headers = {}, handle = proxy) {
  const input = Object.assign(Readable.from(chunks), { url: path, method, headers })
  const output = new PassThrough()
  const result = { status: 0, headers: {}, data: '' }
  Object.assign(output, {
    setHeader() {},
    writeHead(status: number, headers: object) { Object.assign(result, { status, headers }) },
  })
  output.on('data', data => { result.data += data.toString() })
  const handled = await handle(input, output)
  return { ...result, handled }
}

test('the shared Web proxy passes the Topic routes by their exact method', async context => {
  const fetch = context.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(url.origin, 'http://127.0.0.1:18092')
    return Response.json({ path: `${url.pathname}${url.search}`, method: init.method, body: init.body?.toString() },
      { status: 409, headers: { 'X-NABI-Serving-Generation': 'event-generation' } })
  })
  const urls = ['/api/v1/topics?offset=0', '/api/v1/topics/topic-a', '/api/v1/topics/topic-a/timeline',
    '/api/v1/topics/topic-a/documents', '/api/v1/topics/topic-a/events', '/api/v1/topics/topic-a/industries',
    '/api/v1/topics/search', '/api/v1/topics/candidates?limit=20', '/api/v1/topics/documents?limit=20']
  for (const path of urls) {
    const method = path.endsWith('/search') ? 'POST' : 'GET'
    const body = method === 'POST' ? '{"query":"합성","target":"topics"}' : undefined
    const result = await request(path, method, body === undefined ? [] : [Buffer.from(body)])
    assert.equal(result.handled, true)
    assert.equal(result.status, 409)
    assert.equal(result.headers['Cache-Control'], 'no-store')
    assert.equal(result.headers['Content-Type'], 'application/json')
    assert.equal(result.headers['X-NABI-Serving-Generation'], 'event-generation')
    assert.deepEqual(JSON.parse(result.data), { path, method, ...(body ? { body } : {}) })
  }
  assert.equal(fetch.mock.callCount(), urls.length)
})

test('the static article route is GET-only and is not a Topic identifier', async context => {
  const fetch = context.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(url.pathname, '/api/v1/topics/documents')
    assert.equal(init.method, 'GET')
    return Response.json({})
  })
  const isolated = createApiProxy('http://127.0.0.1:18092', { topicOnly: true })
  assert.equal((await request('/api/v1/topics/documents?limit=20', 'GET', [], {}, isolated)).status, 200)
  assert.equal((await request('/api/v1/topics/documents', 'POST')).status, 405)
  assert.equal((await request('/api/v1/topics/documents/timeline')).status, 404)
  assert.equal(fetch.mock.callCount(), 1)
})

test('the v2 list and detail are read-only and stay out of isolated v1 preview', async context => {
  const route = '/api/v2/topics'
  const topic = `${route}/topic-v2-${'a'.repeat(64)}`
  const forward = context.mock.method(globalThis, 'fetch', async () => Response.json({ dataset: 'real' }))
  assert.equal((await request(route)).status, 200)
  assert.equal((await request(topic)).status, 200)
  assert.equal((await request(topic, 'POST')).status, 405)
  assert.equal((await request(`${topic}/industries`)).status, 404)
  const preview = createApiProxy('http://127.0.0.1:18092', { topicOnly: true })
  assert.equal((await request(route, 'GET', [], {}, preview)).status, 404)
  assert.equal(forward.mock.callCount(), 2)
})

test('the shared Web proxy isolates unsupported Topic and API routes from upstream and SPA routing', async context => {
  const fetch = context.mock.method(globalThis, 'fetch', async () => assert.fail('Route must be rejected before upstream'))
  for (const [path, method, status, code] of [
    ['/api/v1/topics/search', 'GET', 405, 'method_not_allowed'],
    ['/api/v1/topics/candidates', 'POST', 405, 'method_not_allowed'],
    ['/api/v1/topics/candidates/documents', 'GET', 404, 'not_found'],
    ['/api/v1/topics/%63andidates', 'GET', 404, 'not_found'],
    ['/api/v1/topics/topic-a', 'POST', 405, 'method_not_allowed'],
    ['/api/v1/topics', 'HEAD', 405, 'method_not_allowed'],
    ['/api/v1/topics/topic-a/unknown', 'GET', 404, 'not_found'],
    ['/api/v1/topics/topic-a/documents/', 'GET', 404, 'not_found'],
    ['/api/v1/topics/topic-a%2Fb', 'GET', 404, 'not_found'],
    ['/api/v1/topics/topic-a/../search', 'POST', 404, 'not_found'],
    ['/api/v1/topic', 'GET', 404, 'not_found'],
    ['/api/v1/ask', 'POST', 404, 'not_found'],
  ] as const) {
    const result = await request(path, method)
    assert.equal(result.handled, true, path)
    assert.equal(result.status, status, path)
    assert.deepEqual(JSON.parse(result.data), { error: { code } }, path)
    assert.equal(result.headers['Cache-Control'], 'no-store', path)
  }
  assert.equal((await request('/topics/topic-a')).handled, false)
  assert.equal(fetch.mock.callCount(), 0)
})

test('operations status is a no-store GET and isolated preview rejects the route', async context => {
  const fetch = context.mock.method(globalThis, 'fetch', async url => {
    assert.equal(url.pathname, '/api/v1/operations/status')
    return Response.json({ dataset: 'real' })
  })
  const route = '/api/v1/operations/status'
  const response = await request(route)
  assert.equal(response.status, 200)
  assert.equal(response.headers['Cache-Control'], 'no-store')
  assert.equal((await request(route, 'POST')).status, 405)
  const isolated = createApiProxy('http://127.0.0.1:18092', { topicOnly: true })
  assert.equal((await request(route, 'GET', [], {}, isolated)).status, 404)
  assert.equal(fetch.mock.callCount(), 1)
})

test('Topic and Event search share the 32 KiB body limit, including streamed input', async context => {
  const fetch = context.mock.method(globalThis, 'fetch', async (_url, init) => {
    assert.equal(init.headers['Content-Type'], 'application/json')
    assert.equal(init.body.length, 32 * 1024)
    return Response.json({ accepted: true })
  })
  for (const path of ['/api/v1/topics/search', '/api/v1/search']) {
    assert.equal((await request(path, 'POST', [Buffer.alloc(32 * 1024)])).status, 200)
    const chunked = await request(path, 'POST', [Buffer.alloc(32 * 1024), Buffer.alloc(1)])
    const declared = await request(path, 'POST', [], { 'content-length': String(32 * 1024 + 1) })
    for (const result of [chunked, declared]) {
      assert.equal(result.status, 413)
      assert.deepEqual(JSON.parse(result.data), { error: { code: 'search_body_too_large' } })
    }
  }
  assert.equal(fetch.mock.callCount(), 2)
})
