import assert from 'node:assert/strict'
import { readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'

const [origin, directory, phase] = process.argv.slice(2)
const read = async name => JSON.parse(await readFile(join(directory, name), 'utf8'))
const get = (path, init) => fetch(origin + path, { signal: AbortSignal.timeout(3500), ...init })
const prior = phase === 'one' ? null : await read('one-http.json')
const query = { method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ query: (await read('experiment.json')).title, target: 'documents', top_k: 10, sources: ['mock'] }) }

if (phase === 'backend-down') {
  const web = await get('/healthz')
  const response = await get('/api/v1/events')
  assert.ok(web.ok)
  assert.equal(response.status, 503)
  console.log(JSON.stringify({ fault: phase, frontend_health: web.status, api: response.status }))
} else if (phase === 'ai-down') {
  const response = await get('/api/v1/search', query)
  const normal = await get('/api/v1/events')
  assert.equal(response.status, 503)
  assert.equal((await response.json()).error.code, 'semantic_embedding_unavailable')
  assert.equal(normal.headers.get('x-nabi-serving-generation'), prior.serving_generation)
  console.log(JSON.stringify({ fault: phase, search: response.status, events: normal.status }))
} else {
  const first = phase === 'one' || phase === 'old'
  const lineagePhase = first ? 'one' : phase === 'restarted' ? 'restart' : 'two'
  let lineageText
  try { lineageText = await readFile(join(directory, `${lineagePhase}-lineage.log`), 'utf8') }
  catch (error) {
    if (phase !== 'restarted' || error.code !== 'ENOENT') throw error
    lineageText = await readFile(join(directory, 'two-lineage.log'), 'utf8')
  }
  const lineage = JSON.parse(lineageText.trim().split('\n').find(line => line.startsWith('{"documents"')))
  const expected = phase === 'old' ? prior : phase === 'restarted' ? await read('two-http.json') : null
  let active
  for (let attempt = 0; attempt < 30; attempt++) {
    const state = (await get('/ready').then(response => response.json())).active
    if (state?.catalog_generation === lineage.catalog_generation) { active = state; break }
    await delay(1000)
  }
  assert.ok(active, 'Backend did not activate the expected event catalog')
  if (expected) assert.deepEqual(active, expected.active)
  if (phase === 'two') {
    for (const key of ['silver_snapshot', 'catalog_generation', 'gold_generation', 'industry_generation', 'search_generation', 'serving_generation']) {
      assert.notEqual(active[key], prior.active[key], key)
    }
    assert.equal(lineage.event_id, prior.event_id)
    assert.equal(lineage.revisions.length, 4)
    assert.equal(lineage.lineage, 5)
    const history = lineage.revisions.filter(row => row.source_record_id === 'mvp-b')
    assert.equal(history.length, 2)
    assert.equal(history[0].doc_id, history[1].doc_id)
    assert.notEqual(history[0].revision_id, history[1].revision_id)
  }
  async function checked(path, init) {
    const response = await get(path, init)
    assert.equal(response.status, 200, path)
    assert.equal(response.headers.get('x-nabi-serving-generation'), active.serving_generation)
    const body = await response.json()
    assert.equal(body.dataset, 'mock')
    return body.data
  }
  const event = `/api/v1/events/${lineage.event_id}`
  const [detail, docs, timeline, industry, search, sources] = await Promise.all([
    checked(event), checked(event + '/documents'), checked(event + '/timeline'),
    checked(event + '/industries?max_hops=1&node_limit=33&edge_limit=132&path_limit=132'), checked('/api/v1/search', query), checked('/api/v1/sources'),
  ])
  const keys = rows => rows.map(row => [row.doc_id, row.revision_id].join('/')).sort()
  assert.equal(detail.document_count, first ? 2 : 3)
  assert.deepEqual(keys(docs.items), keys(lineage.documents))
  assert.deepEqual(keys(search.matches.map(row => row.document)), keys(lineage.documents))
  assert.ok(docs.items.every(row => row.bronze_sha256.length === 64 && row.source === 'mock' && row.source_record_id.startsWith('mvp-')))
  const edge = industry.edges.find(row => row.cell === 'E7')
  assert.deepEqual([edge.supplier_code, edge.using_code, edge.amount_million_krw], ['A', 'C01', 38_265_702])
  assert.ok(timeline.items.some(row => row.document_count === (first ? 1 : 2) && row.volume_score != null))
  assert.ok(timeline.items.every(row => row.trend_score === null), 'Single-source diversity is unavailable')
  assert.ok(sources.some(row => row.source === 'mock' && row.collection_state === 'synthetic'))
  const evidence = { active, event_id: lineage.event_id, serving_generation: active.serving_generation,
    documents: docs.items, timeline: timeline.items, edge, search: search.matches }
  await writeFile(join(directory, `${phase}-http.json`), JSON.stringify(evidence, null, 2) + '\n')
  console.log(JSON.stringify({ phase, event_id: lineage.event_id, documents: docs.total, serving_generation: active.serving_generation }))
}
