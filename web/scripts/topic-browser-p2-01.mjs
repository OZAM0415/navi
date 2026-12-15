import assert from 'node:assert/strict'

const searchPath = '/topics/search'
const apiPath = '/api/v1/topics/search'
const field = '[data-testid="topic-search-form"] input[aria-label="Topic ID"]'
const results = '[data-testid="topic-search-results"]'
const genericLink = `.topic-header a[href="${searchPath}"]`
const scopedPath = topicId => `${searchPath}?topic=${encodeURIComponent(topicId)}`
const settlePaint = 'new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))'

// Hold the real response bytes after the server finishes. Deliver the bytes even
// after the app aborts, so the result boundary must reject obsolete work as well.
function holdRealSearch() {
  const upstream = window.fetch.bind(window)
  window.searchProbe = []
  window.fetch = async (input, init) => {
    if (new URL(input, location.href).pathname !== '/api/v1/topics/search' || init?.method !== 'POST') return upstream(input, init)
    const row = { body: JSON.parse(init.body), signal: init.signal }
    const index = window.searchProbe.push(row) - 1
    const response = await upstream(input, init)
    row.status = response.status
    if (index !== 0) return response
    const body = await response.arrayBuffer()
    return new Promise(resolve => {
      row.release = () => {
        row.released = true
        resolve(new Response(body, { status: response.status, headers: response.headers }))
      }
    })
  }
}

function holdControlledSearch(sample) {
  const upstream = window.fetch.bind(window)
  window.searchProbe = []
  window.fetch = (input, init) => {
    const url = new URL(input, location.href)
    if (url.pathname !== '/api/v1/topics/search' || init?.method !== 'POST') return upstream(input, init)
    return new Promise((resolve, reject) => {
      const body = JSON.parse(init.body)
      const row = { body, signal: init.signal, reject: () => reject(new Error('Obsolete synthetic search rejection')) }
      row.resolve = title => {
        const response = structuredClone(sample)
        response.data.matches[0].document.title = title
        resolve(Response.json(response))
      }
      row.conflict = () => resolve(Response.json({ error: { code: 'topic_snapshot_changed' } }, { status: 409 }))
      window.searchProbe.push(row)
    })
  }
}

// The router consumes popstate on same-document history changes, including when
// only a query changes. This creates a second testable scope without changing UI.
function changeScope(path) {
  const state = { ...history.state, current: path, position: (history.state?.position ?? 0) + 1 }
  history.pushState(state, '', path)
  window.dispatchEvent(new PopStateEvent('popstate', { state }))
}

async function actual(context) {
  const { fixture, evaluate, navigate, check, element, exists, button, click, submit, apiRequests, pass } = context
  await navigate(`/topics/${encodeURIComponent(fixture.topic)}`)
  await check('P2-01 실제 Topic 상세 준비', exists('[data-testid="topic-timeline"] canvas'))
  await click(button('관련 문서', '[data-testid="topic-detail"]'))
  const detailLink = '[data-testid="topic-documents"] a[href^="/topics/search?topic="]'
  await check('P2-01 상세의 Topic 검색 링크', exists(detailLink))
  await click(element(detailLink))
  await check('P2-01 검색에 상세에서 고른 범위 반영', `${element(field)}?.value === ${JSON.stringify(fixture.topic)}`)

  await evaluate(`(${holdRealSearch})()`)
  const start = apiRequests().filter(call => call.method === 'POST').length
  await submit()
  await check('P2-01 범위 검색이 실제 HTTP 200을 받은 뒤 보류', 'window.searchProbe[0]?.status === 200 && !!window.searchProbe[0].release')
  assert.equal(await evaluate('window.searchProbe[0].body.topic_id'), fixture.topic)
  const timeOrigin = await evaluate('performance.timeOrigin')
  await click(element(genericLink))
  await check('P2-01 경로 쿼리만 바꾼 일반 검색 이동', `location.pathname === ${JSON.stringify(searchPath)} && location.search === ''`)
  assert.deepEqual(await evaluate(`({ topic: ${element(field)}?.value, aborted: window.searchProbe[0].signal.aborted, timeOrigin: performance.timeOrigin })`),
    { topic: '', aborted: true, timeOrigin }, 'Generic navigation must clear scope and abort the real scoped request in the same document')
  await evaluate('window.searchProbe[0].release()')
  await evaluate(settlePaint)
  assert.equal(await evaluate(`window.searchProbe[0].released && !${exists(`${results} li`)}`), true)
  assert.equal(apiRequests().filter(call => call.method === 'POST').length, start + 1, 'Scope changes must not issue a POST')
  pass('P2-01 실제 범위 응답이 늦게 도착해도 결과 미표시')

  await submit()
  await check('P2-01 일반 범위의 명시 검색만 실제 결과 표시', `window.searchProbe[1]?.status === 200 && ${exists(`${results} li`)}`)
  const body = await evaluate('window.searchProbe[1].body')
  assert.equal(Object.hasOwn(body, 'topic_id'), false)
  const posts = apiRequests().filter(call => call.method === 'POST').slice(start)
  assert.deepEqual(posts.map(call => call.status), [200, 200])
}

