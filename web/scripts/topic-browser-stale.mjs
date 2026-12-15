import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'

const api = '/api/v1/topics'
const list = '[data-testid="topic-list"]'
const detail = '[data-testid="topic-detail"]'
const timeline = '[data-testid="topic-timeline"] canvas'
const documents = '[data-testid="topic-documents"]'
const industry = '[data-testid="topic-industries"]'
const graph = '[data-testid="topic-industry-graph"]'
const dialog = '.topic-graph-dialog[open]'
const metadata = '[data-testid="topic-metadata"]'
const warning = '[data-testid="topic-stale"][role="status"]'
const pageWarning = `.topic-session ${warning}`
const dialogWarning = `${dialog} ${warning}`
const results = '[data-testid="topic-search-results"]'
const searchField = '[data-testid="topic-search-form"] input[aria-label="검색 문장"]'
const nextPage = 'button[aria-label="다음 페이지"]:enabled'
const listLimit = 20
const settlePaint = 'new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))'

function holdTopicResponses() {
  const upstream = window.fetch.bind(window)
  window.staleProbe = []
  window.fetch = (input, init) => {
    const url = new URL(input, location.href)
    if (url.pathname !== '/api/v1/topics' && !url.pathname.startsWith('/api/v1/topics/')) return upstream(input, init)
    const method = init?.method ?? 'GET'
    const fields = init?.body ? JSON.parse(init.body) : Object.fromEntries(url.searchParams)
    return new Promise(resolve => {
      window.staleProbe.push({
        path: url.pathname, method, fields, signal: init.signal,
        complete: (body, status) => resolve(Response.json(body, { status, headers: { 'Cache-Control': 'no-store' } })),
      })
    })
  }
}

function responses({ check, evaluate }, generation) {
  let next = 0
  async function receive(path, { method = 'GET', publication, fields = {} } = {}) {
    const index = next++
    await check(`stale 요청 ${index + 1} · ${method} ${path}`, `window.staleProbe?.length > ${index}`)
    const entry = `window.staleProbe[${index}]`
    const request = await evaluate(`(({ path, method, fields }) => ({ path, method, fields }))(${entry})`)
    assert.equal(request.path, path)
    assert.equal(request.method, method)
    assert.equal(request.fields.serving_generation, publication ? generation : undefined)
    assert.equal(request.fields.serving_publication, publication)
    for (const [field, value] of Object.entries(fields)) assert.equal(request.fields[field], value)
    return {
      complete: (body, status = 200) => evaluate(`${entry}.complete(${JSON.stringify(body)}, ${status})`),
      aborted: () => evaluate(`${entry}.signal.aborted`),
    }
  }
  return { receive, count: () => evaluate('window.staleProbe.length') }
}

function withPublication(sample, serving_publication, stale) {
  return { ...structuredClone(sample), serving_publication, stale }
}

function listPage(sample, publication, stale, topicId, offset = 0) {
  const response = withPublication(sample, publication, stale)
  response.data.limit = listLimit
  response.data.offset = offset
  response.data.total = 61
  response.data.items[0].topic_id = topicId
  return response
}

function searchResult(sample, publication, stale, title) {
  const response = withPublication(sample, publication, stale)
  response.data.matches[0].document.title = title
  return response
}

function feature(caption, value) {
  return `[...document.querySelectorAll(${JSON.stringify(`${metadata} > div`)})]
    .find(row => row.firstElementChild?.textContent === ${JSON.stringify(caption)})
    ?.lastElementChild?.innerText.includes(${JSON.stringify(value)})`
}

