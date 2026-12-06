import assert from 'node:assert/strict'
import { mkdir, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'

const [origin = 'http://127.0.0.1:18093', folder = '.data/frontend-screenshots', mode = 'normal'] = process.argv.slice(2)
const debug = process.env.NABI_CHROME_DEBUG_URL || 'http://127.0.0.1:9225'
await mkdir(folder, { recursive: true })
const tab = await fetch(`${debug}/json/new?about:blank`, { method: 'PUT' }).then(response => response.json())
const socket = new WebSocket(tab.webSocketDebuggerUrl)
await new Promise((done, fail) => { socket.addEventListener('open', done, { once: true }); socket.addEventListener('error', fail, { once: true }) })
const pending = new Map()
const browserErrors = []
let id = 0
socket.addEventListener('message', packet => {
  const msg = JSON.parse(packet.data)
  if (msg.method === 'Runtime.exceptionThrown') browserErrors.push(msg.params.exceptionDetails.text)
  if (!pending.has(msg.id)) return
  const { done, fail } = pending.get(msg.id)
  pending.delete(msg.id)
  msg.error ? fail(new Error(msg.error.message)) : done(msg.result)
})

function send(method, params = {}) {
  return new Promise((done, fail) => {
    pending.set(++id, { done, fail })
    socket.send(JSON.stringify({ id, method, params }))
  })
}
async function execute(expression) {
  const result = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text)
  return result.result.value
}
async function check(description, expression) {
  const deadline = Date.now() + 12_000
  while (Date.now() < deadline) {
    if (await execute(expression)) { console.log(`PASS ${description}`); return }
    await delay(75)
  }
  throw new Error(`${description}\n${await execute('document.body.innerText.slice(0, 1300)')}`)
}
async function navigate(path) {
  await send('Page.navigate', { url: `${origin}${path}` })
  await check(`주소 ${path}`, `window.location.pathname === ${JSON.stringify(path.split('?')[0])}`)
}
async function click(selector) {
  assert.equal(await execute(`Boolean(document.querySelector(${JSON.stringify(selector)})?.click() ?? document.querySelector(${JSON.stringify(selector)}))`), true, selector)
}
async function screenshot(name, width, height) {
  await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false })
  await delay(320)
  await check(`${name} ${width}×${height} 가로 오버플로 없음`, `innerWidth === ${width} && document.documentElement.scrollWidth <= innerWidth`)
  const png = await send('Page.captureScreenshot', { fromSurface: true, format: 'png' })
  await writeFile(resolve(folder, `${name}.png`), Buffer.from(png.data, 'base64'))
}

async function choose(label, value) {
  assert.equal(await execute(`(() => {const l = [...document.querySelectorAll('label')].find(el => el.textContent.trim().startsWith(${JSON.stringify(label)}) && el.querySelector('select')); const el = l?.querySelector('select'); if (!el) return false; el.value = ${JSON.stringify(value)}; el.dispatchEvent(new Event('change',{bubbles:true})); return true})()`), true, label)
}

async function submitSearch() {
  await execute(`(() => {const field = document.querySelector('.search-input input'); field.value='합성 정책'; field.dispatchEvent(new Event('input',{bubbles:true})); document.querySelector('.search-form').requestSubmit()})()`)
}

