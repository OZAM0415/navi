import assert from 'node:assert/strict'
import { once } from 'node:events'
import { createInterface } from 'node:readline'

const detail = '[data-testid="topic-detail"]'
const industry = '[data-testid="topic-industries"]'
const graph = '[data-testid="topic-industry-graph"]'
const stale = `${detail} [data-testid="topic-stale"]`

async function awaitFallback() {
  const input = createInterface({ input: process.stdin, crlfDelay: Infinity })
  try {
    const reply = once(input, 'line', { signal: AbortSignal.timeout(15_000) })
    console.log('STALE_HTTP_ANCHOR_READY')
    assert.deepEqual(await reply, ['proceed'], 'Expected the Python fixture to confirm the fallback')
  } finally {
    input.close()
    process.stdin.pause()
  }
}

export async function run(context) {
  const { fixture, navigate, check, element, exists, evaluate, button, click, refParts, apiRequests, responseJson, pass } = context
  const topic = encodeURIComponent(fixture.topic)
  const detailPath = `/api/v1/topics/${topic}`
  const industryPath = `${detailPath}/industries`
  const sameRef = refParts(fixture.first)
  assert.ok(sameRef.serving_publication, 'The fallback scenario requires an exact v2 publication')

  await navigate(`/topics/${topic}`)
  await check('실제 합성 상세의 시계열과 정상 게시물 표시', `${exists('[data-testid="topic-timeline"] canvas')} && !${exists(stale)}`)
  const anchor = apiRequests().find(request => new URL(request.url).pathname === detailPath)
  assert.equal(anchor?.status, 200)
  const baseline = await responseJson(anchor)
  assert.deepEqual(refParts(baseline), sameRef)
  assert.equal(baseline.stale, false)

  await click(button('산업 관계', detail))
  await check('산업 1홉과 기존 중심 산업 표시', `${exists(`${graph}[data-hops="1"] .anchor[data-code="A"]`)} && !${exists(stale)}`)
  const initialRead = apiRequests().find(request => new URL(request.url).pathname === industryPath)
  assert.equal(initialRead?.status, 200)
  const firstGraph = await responseJson(initialRead)
  assert.equal(firstGraph.stale, false)
  assert.deepEqual(refParts(firstGraph), sameRef)

  const beforeFallback = apiRequests().length
  await awaitFallback()
  await click(button('2홉', industry))
  await check('같은 게시물 fallback에서 2홉 그래프와 기존 중심 표시',
    `${exists(`${graph}[data-hops="2"] .anchor[data-code="A"]`)} && ${exists(`${graph} [data-code="C05"][data-hop="2"]`)}`)

  const subsequent = apiRequests().slice(beforeFallback)
  assert.deepEqual(subsequent.map(request => [request.method, new URL(request.url).pathname, request.status]),
    [['GET', industryPath, 200]], 'The graph should render after one pinned industry GET without a 409 or anchor refresh')
  const fetched = subsequent[0]
  const params = new URL(fetched.url).searchParams
  assert.equal(params.get('max_hops'), '2')
  for (const [key, value] of Object.entries(sameRef)) assert.equal(params.get(key), value)
  assert.equal(fetched.cacheControl, 'no-store')
  const fellBack = await responseJson(fetched)
  assert.equal(fellBack.stale, true)
  assert.deepEqual(refParts(fellBack), sameRef)
  assert.equal(fellBack.topic_gold_generation, baseline.topic_gold_generation)
  pass('409 또는 상세 재조회 없이 실제 2홉 HTTP 200과 동일 논리·물리 게시물의 stale 응답 확인')

  assert.equal(await evaluate(`Boolean(${element(stale)}?.getClientRects().length)`), true,
    'The visible graph must show the stale warning immediately, before another anchor GET')
  pass('같은 게시물의 산업 응답 직후 stale 경고 표시')
}
