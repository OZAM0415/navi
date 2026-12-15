import assert from 'node:assert/strict'

const detail = '[data-testid="topic-detail"]'
const industry = '[data-testid="topic-industries"]'
const canvas = '[data-testid="topic-industry-graph"]'
const metadata = '[data-testid="topic-metadata"]'
const graphNode = '.topic-graph-node'
const anchor = `${canvas} ${graphNode}.anchor`
const fullscreen = '.topic-graph-dialog[open]'
const fullscreenToggle = '.topic-graph-fullscreen'
const pending = '[data-testid="topic-industry-pending"]'
const evidence = '[data-testid="topic-industry-evidence"]'
const mapping = '[data-testid="topic-industry-mapping"]'
const settlePaint = 'new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))'

function holdGraphResponses() {
  const upstream = window.fetch.bind(window)
  window.graphProbe = []
  window.fetch = (input, init) => {
    const url = new URL(input, location.href)
    if (!/^\/api\/v1\/topics\/[^/]+\/industries$/.test(url.pathname)) return upstream(input, init)
    return new Promise(resolve => {
      window.graphProbe.push({
        params: Object.fromEntries(url.searchParams), signal: init.signal,
        complete: (payload, status = 200) => resolve(Response.json(payload, { status })),
      })
    })
  }
}

async function enterGraph(context) {
  const { fixture, evaluate, navigate, check, element, exists, button, click } = context
  await navigate(`/topics/${encodeURIComponent(fixture.topic)}`)
  await check('P2-02 Topic 상세 준비', exists('[data-testid="topic-timeline"] canvas'))
  await click(button('산업 관계', detail))
  await check('P2-02 공식 1홉 그래프 준비', `${element(anchor)}?.dataset.code === 'A'`)
  await evaluate(`(${setControl})(${JSON.stringify(industry)}, '중심 산업', 'C01')`)
  await evaluate(`(${setControl})(${JSON.stringify(industry)}, '거래 방향', 'supply')`)
  await check('P2-02 1홉 중심 C01과 공급 방향', `${element(anchor)}?.dataset.code === 'C01'`)
  await click(element(`${industry} ${fullscreenToggle}`))
  await check('P2-02 전체 화면 그래프와 닫기 제어 초점', `${exists(fullscreen)} && document.activeElement.classList.contains('topic-graph-fullscreen')`)
  await evaluate(`window.originalGraphDialog = ${element(fullscreen)}`)
}

function setControl(root, label, value) {
  const input = [...document.querySelectorAll(`${root} label`)].find(el => el.firstChild.textContent.trim() === label)?.querySelector('select')
  if (!input || ![...input.options].some(option => option.value === value)) throw new Error(`Unknown graph option: ${label} ${value}`)
  input.value = value
  input.dispatchEvent(new Event('change', { bubbles: true }))
}

function graphState(element, code, hop) {
  return `(() => {
    const dialog = ${element(fullscreen)};
    if (dialog !== window.originalGraphDialog) return false;
    const direction = [...dialog.querySelectorAll('label')].find(el => el.firstChild.textContent.trim() === '거래 방향')?.querySelector('select');
    return dialog.querySelector(${JSON.stringify(canvas)})?.dataset.hops === ${JSON.stringify(String(hop))}
      && dialog.querySelector(${JSON.stringify(anchor)})?.dataset.code === ${JSON.stringify(code)} && direction?.value === 'supply';
  })()`
}

async function actual(context) {
  const { fixture, evaluate, check, element, exists, button, click, key, apiRequests, screenshot, refParts } = context
  await enterGraph(context)
  const start = apiRequests().length
  for (const hop of [2, 1]) {
    await click(button(`${hop}홉`, fullscreen))
    await check(`P2-02 실제 ${hop}홉 전환에도 같은 대화상자·중심·방향 유지`, graphState(element, 'C01', hop))
    assert.equal(await evaluate("document.activeElement?.closest('.topic-graph-hops') !== null"), true, 'Changing hop must keep focus inside graph controls')
  }
  const graphReads = apiRequests().slice(start).filter(request => new URL(request.url).pathname.endsWith('/industries'))
  assert.deepEqual(graphReads.map(request => new URL(request.url).searchParams.get('max_hops')), ['2', '1'])
  for (const request of graphReads) {
    const params = new URL(request.url).searchParams
    const ref = refParts(fixture.first)
    assert.equal(params.get('serving_generation'), ref.serving_generation)
    assert.equal(params.get('serving_publication'), ref.serving_publication ?? null)
    assert.equal(request.status, 200)
  }
  await screenshot('topic-p2-02-fullscreen-center', 1440, 1000, false, `${fullscreen} .demo-banner`)
  await key('Escape', 'Escape', 27)
  await check('P2-02 Escape 종료 뒤 전체 화면 버튼으로 초점 복귀와 중심 유지',
    `!${exists(fullscreen)} && document.activeElement.matches(${JSON.stringify(`${industry} ${fullscreenToggle}`)}) && ${element(anchor)}?.dataset.code === 'C01'`)
}

