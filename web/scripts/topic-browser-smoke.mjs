import assert from 'node:assert/strict'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'

const [base = 'http://127.0.0.1:18093', folder = '.data/topic-browser', mode = 'http'] = process.argv.slice(2)
const regression = /^(?:p2-0[12]|stale(?:-http)?|candidates|operations|documents|singletons)$/.test(mode)
  ? await import(`./topic-browser-${mode}.mjs`).catch(error => {
    if (error.code === 'ERR_MODULE_NOT_FOUND') throw new Error(`Unavailable mode ${mode}`, { cause: error })
    throw error
  }) : null
assert.ok(regression || ['http', 'http-only', 'controlled', 'no-demo'].includes(mode), `Unknown mode ${mode}`)
const origin = localOrigin(base)
const debug = localOrigin(process.env.NABI_CHROME_DEBUG_URL || 'http://127.0.0.1:9225')
const upstream = process.env.NABI_TOPIC_BACKEND_ORIGIN && localOrigin(process.env.NABI_TOPIC_BACKEND_ORIGIN)
const repetitions = Number(process.env.NABI_TOPIC_BROWSER_REPETITIONS || 5)
assert.ok(Number.isInteger(repetitions) && repetitions > 0 && repetitions <= 40, 'Repetitions must be an integer from 1 to 40')
const api = '/api/v1/topics'
const query = '합성 산업 동향'
const list = '[data-testid="topic-list"]'
const detail = '[data-testid="topic-detail"]'
const timeline = '[data-testid="topic-timeline"]'
const documents = '[data-testid="topic-documents"]'
const events = '[data-testid="topic-events"]'
const industries = '[data-testid="topic-industries"]'
const results = '[data-testid="topic-search-results"]'
const demo = '[data-testid="topic-demo-banner"]'
const metadata = '[data-testid="topic-metadata"]'
const nextPage = 'button[aria-label="다음 페이지"]'
const search = '[data-testid="topic-search-form"]'
const topicLink = `${list} a[href^="/topics/"]:not([href^="/topics/search"])`
const report = { mode, origin, repetitions, platform: `${process.platform}/${process.arch}`, checks: [], samples: [] }

function localOrigin(value) {
  const url = new URL(value)
  assert.ok(url.protocol === 'http:' && ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)
    && !url.username && !url.password && url.pathname === '/' && !url.search && !url.hash, 'Use a private loopback HTTP origin')
  return url.origin
}

await mkdir(folder, { recursive: true })
if (mode === 'http-only') {
  await proxyFixture()
  await writeFile(resolve(folder, 'topic-http-only.json'), `${JSON.stringify(report, null, 2)}\n`)
  process.exit(0)
}
const browser = await fetch(`${debug}/json/version`).then(response => response.json())
report.browser = browser.Browser
report.timing = {
  dom: 'Wall-clock action start to the first satisfied DOM assertion. Checks poll at 45 ms.',
  api: 'Browser Resource Timing responseEnd minus startTime for each same-origin Topic request in the action.',
  postResponse: 'Browser clock at DOM observation minus the latest Topic API responseEnd. Includes observation overhead.',
}
const tab = await fetch(`${debug}/json/new?about:blank`, { method: 'PUT' }).then(response => response.json())
const socket = new WebSocket(tab.webSocketDebuggerUrl)
await new Promise((done, fail) => {
  socket.addEventListener('open', done, { once: true })
  socket.addEventListener('error', fail, { once: true })
})
const pending = new Map()
const requests = new Map()
const loadedDocuments = new Set()
const exceptions = []
const consoleErrors = []
let commandId = 0
let mobile = false
socket.addEventListener('message', packet => {
  const { id, method, params, result, error } = JSON.parse(packet.data)
  if (id && pending.has(id)) {
    const { done, fail, timeout } = pending.get(id)
    pending.delete(id)
    clearTimeout(timeout)
    if (error) fail(new Error(error.message))
    else done(result)
    return
  }
  if (method === 'Runtime.exceptionThrown') exceptions.push(params.exceptionDetails.exception?.description ?? params.exceptionDetails.text)
  if (method === 'Runtime.consoleAPICalled' && params.type === 'error') consoleErrors.push(params.args.map(arg => arg.value ?? arg.description).join(' '))
  if (method === 'Page.lifecycleEvent' && params.name === 'DOMContentLoaded') loadedDocuments.add(params.loaderId)
  if (method === 'Network.requestWillBeSent') {
    const { requestId, request, timestamp, type, loaderId } = params
    requests.set(requestId, { url: request.url, method: request.method, postData: request.postData, timestamp, type, loaderId })
  }
  const request = requests.get(params?.requestId)
  if (!request) return
  if (method === 'Network.responseReceived') {
    request.status = params.response.status
    request.cacheControl = Object.entries(params.response.headers).find(([name]) => name.toLowerCase() === 'cache-control')?.[1]
    request.responseMs = (params.timestamp - request.timestamp) * 1_000
    request.fromCache = params.response.fromDiskCache || params.response.fromServiceWorker || request.fromCache || false
  }
  if (method === 'Network.requestServedFromCache') request.fromCache = true
  if (method === 'Network.loadingFinished') {
    request.bytes = params.encodedDataLength
    request.completedMs = (params.timestamp - request.timestamp) * 1_000
  }
  if (method === 'Network.loadingFailed') request.canceled = params.canceled ?? false
})

function send(method, params = {}) {
  return new Promise((done, fail) => {
    const id = ++commandId
    const timeout = setTimeout(() => {
      pending.delete(id)
      fail(new Error(`CDP command timed out: ${method}`))
    }, 14_000)
    pending.set(id, { done, fail, timeout })
    socket.send(JSON.stringify({ id, method, params }))
  })
}

