import { readFile } from 'node:fs/promises'
import assert from 'node:assert/strict'
import test from 'node:test'
import spec from '../../contracts/api/openapi.v1.json' with { type: 'json' }
import { accepts, ApiError, call, requestUrl } from '../src/api.ts'
import { externalLink, number, score } from '../src/format.ts'
import type { Generation } from '../src/generated/api.ts'

const load = async (name: string) => JSON.parse(await readFile(new URL(`../../contracts/api/examples/${name}.json`, import.meta.url), 'utf8'))

await test('every checked-in HTTP example conforms to its OpenAPI response', async () => {
  const fixtures = {
    trends: spec.paths['/api/v1/trends'].get,
    timeline: spec.paths['/api/v1/events/{event_id}/timeline'].get,
    industries: spec.paths['/api/v1/events/{event_id}/industries'].get,
    search: spec.paths['/api/v1/search'].post,
  }
  for (const [name, operation] of Object.entries(fixtures)) {
    const body = await load(name)
    const schema = operation.responses['200'].content['application/json'].schema
    assert.ok(accepts(schema, body), name)
    assert.equal(accepts(schema, { ...body, serving_generation: 42 }), false)
  }
})

await test('the client rejects a response from a different generation and preserves Backend search errors', async context => {
  const example = await load('search')
  const expected = { ...example, serving_generation: 'different' } as Generation
  context.mock.method(globalThis, 'fetch', async () => Response.json(example))
  await assert.rejects(call('/api/v1/search', { expected, body: { query: '합성' }, base: 'http://127.0.0.1' }),
    (err: unknown) => err instanceof ApiError && err.code === 'generation_changed')
  context.mock.restoreAll()
  context.mock.method(globalThis, 'fetch', async () => Response.json({ error: { code: 'semantic_embedding_unavailable' } }, { status: 503 }))
  await assert.rejects(call('/api/v1/search', { body: { query: '합성' }, base: 'http://127.0.0.1' }),
    (err: unknown) => err instanceof ApiError && err.code === 'semantic_embedding_unavailable' && err.status === 503)
})

test('URL and presentation preserve missing versus observed zero', () => {
  assert.throws(() => requestUrl('', '/api/v1/events/{event_id}', { event_id: '..' }), ApiError)
  assert.equal(requestUrl('', '/api/v1/events', {}, { limit: 12, offset: 0 }), '/api/v1/events?limit=12&offset=0')
  assert.equal(score(null), '—')
  assert.equal(score(0), '0.0')
  assert.equal(number(-42), '-42')
  assert.equal(externalLink('javascript:alert(0)'), undefined)
})