function graphResponse(base, names, omitC01 = false) {
  const envelope = structuredClone(base)
  const graph = envelope.data
  if (omitC01) {
    graph.nodes = graph.nodes.filter(node => node.id !== 'C01')
    graph.mappings = graph.mappings.filter(mapping => mapping.industry_code !== 'C01')
    graph.status.mapped_count = graph.mappings.length
    graph.edges = graph.edges.filter(edge => edge.source !== 'C01' && edge.target !== 'C01')
    const edges = new Set(graph.edges.map(edge => edge.id))
    graph.paths = graph.paths.filter(path => path.edge_ids.every(edgeId => edges.has(edgeId)))
    graph.truncated = true
  }
  for (const node of graph.nodes) if (Object.hasOwn(names, node.id)) node.industry_name = names[node.id]
  for (const mapped of graph.mappings) if (Object.hasOwn(names, mapped.industry_code)) mapped.industry_name = names[mapped.industry_code]
  return envelope
}

async function controlled(context) {
  const { origin, fixture, evaluate, check, element, exists, contains, button, click, json, refParts, pass } = context
  const path = `/api/v1/topics/${encodeURIComponent(fixture.topic)}/industries`
  const pinned = refParts(fixture.first)
  const read = hop => json(origin, `${path}?${new URLSearchParams({ ...pinned, max_hops: hop, node_limit: 100, edge_limit: 500, path_limit: 500 })}`)
  const first = await read(1)
  const second = await read(2)
  await enterGraph(context)
  await evaluate(`(${holdGraphResponses})()`)

  async function begin(hop, index, root = fullscreen) {
    const control = button(`${hop}홉`, root)
    if (index === 0) {
      // A focused result can disappear without the initiating hop button taking pointer focus.
      await evaluate(`${element(`${fullscreen} ${anchor}`)}.focus(); ${control}.click()`)
    } else await click(control)
    await check(`P2-02 제어 ${hop}홉 요청 ${index + 1} 보류`, `window.graphProbe.length === ${index + 1}`)
    const request = await evaluate(`window.graphProbe[${index}].params`)
    assert.equal(request.max_hops, String(hop))
    assert.equal(request.serving_generation, pinned.serving_generation)
    assert.equal(request.serving_publication, pinned.serving_publication)
  }
  async function complete(index, payload, status = 200) {
    await evaluate(`window.graphProbe[${index}].complete(${JSON.stringify(payload)}, ${status})`)
  }
  const noGraphEvidence = `!${exists(graphNode)} && !${exists(evidence)} && !${exists(mapping)}`
  const retainedDialog = `${element(fullscreen)} === window.originalGraphDialog`

  await begin(2, 0)
  await check('P2-02 보류 중 대화상자 유지, 이전 노드·근거 제거, 사라진 노드의 초점 이동',
    `${retainedDialog} && ${exists(pending)} && ${noGraphEvidence} && document.activeElement === ${button('2홉', fullscreen)}`)
  await begin(1, 1)
  assert.equal(await evaluate('window.graphProbe[0].signal.aborted'), true)
  await complete(1, graphResponse(first, { C01: 'Synthetic newest graph' }))
  await check('P2-02 최신 1홉 응답의 센터와 근거만 표시', `${graphState(element, 'C01', 1)} && ${contains(fullscreen, 'Synthetic newest graph')}`)
  await complete(0, graphResponse(second, { C01: 'Synthetic obsolete graph' }))
  await evaluate(settlePaint)
  assert.equal(await evaluate(`${graphState(element, 'C01', 1)} && !${contains(fullscreen, 'Synthetic obsolete graph')}`), true)
  pass('P2-02 뒤늦은 취소 응답 뒤에도 최신 1홉·근거 유지')

  await begin(2, 2)
  await complete(2, graphResponse(second, {}, true))
  const fallback = '[data-testid="topic-industry-center-fallback"][role="status"]'
  await check('P2-02 현재 응답에 없는 중심을 현재 노드로 교체하고 안내',
    `${graphState(element, 'A', 2)} && ${contains(fallback, 'C01')} && !${exists(`${canvas} [data-code="C01"]`)}`)

  await begin(1, 3)
  await complete(3, { error: { code: 'industry_not_ready' } }, 503)
  await check('P2-02 산업 503은 Topic 게시 정보와 그래프 제어를 유지하고 근거 폐기',
    `${retainedDialog} && ${exists(metadata)} && ${contains(fullscreen, '산업 분석이 아직 준비되지 않았습니다')} && ${noGraphEvidence}`)

  await begin(2, 4)
  await complete(4, { error: { code: 'topic_snapshot_changed' } }, 409)
  await check('P2-02 게시물 409는 이전 대화상자를 닫고 새 묶음의 첫 홉 재조회',
    `!${exists(fullscreen)} && ${noGraphEvidence} && ${exists('[data-testid="topic-snapshot-changed"]')} && window.graphProbe[5]?.params.max_hops === '1'`)
  assert.equal(await evaluate('window.graphProbe.length'), 6)
  await complete(5, first)
  await check('P2-02 409 복구 후 새 1홉 그래프 표시', `${exists(metadata)} && ${element(anchor)}?.dataset.code === 'A'`)

  await begin(2, 6, industry)
  await complete(6, { error: { code: 'topic_serving_not_ready' } }, 503)
  await check('P2-02 공통 503은 게시 정보와 그래프 모두 폐기', `!${exists(metadata)} && !${exists(fullscreen)} && ${noGraphEvidence}`)
}

export async function run(context) {
  await actual(context)
  await controlled(context)
}