async function responseJson(request) {
  const match = [...requests].find(([, entry]) => entry === request)
  assert.ok(match, 'Expected a recorded CDP request')
  const { body, base64Encoded } = await send('Network.getResponseBody', { requestId: match[0] })
  return JSON.parse(base64Encoded ? Buffer.from(body, 'base64').toString('utf8') : body)
}

async function evaluate(expression) {
  const result = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description ?? result.exceptionDetails.text)
  return result.result.value
}

const element = selector => `document.querySelector(${JSON.stringify(selector)})`
const exists = selector => `Boolean(${element(selector)})`
const contains = (selector, value) => `${element(selector)}?.innerText.includes(${JSON.stringify(value)})`

function pass(name) {
  report.checks.push(name)
  console.log(`PASS ${name}`)
}

async function check(name, expression) {
  const until = performance.now() + 12_000
  while (performance.now() < until) {
    if (await evaluate(expression)) { pass(name); return }
    await delay(45)
  }
  throw new Error(`${name}\n${await evaluate('document.body.innerText.slice(0, 1600)')}`)
}

async function navigate(path) {
  const result = await send('Page.navigate', { url: `${origin}${path}` })
  assert.equal(result.errorText, undefined, `Navigation to ${path}`)
  if (result.loaderId) {
    const deadline = performance.now() + 10_000
    while (!loadedDocuments.has(result.loaderId) && performance.now() < deadline) await delay(15)
    assert.ok(loadedDocuments.has(result.loaderId), `Document did not load: ${path}`)
  }
  await check(`주소 ${path}`, `location.pathname === ${JSON.stringify(path.split('?')[0])} && document.readyState !== 'loading'`)
}

function button(text, root = 'main') {
  return `[...${element(root)}?.querySelectorAll('button') ?? []].find(item => item.innerText.trim() === ${JSON.stringify(text)})`
}

async function click(source) {
  const point = await evaluate(`(() => {
    const el = ${source};
    if (!el || el.disabled) return null;
    el.scrollIntoView({ block: 'center' });
    const rect = el.getBoundingClientRect();
    return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
  })()`)
  assert.ok(point, `Missing or disabled click target: ${source}`)
  if (mobile) {
    await send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [point] })
    await send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
  } else {
    for (const type of ['mousePressed', 'mouseReleased']) {
      await send('Input.dispatchMouseEvent', { type, ...point, button: 'left', clickCount: 1 })
    }
  }
}

async function key(name, code, virtualKey, modifiers = 0) {
  for (const type of ['keyDown', 'keyUp']) {
    await send('Input.dispatchKeyEvent', { type, key: name, code, windowsVirtualKeyCode: virtualKey, modifiers })
  }
}

async function choose(selector, value) {
  assert.ok(await evaluate(`(() => {
    const select = ${element(selector)};
    if (!select || ![...select.options].some(option => option.value === ${JSON.stringify(value)})) return false;
    select.value = ${JSON.stringify(value)};
    select.dispatchEvent(new Event('change', { bubbles: true }));
    return true;
  })()`), `Select ${selector} → ${value}`)
}

async function submit() {
  await check('검색 문장 입력', exists(`${search} input`))
  await typeText(`${search} input`, query)
  await check('기준 게시물 준비 뒤 검색 제출 가능', exists(`${search} button[type="submit"]:enabled`))
  await click(element(`${search} button[type="submit"]`))
}

async function typeText(input, value) {
  await evaluate(`${element(input)}.focus(); ${element(input)}.select()`)
  await send('Input.insertText', { text: value })
}

async function viewport(width, height, isMobile = false) {
  mobile = isMobile
  await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile })
  await send('Emulation.setTouchEmulationEnabled', { enabled: mobile, maxTouchPoints: 1 })
}

async function screenshot(name, width, height, isMobile = false, focus) {
  await viewport(width, height, isMobile)
  if (focus) {
    assert.ok(await evaluate(`(() => {
      const target = ${element(focus)};
      if (!target) return false;
      if (target.closest('dialog[open]')) target.scrollIntoView({ block: 'start' });
      else window.scrollTo(0, target.getBoundingClientRect().top + scrollY - 72);
      return true;
    })()`), `Screenshot target missing: ${focus}`)
  } else await evaluate('window.scrollTo(0, 0)')
  await delay(200)
  await check(`${name} ${width}×${height} 가로 넘침 없음`, `innerWidth === ${width} && document.documentElement.scrollWidth <= innerWidth`)
  const png = await send('Page.captureScreenshot', { fromSurface: true, format: 'png' })
  await writeFile(resolve(folder, `${name}.png`), Buffer.from(png.data, 'base64'))
}

async function json(baseUrl, path, { method = 'GET', body, status = 200 } = {}) {
  const response = await fetch(new URL(path, baseUrl), {
    method, body: body === undefined ? undefined : JSON.stringify(body),
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
  })
  assert.equal(response.status, status, `${method} ${path}`)
  if (path.startsWith(api)) assert.equal(response.headers.get('cache-control'), 'no-store', path)
  return response.json()
}

function refParts(envelope) {
  const parts = { serving_generation: envelope.serving_generation }
  if (envelope.serving_publication !== null) parts.serving_publication = envelope.serving_publication
  return parts
}

function safeRequests(selection) {
  return selection.filter(item => item.url.startsWith(`${origin}/`)).map(({ url, postData: _post, ...record }) => ({ path: new URL(url).pathname, ...record }))
}