async function controlled(context) {
  const { origin, fixture, evaluate, navigate, check, element, exists, contains, submit, json, refParts, pass } = context
  const topicA = fixture.topic
  const topicB = 'topic-browser-synthetic-b'
  const sample = await json(origin, apiPath, { method: 'POST', body: { target: 'documents', query: '합성 산업 동향', ...refParts(fixture.first) } })
  assert.ok(sample.data.matches.length, 'The real fixture must contain a result to use in controlled responses')
  await navigate(searchPath)
  await check('P2-01 제어용 일반 검색 준비', `${element(field)}?.value === '' && ${exists('button[type="submit"]:enabled')}`)
  const timeOrigin = await evaluate('performance.timeOrigin')
  await evaluate(`(${holdControlledSearch})(${JSON.stringify(sample)})`)

  async function scope(topic) {
    await evaluate(`(${changeScope})(${JSON.stringify(scopedPath(topic))})`)
    await check('P2-01 같은 문서에서 새 범위와 초기 화면 반영', `${element(field)}?.value === ${JSON.stringify(topic)} && !${exists(`${results} li`)} && performance.timeOrigin === ${timeOrigin}`)
  }
  async function begin(index, topic) {
    await submit()
    await check('P2-01 명시 제출의 새 요청 보류', `window.searchProbe.length === ${index + 1} && ${exists(`${results} [aria-busy="true"]`)}`)
    assert.equal(await evaluate(`window.searchProbe[${index}].body.topic_id`), topic)
  }
  async function ignoreOlder(index, action) {
    assert.equal(await evaluate(`window.searchProbe[${index}].signal.aborted`), true)
    await evaluate(`window.searchProbe[${index}].${action}`)
    await evaluate(settlePaint)
    assert.equal(await evaluate(exists(`${results} [aria-busy="true"]`)), true, 'Superseded handlers must leave the latest request loading')
    assert.equal(await evaluate(exists(`${results} li`)), false)
    pass('P2-01 이전 완료·실패 뒤 최신 검색의 로딩 유지')
  }

  await begin(0, undefined)
  await scope(topicA)
  await begin(1, topicA)
  await ignoreOlder(0, 'reject()')
  await evaluate("window.searchProbe[1].resolve('Synthetic active scope A')")
  await check('P2-01 일반 → Topic A의 현재 결과', contains(results, 'Synthetic active scope A'))

  await begin(2, topicA)
  await scope(topicB)
  await begin(3, topicB)
  await ignoreOlder(2, "resolve('Synthetic retired scope A')")
  await evaluate("window.searchProbe[3].resolve('Synthetic active scope B')")
  await check('P2-01 Topic A → Topic B의 현재 결과만 표시', `${contains(results, 'Synthetic active scope B')} && !${contains(results, 'Synthetic retired scope A')}`)

  await begin(4, topicB)
  await evaluate('window.searchProbe[4].conflict()')
  await check('P2-01 409의 게시물 재시작 뒤에도 현재 범위 유지',
    `${exists('[data-testid="topic-snapshot-changed"]')} && ${element(field)}?.value === ${JSON.stringify(topicB)} && !${exists(`${results} li`)}`)
  assert.equal(await evaluate('window.searchProbe.length'), 5, 'Search 409 must not resubmit the POST')
}

export async function run(context) {
  await actual(context)
  await controlled(context)
}