await send('Page.enable')
await send('Runtime.enable')
try {
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  if (mode === 'backend-down') {
    await navigate('/')
    await check('Backend 장애 표시', "document.querySelector('main')?.innerText.includes('분석 서버에 연결하지 못했습니다')")
    await screenshot('backend-unavailable', 1440, 1000)
  } else if (mode === 'ai-down') {
    await navigate('/search')
    await check('AI 장애 중에도 분석 세대 표시', "document.querySelector('.demo-banner')")
    await submitSearch()
    await check('검색 503 표시', "document.querySelector('main')?.innerText.includes('AI 추론 서비스에 연결하지 못해')")
    await screenshot('ai-unavailable', 1440, 1000)
    await click('a[href="/events"]')
    await check('검색 장애 중 사건 조회', '!!document.querySelector(".event-link")')
  } else if (mode === 'no-demo') {
    await navigate('/')
    await check('운영 빌드의 합성 데이터 차단', "document.querySelector('main')?.innerText.includes('게시된 실제 분석 데이터가 없습니다') && !document.querySelector('.demo-banner')")
    await screenshot('production-no-demo', 1440, 1000)
  } else if (mode === 'graph-sparse') {
    const events = await fetch(`${origin}/api/v1/events?limit=1`).then(response => response.json())
    const event = events.data.items[0].event_id
    // This tab uses a sparse synthetic topology to exercise edges that dense official data may hide.
    await send('Page.addScriptToEvaluateOnNewDocument', { source: `{
      const real = window.fetch.bind(window);
      window.fetch = async (input, init) => {
        const url = new URL(input, location.href), response = await real(input, init);
        if (!url.pathname.endsWith('/industries') || !url.searchParams.has('max_hops') || !response.ok) return response;
        const body = await response.json(), graph = body.data, template = graph.edges[0];
        const ids = ['A', 'C01', 'C02', 'C03'];
        const edge = (source, target, cell, amount) => ({ ...template, id: cell, cell, source, target,
          supplier_code: source, using_code: target, amount_million_krw: amount });
        const [ab, ba, bc, aa] = [edge('A', 'C01', 'Z91', -17), edge('C01', 'A', 'Z92', 40),
          edge('C01', 'C02', 'Z93', 70), edge('A', 'A', 'Z94', 5)];
        graph.nodes = graph.nodes.filter(node => ids.includes(node.id) && (graph.max_hops === 2 || node.id !== 'C02'));
        graph.nodes.forEach(node => { node.is_mapped = node.id === 'A'; });
        graph.mappings = graph.mappings.filter(mapping => mapping.industry_code === 'A');
        graph.edges = graph.max_hops === 2 ? [ab, ba, bc, aa] : [ab, ba, aa];
        graph.paths = graph.max_hops === 2 ? [{ ...graph.paths[0], route_id: 'synthetic-2-hop', anchor_industry_code: 'A',
          direction: 'supply_downstream', hop_count: 2, path_codes: ['A', 'C01', 'C02'], links: [ab, bc] }] : [];
        graph.total_nodes = 5; graph.total_edges = 8; graph.total_paths = 4; graph.truncated = true;
        return Response.json(body, { headers: response.headers });
      }
    }` })
    await navigate(`/industry?event=${event}`)
    await check('단일 중심 산업과 복수 역할, 1홉 기본', "document.querySelector('.demo-banner') && document.querySelectorAll('.industry-node').length === 2 && document.querySelector('.industry-node.both') && !document.querySelector('.graph-center')")
    await check('음수 간선과 순환 거래 유지', "document.querySelector('.graph-trade.is-negative')?.getAttribute('marker-end') && document.querySelectorAll('.graph-trade').length === 3")
    await execute("document.querySelector('.graph-trade.is-negative').dispatchEvent(new MouseEvent('click', { bubbles: true }))")
    await check('간선 클릭 시 음수 금액과 원본 셀 표시', "document.querySelector('.graph-detail').innerText.includes('-17 백만원') && document.querySelector('.graph-detail').innerText.includes('Z91')")
    await click('.graph-hops button:nth-child(2)')
    await check('2홉 외곽 노드와 간접 선 표시', `document.querySelector('.industry-node[data-hop="2"][data-code="C02"]') && document.querySelector('.graph-trade.is-indirect')`)
    await check('응답에서 생략된 수 표시', "document.querySelector('.graph-footer').innerText.includes('응답에서 산업 1개, 간선 4개')")
    await choose('거래 방향', 'supply')
    await check('공급만 표시하면 사용 경로 제외', `!document.querySelector('.industry-node[data-code="C02"]') && !document.querySelector('.graph-trade.is-negative')`)
    await choose('거래 방향', 'use')
    await check('사용만 표시하면 게시된 2홉 경로 복원', `document.querySelector('.industry-node[data-code="C02"]') && document.querySelector('.graph-trade.is-negative')`)
    await choose('거래 방향', 'both')
    await screenshot('industry-graph-sparse-demo-2hop', 1440, 1000)
  } else if (mode === 'restarted') {
    const data = await fetch(`${origin}/api/v1/events?limit=1`).then(response => response.json())
    const event = data.data.items[0].event_id
    await navigate(`/events/${event}`)
    await check('컨테이너 재시작 뒤 심층 링크, 기존 Serving, 차트 복구', `document.querySelector('.generation-field strong')?.title === ${JSON.stringify(data.serving_generation)} && !!document.querySelector('canvas') && !!document.querySelector('.evidence-list')`)
    await screenshot('restarted-detail', 1440, 1000)
  } else {
    const events = await fetch(`${origin}/api/v1/events?limit=1`).then(response => response.json())
    const event = events.data.items[0].event_id
    const title = events.data.items[0].title
    await navigate('/')
    await check('실제 Backend에서 받은 Mock 데이터와 ECharts·Vue Flow 렌더링', "document.querySelector('.demo-banner') && document.querySelector('canvas') && document.querySelectorAll('.vue-flow__node').length > 2")
    for (const [width, height] of [[1440, 1000], [1920, 1080], [1280, 800], [768, 900], [390, 844]]) await screenshot(`dashboard-${width}x${height}`, width, height)
    await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 })
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 })
    await check('키보드 포커스 표시', 'document.activeElement !== document.body && document.activeElement.matches(":focus-visible")')
    await click('a[href="/events"]')
    await check('Vue Router 사건 탐색', `location.pathname === '/events' && document.querySelector('.event-link')?.innerText.includes(${JSON.stringify(title)})`)
    await screenshot('events', 1440, 1000)
    await choose('상태', 'dormant')
    await check('상태 필터 빈 결과', "document.querySelector('main').innerText.includes('조건에 맞는 사건이 없습니다')")
    await choose('상태', '')
    await check('상태 필터 해제', '!!document.querySelector(".event-link")')
    await click('.event-link')
    await check('사건 상세 차트 및 점수·기준선', '!!document.querySelector(".component-scores") && !!document.querySelector(".evidence-list") && !!document.querySelector("canvas")')
    await screenshot('event-detail', 1440, 1000)
    await navigate(`/events/${event}`)
    await check('SPA 심층 링크 새로고침', '!!document.querySelector(".component-scores")')
    await navigate(`/industry?event=${event}`)
    await check('Vue Flow 산업 그래프 및 조회 한도', "document.querySelectorAll('.vue-flow__node').length > 2 && document.querySelector('.graph-footer').innerText.includes('조회 한도 적용')")
    await check('중심 산업은 캔버스 중심, 상세는 1홉부터', `(() => {
      const c = document.querySelector('.industry-canvas')?.getBoundingClientRect();
      const n = document.querySelector('.industry-node.anchor .industry-orb')?.getBoundingClientRect();
      return c && n && Math.abs(c.x + c.width/2 - n.x - n.width/2) < 4
        && Math.abs(c.y + c.height/2 - n.y - n.height/2) < 4
        && document.querySelector('.industry-canvas').dataset.hops === '1'
        && !document.querySelector('.industry-node[data-hop="2"]');
    })()`)
    await screenshot('industry-graph-1hop', 1440, 1000)
    const originalCenter = await execute("document.querySelector('.industry-node.anchor').dataset.code")
    await click('.industry-node[data-hop="1"]')
    await check('산업 선택은 중심 산업을 유지하고 비인접 관계를 흐리게 표시', `document.querySelector('.industry-node.anchor')?.dataset.code === ${JSON.stringify(originalCenter)} && document.querySelector('.graph-detail').innerText.includes('사건 산업 관련성') && document.querySelector('.graph-trade.is-dimmed')`)
    await click('.industry-controls > button:not(.graph-fullscreen)')
    await check('선택 초기화', "!document.querySelector('.graph-trade.is-dimmed')")
    const secondCenter = await execute("document.querySelector('.graph-center select option:last-child').value")
    assert.notEqual(secondCenter, originalCenter)
    await choose('중심 산업', secondCenter)
    await check('복수 매핑 중 중심을 독립적으로 변경', `document.querySelector('.industry-node.anchor')?.dataset.code === ${JSON.stringify(secondCenter)}`)
    await choose('중심 산업', '')
    const trade = await execute("document.querySelector('label.select-edge select option:nth-child(2)')?.value")
    assert.ok(trade, '게시된 거래 간선')
    await choose('거래 간선 선택', trade)
    await check('거래 간선 선택과 원본 셀', `document.querySelector('.graph-detail').innerText.includes('실제 거래 금액') && document.querySelector('.graph-detail').innerText.includes(${JSON.stringify(trade)})`)
    await screenshot('industry-graph', 1440, 1000)
    await click('.graph-hops button:nth-child(2)')
    await check('상세 그래프에서 2홉 전환', "document.querySelector('.industry-canvas')?.dataset.hops === '2' && document.querySelector('.graph-hops button:nth-child(2)')?.getAttribute('aria-pressed') === 'true'")
    await click('button[aria-label="화면 맞춤"]')
    const transform = await execute("document.querySelector('.industry-canvas .vue-flow__transformationpane').style.transform")
    await click('button[aria-label="확대"]')
    await check('확대 제어 반영', `document.querySelector('.industry-canvas .vue-flow__transformationpane').style.transform !== ${JSON.stringify(transform)}`)
    await click('button[aria-label="축소"]')
    await click('button[aria-label="화면 맞춤"]')
    await check('화면 맞춤 시 중심과 축척 복구', `document.querySelector('.industry-canvas .vue-flow__transformationpane').style.transform === ${JSON.stringify(transform)}`)
    const pane = await execute(`(() => {
      const r = document.querySelector('.industry-canvas').getBoundingClientRect();
      return { x: r.right - 48, y: r.top + 56 };
    })()`)
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', ...pane, button: 'left', buttons: 1, clickCount: 1 })
    await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: pane.x - 75, y: pane.y + 22, buttons: 1 })
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: pane.x - 75, y: pane.y + 22, button: 'left' })
    await check('캔버스 드래그 이동', `document.querySelector('.industry-canvas .vue-flow__transformationpane').style.transform !== ${JSON.stringify(transform)}`)
    await delay(180)
    await click('button[aria-label="화면 맞춤"]')
    if (await execute("Boolean(document.querySelector('.graph-fullscreen'))")) {
      await click('.graph-fullscreen')
      await check('전체 화면 그래프 진입', "document.querySelector('.graph-dialog[open] .industry-canvas') && document.querySelector('.graph-dialog .demo-banner')")
      await click('.graph-fullscreen')
      await check('전체 화면 그래프 닫기', '!document.querySelector(".graph-dialog[open]") && document.activeElement.matches(".graph-fullscreen")')
    }
    await screenshot('industry-graph-2hop', 1440, 1000)
    await screenshot('industry-graph-390x844', 390, 844)
    await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
    await navigate('/search')
    await check('검색 준비', "document.querySelector('.search-form button[type=submit]') && !document.querySelector('.search-form button[type=submit]').disabled")
    await submitSearch()
    await check('의미 검색과 원천 근거', "document.querySelector('.search-results li')?.innerText.includes('코사인 유사도')")
    await screenshot('semantic-search', 1440, 1000)
    await choose('산업', 'C05')
    await submitSearch()
    await check('조건에 맞지 않는 검색 빈 결과', "document.querySelector('main').innerText.includes('조건에 맞는 검색 결과가 없습니다')")
    await navigate('/sources')
    await check('실제 출처 수집 상태와 권리 차단', "document.querySelector('.source-grid')?.innerText.includes('125건') && document.querySelector('.source-grid')?.innerText.includes('출처 이용 범위 미확인')")
    await screenshot('sources', 1440, 1000)
    await navigate('/status')
    await check('Backend Health와 Serving 참조 표시', "document.querySelector('.generation-rows') && document.querySelector('main').innerText.includes('응답 확인')")
    await screenshot('system-status', 1440, 1000)
    await navigate('/events/no-such-event')
    await check('존재하지 않는 사건 오류', "document.querySelector('main').innerText.includes('해당 사건을 찾을 수 없습니다')")
    await navigate('/no-such-route')
    await check('존재하지 않는 주소와 SPA fallback', "document.querySelector('h1')?.innerText.includes('페이지를 찾을 수 없습니다')")

    // Intercept only the test tab's list response to exercise a second page with the local one-event seed.
    const pagination = await send('Page.addScriptToEvaluateOnNewDocument', { source: `{
      const real = window.fetch.bind(window);
      window.fetch = async (input, init) => {
        const url = new URL(input, location.href);
        if (url.pathname !== '/api/v1/events' || url.searchParams.get('limit') !== '12') return real(input,init);
        const req = await real('/api/v1/events?limit=1', init); const result = await req.json();
        result.data.total = 13; result.data.limit = 12; result.data.offset = Number(url.searchParams.get('offset'));
        if(result.data.offset) result.data.items[0].title='페이지 검증 표본';
        return Response.json(result,{headers:{'X-NABI-Serving-Generation':result.serving_generation}});
      }
    }` })
    await navigate('/events')
    await check('두 번째 페이지 버튼 가용', "document.querySelector('button[aria-label=\"다음 페이지\"]:enabled')")
    await click('button[aria-label="다음 페이지"]')
    await check('페이지네이션의 다음 오프셋 요청', "document.querySelector('.event-link')?.innerText.includes('페이지 검증 표본') && document.querySelector('.pagination')?.innerText.includes('2 / 2')")
    await click('button[aria-label="이전 페이지"]')
    await check('첫 페이지 복귀', "document.querySelector('.pagination')?.innerText.includes('1 / 2')")
    await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: pagination.identifier })

    const newer = '1'.repeat(64)
    await send('Page.addScriptToEvaluateOnNewDocument', { source: `{
      const real = window.fetch.bind(window); let rotated = false;
      window.fetch = async (input, init) => {
        const url = new URL(input, location.href); const response = await real(input, init); if (!response.ok) return response;
        const body = await response.json();
        if(url.pathname.endsWith('/timeline')) rotated = true;
        if(url.pathname === '/api/v1/status' && rotated) body.active.serving_generation = '${newer}';
        if(body.serving_generation && rotated) body.serving_generation = '${newer}';
        return Response.json(body,{headers:body.serving_generation?{'X-NABI-Serving-Generation':body.serving_generation}:{}});
      }
    }` })
    await navigate('/')
    await check('응답 세대 불일치 후 새 세대로 재조회', `document.querySelector('.generation-field strong')?.title === '${newer}' && !!document.querySelector('canvas') && !!document.querySelector('.vue-flow__node')`)
  }
  assert.deepEqual(browserErrors, [], 'Unhandled browser exceptions')
  console.log(`Screenshots: ${resolve(folder)}`)
} finally {
  socket.close()
  await fetch(`${debug}/json/close/${tab.id}`).catch(() => {})
}