function apiRequests(selection = [...requests.values()]) {
  return selection.filter(item => {
    const path = new URL(item.url).pathname
    return path === api || path.startsWith(`${api}/`)
  })
}

async function measure(name, action) {
  const previous = new Set(requests.keys())
  const startAt = await evaluate('performance.timeOrigin + performance.now()')
  const start = performance.now()
  await action()
  const domMs = performance.now() - start
  const browserTiming = await evaluate(`(() => {
    const hits = performance.getEntriesByType('resource').filter(entry => {
      const url = new URL(entry.name);
      return url.origin === location.origin && (url.pathname === ${JSON.stringify(api)} || url.pathname.startsWith(${JSON.stringify(`${api}/`)}))
        && performance.timeOrigin + entry.startTime >= ${startAt};
    });
    const apiRtt = hits.map(entry => ({ path: new URL(entry.name).pathname, rttMs: entry.responseEnd - entry.startTime }));
    const postResponseDomMs = hits.length ? performance.now() - Math.max(...hits.map(entry => entry.responseEnd)) : null;
    return { apiRtt, postResponseDomMs };
  })()`)
  const captured = [...requests].filter(([id]) => !previous.has(id)).map(([, values]) => values)
  const relevant = captured.filter(entry => !new URL(entry.url).pathname.startsWith('/api/') || apiRequests([entry]).length)
  report.samples.push({ name, domMs, ...browserTiming, requests: safeRequests(relevant) })
  return apiRequests(relevant)
}

function checkReference(items, envelope) {
  assert.ok(items.length, 'Expected browser Topic requests')
  const expected = refParts(envelope)
  for (const item of items) {
    const url = new URL(item.url)
    const reference = item.method === 'POST' ? JSON.parse(item.postData) : Object.fromEntries(url.searchParams)
    assert.equal(reference.serving_generation, expected.serving_generation, url.pathname)
    assert.equal(reference.serving_publication, expected.serving_publication, url.pathname)
    assert.equal(item.status, 200, url.pathname)
    assert.equal(item.cacheControl, 'no-store', url.pathname)
  }
}

async function proxyFixture() {
  const first = await json(origin, `${api}?limit=1&sort=trend`)
  assert.equal(first.dataset, 'mock')
  const topic = first.data.items[0].topic_id
  const path = `${api}/${encodeURIComponent(topic)}`
  const pinned = refParts(first)
  const read = async (route, params = {}) => {
    const suffix = `?${new URLSearchParams({ ...pinned, ...params })}`
    const result = await json(origin, route + suffix)
    assert.deepEqual(refParts(result), pinned, route)
    if (upstream) assert.deepEqual(result, await json(upstream, route + suffix), route)
    return result.data
  }
  const next = await read(api, { limit: 1, offset: 1, sort: 'trend' })
  assert.equal(next.offset, 1)
  assert.equal((await read(path)).topic_id, topic)
  const rows = await read(`${path}/timeline`, { limit: 2 })
  assert.ok(rows.items.length && rows.items.some(row => row.trend_score === null))
  const docs = await read(`${path}/documents`, { limit: 2 })
  assert.ok(docs.items.length && docs.items.every(row => row.source && row.doc_id && row.revision_id))
  assert.equal((await read(`${path}/events`)).event_links_status, 'not_linked')
  const graph = await read(`${path}/industries`, { max_hops: 1, node_limit: 2, edge_limit: 5, path_limit: 3 })
  assert.equal(graph.status.mapping_status, 'mapped')
  assert.equal(graph.truncated, true)
  assert.ok(graph.edges.every(edge => graph.nodes.some(node => node.id === edge.source)
    && graph.nodes.some(node => node.id === edge.target)))
  const post = async (body, status = 200) => json(origin, `${api}/search`, { method: 'POST', body, status })
  for (const target of ['documents', 'topics']) {
    const body = { ...pinned, query, target, top_k: 2 }
    const hits = await post(body)
    assert.deepEqual(refParts(hits), pinned)
    assert.equal(hits.data.target, target)
    assert.ok(hits.data.matches.length)
    if (upstream) assert.deepEqual(hits, await json(upstream, `${api}/search`, { method: 'POST', body }))
  }
  assert.deepEqual((await post({ ...pinned, query, target: 'documents', sources: ['absent-source'] })).data.matches, [])
  assert.equal((await post({ query, target: 'topics', sources: [] }, 422)).error.code, 'invalid_request')
  assert.equal((await post({ query: 'x'.repeat(32 * 1024) }, 413)).error.code, 'search_body_too_large')
  const wrong = `${first.serving_generation[0] === 'f' ? '0' : 'f'}${first.serving_generation.slice(1)}`
  assert.equal((await json(origin, `${path}?serving_generation=${wrong}`, { status: 409 })).error.code, 'topic_snapshot_changed')
  assert.equal((await json(origin, `${api}/absent-topic`, { status: 404 })).error.code, 'topic_not_found')
  await json(origin, `${api}/absent-topic/unknown-child`, { status: 404 })
  const wrongMethod = await fetch(`${origin}${api}/search`)
  // FastAPI treats GET /topics/search as detail for an absent Topic. The static allowlist denies it.
  assert.ok([404, 405].includes(wrongMethod.status), 'GET must not run Topic search')
  const event = (await json(origin, '/api/v1/events?limit=1')).data.items[0]
  assert.ok(event.event_id)
  const eventSearch = await json(origin, '/api/v1/search', { method: 'POST', body: { query, target: 'documents', sources: ['mock-b'], top_k: 1 } })
  assert.ok(eventSearch.data.matches.length)
  pass('동일 출처 Topic 경로 7개, 검색 POST 제한, 오류, Event 조회·검색')
  return { first, topic, event, docs, rows }
}