async function listCase(context, samples, publication) {
  const { navigate, check, element, exists, contains, click, button, evaluate } = context
  const { receive } = responses(context, samples.list.serving_generation)
  const page = (stale, id, index = 0) => listPage(samples.list, publication, stale, id, index * listLimit)
  const first = 'topic-stale-list-anchor'
  const second = 'topic-stale-list-page'
  const third = 'topic-fresh-list-page'

  await navigate('/topics')
  await (await receive(api)).complete(page(false, first))
  await check('목록의 정상 기준 응답에 stale 없음', `${contains(list, first)} && !${exists(pageWarning)}`)

  await click(element(nextPage))
  const stalePage = await receive(api, { publication, fields: { offset: String(listLimit) } })
  await stalePage.complete(page(true, second, 1))
  await check('같은 게시물의 stale 목록 조각과 경고 표시', `${contains(list, second)} && ${exists(pageWarning)}`)

  await click(element(nextPage))
  const freshPage = await receive(api, { publication, fields: { offset: String(2 * listLimit) } })
  await check('목록의 새 페이지 요청 중 이전 stale 조각과 경고 제거', `!${contains(list, second)} && !${exists(pageWarning)}`)
  await freshPage.complete(page(false, third, 2))
  await check('정상 목록 조각에는 이전 stale 상태가 남지 않음', `${contains(list, third)} && !${exists(pageWarning)}`)

  await click(button('Topic 갱신'))
  await (await receive(api, { publication })).complete(page(true, first))
  const afterRefresh = await receive(api, { publication, fields: { offset: String(2 * listLimit) } })
  await afterRefresh.complete(page(false, third, 2))
  await check('stale 기준 응답과 정상 목록 조각이 함께 쓰이면 경고 유지',
    `${contains(list, third)} && ${exists(pageWarning)} && ${exists(metadata)}`)
  assert.equal(await evaluate(`${element(metadata)}.querySelector('dd[title="${publication}"]')?.title`), publication)
}

async function detailCase(context, samples, publication) {
  const { navigate, check, element, exists, contains, click, button } = context
  const { receive } = responses(context, samples.detail.serving_generation)
  const topic = samples.detail.data.topic_id
  const path = `${api}/${encodeURIComponent(topic)}`
  const sample = (kind, stale) => withPublication(samples[kind], publication, stale)

  await navigate(`/topics/${encodeURIComponent(topic)}`)
  await (await receive(path)).complete(sample('detail', false))
  await (await receive(`${path}/timeline`, { publication })).complete(sample('timeline', true))
  await check('같은 게시물의 stale 시계열과 기준 메타데이터 표시',
    `${exists(timeline)} && ${exists(pageWarning)} && ${feature('산업', '준비 완료')}`)

  await click(button('관련 문서', detail))
  const documentRead = await receive(`${path}/documents`, { publication })
  await check('상세 탭 이동 즉시 이전 시계열과 stale 경고 제거', `!${exists(timeline)} && !${exists(pageWarning)}`)
  const documentResult = sample('documents', false)
  documentResult.data.items[0].title = 'Synthetic fresh detail document'
  await documentRead.complete(documentResult)
  await check('정상 문서와 기존 기준의 산업 준비 상태 표시',
    `${contains(documents, 'Synthetic fresh detail document')} && !${exists(pageWarning)} && ${feature('산업', '준비 완료')}`)

  await click(button('산업 관계', detail))
  await (await receive(`${path}/industries`, { publication, fields: { max_hops: '1' } })).complete(sample('industries', false))
  await check('정상 산업 그래프를 전체 화면으로 열 준비', exists(graph))
  await click(button('전체 화면', industry))
  await check('전체 화면의 정상 1홉에서는 stale 경고 없음', `${exists(`${dialog} ${graph}`)} && !${exists(dialogWarning)}`)

  await click(button('2홉', dialog))
  const staleGraph = await receive(`${path}/industries`, {
    publication, fields: { max_hops: '2', node_limit: '100', edge_limit: '500', path_limit: '500' },
  })
  const expanded = sample('industries', true)
  Object.assign(expanded.data, { max_hops: 2, node_limit: 100, edge_limit: 500, path_limit: 500 })
  await staleGraph.complete(expanded)
  await check('열려 있는 전체 화면과 페이지에서 승인된 stale 2홉 경고 표시',
    `${element(`${dialog} ${graph}`)}?.dataset.hops === '2' && ${exists(dialogWarning)} && ${exists(pageWarning)}`)

  await click(button('1홉', dialog))
  const freshGraph = await receive(`${path}/industries`, { publication, fields: { max_hops: '1' } })
  await check('전체 화면을 유지하며 새 홉 요청 즉시 이전 stale 경고 제거',
    `${exists(dialog)} && !${exists(`${dialog} ${graph}`)} && !${exists(dialogWarning)} && !${exists(pageWarning)}`)
  await freshGraph.complete(sample('industries', false))
  await check('정상 1홉 응답에서 전체 화면 stale 경고 없음',
    `${element(`${dialog} ${graph}`)}?.dataset.hops === '1' && !${exists(dialogWarning)} && !${exists(pageWarning)}`)

  await click(button('전체 화면 닫기', dialog))
  await check('기준 갱신 전에 산업 전체 화면 닫힘', `!${exists(dialog)}`)
  await click(button('Topic 갱신'))
  await (await receive(path, { publication })).complete(sample('detail', true))
  await (await receive(`${path}/industries`, { publication, fields: { max_hops: '1' } })).complete(sample('industries', false))
  await check('정상 산업과 stale 상세 기준을 함께 표시할 때 페이지 경고 유지', `${exists(graph)} && ${exists(pageWarning)}`)
  await click(button('전체 화면', industry))
  await check('stale 상세 기준의 경고를 정상 산업의 전체 화면에도 표시', `${exists(`${dialog} ${graph}`)} && ${exists(dialogWarning)}`)
}