async function httpBrowser() {
  const fixture = await proxyFixture()
  const detailPath = `/topics/${encodeURIComponent(fixture.topic)}`
  await send('Network.clearBrowserCache')
  await viewport(1440, 1000)
  const listTiming = async name => {
    const calls = await measure(name, async () => {
      await navigate('/topics')
      await check('Topic 순위 행과 합성 게시물 표시', `${exists(topicLink)} && ${contains(list, fixture.topic)} && ${exists(demo)} && ${exists(metadata)}`)
    })
    const bootstrap = calls.find(call => new URL(call.url).pathname === api)
    assert.ok(bootstrap && bootstrap.status === 200 && !bootstrap.fromCache)
  }
  await listTiming('list-cold')
  await screenshot('topic-list-desktop', 1440, 1000)
  await key('Tab', 'Tab', 9)
  await check('키보드로 본문 건너뛰기 링크에 접근', 'document.activeElement.classList.contains("skip-link") && document.activeElement.matches(":focus-visible")')
  await key('Enter', 'Enter', 13)
  await check('본문으로 이동 후 키보드 초점', 'document.activeElement.id === "main-content"')
  await screenshot('topic-list-tablet', 768, 900)
  await screenshot('topic-list-mobile', 390, 844, true)
  await click(element(topicLink))
  await check('터치로 Topic 심층 링크 이동', `location.pathname === ${JSON.stringify(detailPath)} && ${exists(detail)}`)
  await screenshot('topic-detail-mobile', 390, 844, true)
  await viewport(1440, 1000)
  for (let index = 0; index < repetitions; index++) {
    await listTiming('list-warm')
    const reads = await measure('detail-from-list', async () => {
      await click(element(topicLink))
      await check('Topic 상세와 시계열', `${exists(detail)} && ${exists(`${timeline} canvas`)} && ${exists(metadata)}`)
    })
    checkReference(reads, fixture.first)
  }
  await screenshot('topic-detail-desktop', 1440, 1000)
  await navigate(detailPath)
  await check('심층 링크 직접 새로고침', `${exists(detail)} && ${exists(`${timeline} canvas`)}`)
  await click(element(`${timeline} details summary`))
  await check('시계열 텍스트에서 관측·분석·발행기관 구분', `${exists(`${timeline} details[open] table`)} && ${contains(timeline, '관측 문서')} && ${contains(timeline, '분석 문서')} && ${contains(timeline, '미확인 발행기관')}`)
  const doc = fixture.docs.items[0]
  const documentReads = await measure('detail-documents', async () => {
    await click(button('관련 문서', detail))
    await check('문서의 출처와 정확한 리비전 표시', `${contains(documents, doc.source)} && ${contains(documents, doc.revision_id)}`)
  })
  checkReference(documentReads, fixture.first)
  const eventReads = await measure('detail-events', async () => {
    await click(button('관련 사건', detail))
    await check('연결 없는 Event 섹션', `${contains(events, '게시된 사건 연결이 없습니다')} && !${exists(`${events} a[href^="/events/"]`)}`)
  })
  checkReference(eventReads, fixture.first)
  const graphReads = await measure('detail-graph-1hop', async () => {
    await click(button('산업 관계', detail))
    await check('제한된 산업 거래와 공식 근거 렌더링', `${exists(`${industries} .topic-graph-node`)} && /백만원|거래|산업연관표/.test(${element(industries)}?.innerText ?? '')`)
  })
  checkReference(graphReads, fixture.first)
  assert.ok(graphReads.some(item => new URL(item.url).searchParams.get('max_hops') === '1'))
  const mappingGraph = '[data-testid="topic-industry-mapping"]'
  await check('의미 매핑은 무방향, 공식 거래는 공급에서 사용으로', `${exists(`${mappingGraph} svg line`)} && !${exists(`${mappingGraph} svg line[marker-end]`)} && ${exists('.topic-graph-trade[marker-end]')}`)
  const centerBeforeMapping = await evaluate(`${element('.topic-graph-node.anchor')}?.dataset.code`)
  await click(`[...document.querySelectorAll(${JSON.stringify(`${mappingGraph} .topic-map-industry`)})].find(node => node.firstChild.textContent.trim() !== ${JSON.stringify(centerBeforeMapping)})`)
  await check('산업 매핑 선택은 거래 탐색의 중심 산업 유지', `${exists(`${mappingGraph} .topic-map-industry[aria-pressed="true"]`)} && ${element('.topic-graph-node.anchor')}?.dataset.code === ${JSON.stringify(centerBeforeMapping)}`)
  await screenshot('topic-industries-desktop', 1440, 1000, false, '.topic-graph-controls')
  await check('2홉 제어 표시', `Boolean(${button('2홉', industries)})`)
  const graphHop = async (hop, name) => {
    const captured = await measure(name, async () => {
      await click(button(`${hop}홉`, industries))
      await check(`${hop}홉 선택과 거래 유지`, `${exists(`${industries} .topic-graph-node`)} && ${exists(`${industries} [data-testid="topic-industry-graph"][data-hops="${hop}"]`)}`)
    })
    checkReference(captured, fixture.first)
    assert.ok(captured.some(item => new URL(item.url).searchParams.get('max_hops') === String(hop)))
  }
  await graphHop(2, 'detail-graph-2hop')
  for (let index = 0; index < repetitions; index++) {
    await graphHop(1, 'detail-graph-1hop-warm')
    await graphHop(2, 'detail-graph-2hop-warm')
  }
  await click(element(`${industries} .topic-graph-fullscreen`))
  await check('전체 화면 그래프에서 키보드 초점', `${exists('.topic-graph-dialog[open]')} && document.activeElement.classList.contains('topic-graph-fullscreen')`)
  await screenshot('topic-industries-fullscreen-desktop', 1440, 1000, false, '.topic-graph-dialog[open] .demo-banner')
  await key('Escape', 'Escape', 27)
  await check('Escape 종료 뒤 그래프 제어로 초점 복귀', `!${exists('.topic-graph-dialog[open]')} && document.activeElement.classList.contains('topic-graph-fullscreen')`)
  await screenshot('topic-industries-mobile', 390, 844, true, '.topic-graph-controls')
  await viewport(1440, 1000)
  await searchBrowser(fixture)
  await navigate('/')
  await check('기본 주소에서 기존 Event 대시보드', `${exists('.event-link')} && !${exists(list)}`)
  await navigate(`/events/${encodeURIComponent(fixture.event.event_id)}`)
  await check('기존 Event 상세 링크와 차트', `${exists('.component-scores')} && ${exists('canvas')}`)
  assert.ok(apiRequests().every(request => request.url.startsWith(`${origin}/`) && !request.fromCache), 'Topic requests must use the same origin and no cache')
}

async function searchBrowser(fixture) {
  const field = `${search} [aria-label="검색 대상"]`
  for (let index = 0; index < repetitions; index++) {
    for (const target of ['topics', 'documents']) {
      const before = apiRequests().filter(call => call.method === 'POST').length
      await navigate('/topics/search')
      await check('Topic 검색 입력 가용', `${exists(field)} && ${exists(`${search} button[type="submit"]:enabled`)}`)
      await choose(field, target)
      assert.equal(apiRequests().filter(call => call.method === 'POST').length, before, 'Changing the target must not submit a search')
      const calls = await measure(`search-${target}`, async () => {
        await submit()
        await check('검색 순위와 코사인 유사도 표시', `${contains(results, '코사인')} && ${exists(`${results} li`)}`)
      })
      const posts = calls.filter(call => call.method === 'POST')
      assert.equal(posts.length, 1)
      assert.equal(posts[0].status, 200)
      assert.equal(posts[0].cacheControl, 'no-store')
      const body = JSON.parse(posts[0].postData)
      assert.equal(body.target, target)
      assert.equal(body.query, query)
      assert.equal(body.serving_generation, fixture.first.serving_generation)
      assert.equal(body.serving_publication, fixture.first.serving_publication ?? undefined)
      assert.equal(Object.hasOwn(body, 'industry_code'), false)
      if (target === 'topics') {
        assert.equal(Object.hasOwn(body, 'sources'), false)
        assert.equal(Object.hasOwn(body, 'topic_id'), false)
        assert.ok(await evaluate(contains(results, fixture.topic)))
      }
    }
  }
  await screenshot('topic-search-desktop', 1440, 1000)
  await screenshot('topic-search-mobile', 390, 844, true)
  await screenshot('topic-search-results-mobile', 390, 844, true, results)
  await check('모바일 문서와 리비전 라벨을 한 줄로 유지', `(() => {
    const labels = [...document.querySelectorAll('${results} .topic-record-ids dt')]
    return labels.length > 0 && labels.every(label => getComputedStyle(label).whiteSpace === 'nowrap' && label.scrollWidth <= label.clientWidth)
  })()`)
  const ax = await send('Accessibility.getFullAXTree')
  for (const [role, name] of [['heading', 'Topic 의미 검색'], ['textbox', '검색 문장'], ['combobox', '검색 대상']]) {
    assert.ok(ax.nodes.some(node => !node.ignored && node.role?.value === role && node.name?.value === name), `${role}: ${name}`)
  }
  pass('모바일 접근성 트리에서 검색 컨트롤 이름 확인')
}