async function searchCase(context, samples, publication, replacement) {
  const { navigate, check, element, exists, contains, submit, evaluate } = context
  const { receive, count } = responses(context, samples.list.serving_generation)
  const search = (ref = publication) => receive(`${api}/search`, { method: 'POST', publication: ref, fields: { target: 'documents' } })
  const ready = 'button[type="submit"]:enabled'
  const row = `${results} li`

  await navigate('/topics/search')
  await (await receive(api)).complete(withPublication(samples.list, publication, false))
  await check('정상 검색 기준에서 결과와 stale 경고 없음', `${exists(ready)} && !${exists(pageWarning)} && !${exists(row)}`)
  assert.equal(await count(), 1)

  await submit()
  await (await search()).complete(searchResult(samples.search_documents, publication, true, 'Synthetic stale search hit'))
  await check('같은 게시물의 stale 검색과 선택 기능 상태 표시',
    `${contains(results, 'Synthetic stale search hit')} && ${exists(pageWarning)} && ${feature('검색', '준비 완료')}`)
  const term = await evaluate(`${element(searchField)}.value`)

  await submit()
  const obsolete = await search()
  await check('새 검색이 직전 stale 결과와 선택 기능 상태를 정리',
    `!${exists(row)} && !${exists(pageWarning)} && ${feature('검색', '미평가')}`)
  await submit()
  const current = await search()
  assert.equal(await obsolete.aborted(), true)
  await current.complete(searchResult(samples.search_documents, publication, false, 'Synthetic current search hit'))
  await check('정상 최신 검색에서 이전 stale 경고 없음', `${contains(results, 'Synthetic current search hit')} && !${exists(pageWarning)}`)
  await obsolete.complete(searchResult(samples.search_documents, publication, true, 'Synthetic obsolete search hit'))
  await evaluate(settlePaint)
  await check('취소된 stale 응답이 최신 결과와 경고를 바꾸지 않음',
    `${contains(results, 'Synthetic current search hit')} && !${contains(results, 'Synthetic obsolete search hit')} && !${exists(pageWarning)}`)

  await submit()
  await (await search()).complete({ error: { code: 'topic_snapshot_changed' } }, 409)
  await (await receive(api)).complete(withPublication(samples.list, replacement, true))
  await check('409 뒤 새 stale 기준을 표시하고 결과 제거와 검색어 보존',
    `${exists('[data-testid="topic-snapshot-changed"]')} && ${exists(pageWarning)} && !${exists(row)}
      && ${exists(ready)} && ${element(searchField)}.value === ${JSON.stringify(term)}`)
  assert.equal(await count(), 6, 'Recovery must issue only one anchor GET and no search POST')

  await submit()
  await (await search(replacement)).complete(searchResult(samples.search_documents, replacement, false, 'Synthetic replacement search hit'))
  await check('정상 검색 결과가 새 stale 기준 응답의 경고를 지우지 않음',
    `${contains(results, 'Synthetic replacement search hit')} && ${exists(pageWarning)} && ${feature('검색', '준비 완료')}`)
}

export async function run(context) {
  const captures = JSON.parse(await readFile(new URL('../../contracts/api/topic_examples/http.json', import.meta.url), 'utf8'))
  const kinds = ['list', 'detail', 'timeline', 'documents', 'industries', 'search_documents']
  const samples = Object.fromEntries(kinds.map(kind => [kind, captures[kind].response.json]))
  const generation = samples.list.serving_generation
  const publication = `${generation}-${'a'.repeat(32)}`
  const replacement = `${generation}-${'b'.repeat(32)}`
  const { identifier } = await context.send('Page.addScriptToEvaluateOnNewDocument', { source: `(${holdTopicResponses})()` })
  try {
    await listCase(context, samples, publication)
    await detailCase(context, samples, publication)
    await searchCase(context, samples, publication, replacement)
  } finally {
    await context.send('Page.removeScriptToEvaluateOnNewDocument', { identifier })
  }
}