// These tab-only fixtures deliberately bypass HTTP to control complete read races.
function installControlledResponses(examples, scenario, event) {
  const real = window.fetch.bind(window)
  const root = '/api/v1/topics'
  const sample = name => structuredClone(examples[name].response.json)
  const first = sample('list')
  const generation = first.serving_generation
  const timers = []
  const setInterval = window.setInterval.bind(window)
  window.setInterval = (callback, timeout, ...args) => {
    if (timeout === 30_000) timers.push(() => callback(...args))
    return setInterval(callback, timeout, ...args)
  }
  const probe = { requests: [], physical: scenario === 'v1' ? null : `${generation}-${'a'.repeat(32)}`,
    retired: false, rotated: false, release: null, released: false, failure: null, stale: false, rejectRecovery: false,
    fireRefresh: () => { for (const timer of timers) timer(); return timers.length } }
  probe.rotate = () => { probe.physical = `${generation}-${'b'.repeat(32)}`; probe.rotated = true; probe.stale = true }
  window.topicSmoke = probe
  const respond = (value, status = 200) => Response.json(value, { status, headers: { 'Cache-Control': 'no-store' } })
  const error = (code, status) => respond({ error: { code } }, status)
  window.fetch = async (input, init) => {
    const path = new URL(input, location.href)
    if (path.pathname !== root && !path.pathname.startsWith(`${root}/`)) return real(input, init)
    const params = path.searchParams
    const body = init?.body ? JSON.parse(init.body) : null
    const method = init?.method ?? 'GET'
    const expected = body ?? Object.fromEntries(params)
    const offset = Number(params.get('offset') || '0')
    const log = { path: path.pathname, method, expected, offset, status: 200 }
    probe.requests.push(log)
    if (probe.rejectRecovery && !expected.serving_generation) {
      log.status = 409
      return error('topic_snapshot_changed', 409)
    }
    if (expected.serving_generation !== undefined && (expected.serving_generation !== generation
        || (expected.serving_publication ?? null) !== probe.physical)) {
      log.status = 409
      return error('topic_snapshot_changed', 409)
    }
    if (offset && !expected.serving_generation) {
      log.status = 422
      return error('invalid_request', 422)
    }
    const withRef = name => ({ ...sample(name), serving_publication: probe.physical, stale: probe.stale })
    if (path.pathname === root) {
      const result = withRef('list')
      const source = params.get('source')
      const limit = Number(params.get('limit') || '20')
      const id = source === 'late' ? 'topic-obsolete' : source === 'fresh' ? 'topic-fresh'
        : offset ? 'topic-page-two' : probe.rotated ? 'topic-restarted' : 'topic-page-one'
      result.data = { items: [{ ...result.data.items[0], topic_id: id, latest_window: null }], limit, offset, total: limit + 1 }
      if (source === 'late') {
        // Deliberately finish even after AbortController aborts. Only the newer state may render.
        await new Promise(resolve => { probe.release = resolve })
        probe.released = true
        log.aborted = init.signal.aborted
      }
      return respond(result)
    }
    if (path.pathname === `${root}/search`) {
      if (probe.failure) {
        log.status = 503
        return error(probe.failure, 503)
      }
      return respond(withRef(body?.target === 'topics' ? 'search_topics' : 'search_documents'))
    }

    const child = path.pathname.split('/').at(5) || 'detail'
    if (child === 'industries' && probe.failure) {
      log.status = 503
      return error(probe.failure, 503)
    }
    const envelope = withRef(child)
    if (child === 'events') {
      const eventGeneration = scenario === 'event-match' ? event.catalog_generation : `${event.catalog_generation}-other`
      envelope.data = { limit: 20, offset: 0, total: 1, event_links_status: 'linked',
        items: [{ event_generation: eventGeneration, event_id: event.event_id, evidence: [] }] }
    } else if (child === 'detail' && scenario === 'v2-connected') {
      envelope.data.topic_id = path.pathname.split('/').at(4)
    } else if (child === 'timeline' && scenario === 'v2-connected') {
      envelope.data.items = envelope.data.items.map(row => ({ ...row, topic_id: path.pathname.split('/').at(4) }))
    } else if (child === 'detail') {
      envelope.data.event_links_status = 'linked'
    } else if (child === 'documents') {
      envelope.data.items = envelope.data.items.slice(0, 1).map(item => ({ ...item,
        title: probe.retired ? null : 'Synthetic rights before withdrawal',
        canonical_url: probe.retired ? null : 'https://example.invalid/nabi-topic-rights-fixture' }))
      envelope.data.total = 1
    }
    return respond(envelope)
  }
}

async function controlledBrowser() {
  const examples = JSON.parse(await readFile(new URL('../../contracts/api/topic_examples/http.json', import.meta.url), 'utf8'))
  const topic = examples.list.response.json.data.items[0].topic_id
  const firstEvent = (await json(origin, '/api/v1/events?limit=1')).data.items[0]
  const event = { ...firstEvent, catalog_generation: (await json(origin, `/api/v1/events/${firstEvent.event_id}`)).catalog_generation }
  const detailPath = `/topics/${topic}`
  let script
  async function scenario(name, path) {
    if (script) await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: script })
    const parameters = [examples, name, event].map(value => JSON.stringify(value)).join(', ')
    script = (await send('Page.addScriptToEvaluateOnNewDocument', { source: `(${installControlledResponses})(${parameters})` })).identifier
    await navigate(path)
  }

  await viewport(1440, 1000)
  await scenario('v1', '/topics')
  await check('v1 목록에 합성 첫 페이지', `${contains(list, 'topic-page-one')} && ${contains(metadata, 'v1')}`)
  await click(element(nextPage))
  await check('v1 후속 요청에는 논리 ID만 사용', `${contains(list, 'topic-page-two')} && window.topicSmoke.requests.some(row => row.offset > 0 && row.expected.serving_generation && !Object.hasOwn(row.expected, 'serving_publication'))`)

  await scenario('v2', '/topics')
  await check('v2 목록에 첫 물리 게시물 표시', `${contains(list, 'topic-page-one')} && ${contains(metadata, 'aaaaaaaaaa')}`)
  await evaluate('window.topicSmoke.rotate()')
  await click(element(nextPage))
  await check('같은 논리 세대의 물리 게시물 교체로 첫 페이지부터 재조회', `${contains(list, 'topic-restarted')} && ${contains(metadata, 'bbbbbbbbbb')} && !${contains(list, 'topic-page-two')}`)
  const requestsAfterRotation = await evaluate('window.topicSmoke.requests')
  const conflict = requestsAfterRotation.findIndex(row => row.offset > 0 && row.status === 409)
  assert.ok(conflict > 0)
  const after = requestsAfterRotation.slice(conflict + 1)
  assert.equal(after.filter(row => !row.expected.serving_generation && row.offset === 0).length, 1)
  await check('이전 정상 게시물의 stale 상태가 목록과 함께 표시', exists('[data-testid="topic-stale"]'))
  await screenshot('topic-controlled-v2-restarted', 1440, 1000)
  await click(element(nextPage))
  await check('재시작 후 다음 페이지에 새 물리 게시물 전달', `${contains(list, 'topic-page-two')} && window.topicSmoke.requests.some(row => row.offset > 0 && row.expected.serving_publication?.endsWith('b'.repeat(32)) && row.status === 200)`)

  await scenario('v2-connected', '/topics')
  await check('목록에 링크 이동 전 게시물 표시', contains(metadata, 'aaaaaaaaaa'))
  await evaluate('window.topicSmoke.rotate()')
  await click(element(topicLink))
  await check('목록에서 열 때 처음 상세에 고정 참조를 보내고 409에서 재시작',
    `location.pathname === '/topics/topic-page-one' && ${contains(metadata, 'bbbbbbbbbb')} && ${exists(`${timeline} canvas`)}
      && window.topicSmoke.requests.some(row => row.path === '/api/v1/topics/topic-page-one'
        && row.expected.serving_publication?.endsWith('a'.repeat(32)) && row.status === 409)`)
  const linkedReads = (await evaluate('window.topicSmoke.requests')).filter(row => row.path === '/api/v1/topics/topic-page-one')
  assert.deepEqual(linkedReads.map(row => row.status), [409, 200])
  assert.equal(linkedReads[1].expected.serving_generation, undefined)

  await scenario('late', '/topics')
  await check('경합 검증용 첫 페이지 준비', contains(list, 'topic-page-one'))
  const source = `${list} input[aria-label="출처"]`
  const apply = element(`${list} button[type="submit"]`)
  await typeText(source, 'late')
  await click(apply)
  await check('첫 필터 응답 대기', 'Boolean(window.topicSmoke.release)')
  await typeText(source, 'fresh')
  await click(apply)
  await check('두 번째 필터의 결과 표시', contains(list, 'topic-fresh'))
  await evaluate('window.topicSmoke.release()')
  await check('늦은 응답이 취소 신호 뒤 도착', `window.topicSmoke.released && window.topicSmoke.requests.some(row => row.expected.source === 'late' && row.aborted)`)
  await evaluate('new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
  assert.ok(await evaluate(`${contains(list, 'topic-fresh')} && !${contains(list, 'topic-obsolete')}`))
  pass('늦은 이전 필터 응답으로 현재 결과를 덮어쓰지 않음')

  await scenario('rights', detailPath)
  await check('권리 변경 시험용 상세 준비', `${exists(detail)} && ${exists(`${timeline} canvas`)}`)
  await click(button('관련 문서', detail))
  await check('갱신 전 제목과 URL 표시', `${contains(documents, 'Synthetic rights before withdrawal')} && ${exists(`${documents} a[href="https://example.invalid/nabi-topic-rights-fixture"]`)}`)
  await evaluate('window.topicSmoke.retired = true')
  const changed = performance.now()
  assert.ok(await evaluate('window.topicSmoke.fireRefresh()') > 0, 'Expected a 30-second refresh callback')
  await check('30초 갱신 콜백에서 현재 권리로 제목과 URL 제거', `${contains(documents, '제목 미제공')} && !${contains(documents, 'Synthetic rights before withdrawal')} && !${exists(`${documents} a[href="https://example.invalid/nabi-topic-rights-fixture"]`)}`)
  report.samples.push({ name: 'controlled-rights-refresh', domMs: performance.now() - changed, requests: [] })
  const rightsReads = (await evaluate('window.topicSmoke.requests')).filter(row => row.path.endsWith('/documents'))
  assert.ok(rightsReads.length >= 2)
  assert.equal(rightsReads[0].expected.serving_publication, rightsReads.at(-1).expected.serving_publication)

  for (const scenarioName of ['event-match', 'event-mismatch']) {
    await scenario(scenarioName, detailPath)
    await check('관련 사건 조회용 상세 준비', `${exists(detail)} && ${exists(`${timeline} canvas`)}`)
    await click(button('관련 사건', detail))
    if (scenarioName === 'event-match') {
      await check('검증된 관련 사건 ID 표시', contains(events, event.event_id))
      await check('일치 Event Catalog의 상세 이동 가용', exists(`${events} a[href^="/events/"]`))
      await click(element(`${events} a[href^="/events/"]`))
      await check('일치 연결을 Event 상세에서 다시 확인', `location.pathname === ${JSON.stringify(`/events/${event.event_id}`)} && ${exists('.component-scores')}`)
    } else {
      await check('불일치 Event Catalog의 상세 이동 차단', `${exists('[data-testid="topic-event-mismatch"]')} && !${exists(`${events} a[href^="/events/"]`)}`)
    }
  }

  await scenario('feature', detailPath)
  await check('기능 장애 전 본문 가용', `${exists(detail)} && ${exists(`${timeline} canvas`)}`)
  await evaluate('window.topicSmoke.failure = "industry_not_ready"')
  await click(button('산업 관계', detail))
  await check('산업 기능의 503과 공통 Topic 게시 상태 분리', `${exists(metadata)} && ${contains(industries, '산업 분석이 아직 준비되지 않았습니다')}`)
  await click(button('시계열', detail))
  await check('산업 기능 장애 중에도 시계열 조회', exists(`${timeline} canvas`))

  await scenario('search-failure', '/topics/search')
  await check('검색 오류 시험용 폼 준비', `${exists(metadata)} && ${exists(`${search} input`)}`)
  await evaluate('window.topicSmoke.failure = "embedding_unavailable"')
  await submit()
  await check('검색의 503과 공통 게시 상태 분리', `${exists(metadata)} && ${contains('main', 'AI 추론 서비스가 준비되지 않았습니다')} && !${exists(`${results} li`)}`)
  await evaluate('window.topicSmoke.failure = null')
  await submit()
  await check('다시 제출한 검색 회복', `${contains(results, '코사인')} && ${exists(`${results} li`)}`)
  const submitted = (await evaluate('window.topicSmoke.requests')).filter(row => row.method === 'POST').length
  await click(button('Topic 갱신'))
  await check('검색 갱신은 이전 결과를 제거하고 검색어를 유지', `!${exists(`${results} li`)} && ${element(`${search} input`)}?.value === ${JSON.stringify(query)}`)
  assert.equal((await evaluate('window.topicSmoke.requests')).filter(row => row.method === 'POST').length, submitted)
  pass('갱신 중 자동 검색 POST 없음')

  await evaluate('window.topicSmoke.rotate()')
  await submit()
  await check('검색 409 회복 뒤 검색어 보존과 결과 제거', `${contains(metadata, 'bbbbbbbbbb')} && !${exists(`${results} li`)} && ${element(`${search} input`)}?.value === ${JSON.stringify(query)}`)
  const afterSearchConflict = await evaluate('window.topicSmoke.requests')
  assert.equal(afterSearchConflict.filter(row => row.method === 'POST').length, submitted + 1)
  assert.equal(afterSearchConflict.filter(row => row.method === 'POST').at(-1).status, 409)
  pass('검색 게시물이 바뀌어도 POST 자동 재시도 없음')

  await scenario('search-barrier', '/topics/search')
  await check('연속 409 시험용 검색 기준 준비', exists(metadata))
  await evaluate('window.topicSmoke.rotate(); window.topicSmoke.rejectRecovery = true')
  await submit()
  await check('연속 409는 수동 갱신으로 전환', `!${exists(metadata)} && ${exists('[data-testid="topic-snapshot-changed"]')} && Boolean(${button('Topic 갱신')}) && !${button('Topic 갱신')}?.disabled`)
  const stopped = await evaluate('window.topicSmoke.requests.length')
  await evaluate('window.topicSmoke.fireRefresh()')
  await evaluate('new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
  assert.equal(await evaluate('window.topicSmoke.requests.length'), stopped, 'Polling must wait for manual recovery')
  await evaluate('window.topicSmoke.rejectRecovery = false')
  await click(button('Topic 갱신'))
  await check('연속 409 뒤 수동으로만 검색 기준 회복', `${contains(metadata, 'bbbbbbbbbb')} && !${exists(`${results} li`)}`)
}

async function blockedDemo() {
  await viewport(1440, 1000)
  for (const path of ['/topics', '/topics/topic-blocked', '/topics/search', '/topics/candidates', '/pipeline/documents']) {
    await navigate(path)
    await check('기본 빌드 합성 Topic 차단', `${contains('main', '게시된 실제 분석 데이터가 없습니다')} && !${exists(demo)} && !${exists(metadata)}`)
  }
  assert.deepEqual(apiRequests(), [])
  await screenshot('topic-no-demo', 1440, 1000)
}

function summarize(samples) {
  function statistics(values) {
    if (!values.length) return null
    const sorted = [...values].sort((left, right) => left - right)
    const percentile = fraction => Number(sorted[Math.ceil(sorted.length * fraction) - 1].toFixed(2))
    return { count: sorted.length, minMs: percentile(0.01), p50Ms: percentile(0.5), p95Ms: percentile(0.95) }
  }
  const output = {}
  for (const name of new Set(samples.map(row => row.name))) {
    const matching = samples.filter(row => row.name === name)
    const apiRtt = matching.flatMap(row => row.apiRtt ?? [])
    const endpointRtt = {}
    for (const path of new Set(apiRtt.map(row => row.path))) {
      endpointRtt[path] = statistics(apiRtt.filter(row => row.path === path).map(row => row.rttMs))
    }
    output[name] = {
      ...statistics(matching.map(row => row.domMs)), endpointRtt,
      postResponseDom: statistics(matching.flatMap(row => row.postResponseDomMs == null ? [] : [row.postResponseDomMs])),
    }
  }
  return output
}

try {
  for (const domain of ['Page', 'Runtime', 'Network']) await send(`${domain}.enable`)
  await send('Page.setLifecycleEventsEnabled', { enabled: true })
  await send('Page.addScriptToEvaluateOnNewDocument', { source: 'performance.setResourceTimingBufferSize(4000)' })
  if (regression) {
    let fixture
    if (!['candidates', 'operations', 'documents', 'singletons'].includes(mode)) {
      const first = await json(origin, `${api}?limit=1&sort=trend`)
      assert.equal(first.dataset, 'mock')
      const topic = first.data.items[0]?.topic_id
      assert.ok(topic, 'The synthetic browser fixture must contain a Topic')
      fixture = { first, topic }
    }
    await viewport(1440, 1000)
    await regression.run({ origin, fixture, send, evaluate, navigate, check, pass, element, exists, contains,
      button, click, choose, key, submit, json, refParts, apiRequests, responseJson, screenshot,
      allRequests: () => [...requests.values()] })
  } else if (mode === 'http') await httpBrowser()
  else if (mode === 'controlled') await controlledBrowser()
  else await blockedDemo()
  assert.deepEqual(exceptions, [], 'Unhandled browser exceptions')
  assert.deepEqual(consoleErrors, [], 'Browser console errors')
} catch (error) {
  report.failure = String(error)
  throw error
} finally {
  report.summary = summarize(report.samples)
  report.exceptions = exceptions
  report.consoleErrors = consoleErrors
  await writeFile(resolve(folder, `topic-${mode}.json`), `${JSON.stringify(report, null, 2)}\n`)
  socket.close()
  await fetch(`${debug}/json/close/${tab.id}`).catch(() => {})
}
