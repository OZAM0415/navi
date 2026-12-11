import assert from 'node:assert/strict'

const endpoint = '/api/v1/topics/documents'
const route = '/pipeline/documents'
const page = '[data-testid="pipeline-documents"]'
const records = `${page} .topic-records > li`
const next = `${page} button[aria-label="다음 페이지"]`
const previous = `${page} button[aria-label="이전 페이지"]`

export async function run(context) {
  const { origin, navigate, evaluate, check, contains, exists, element, click, button,
    json, refParts, apiRequests, responseJson, screenshot, pass } = context
  const limit = 20
  const first = await json(origin, `${endpoint}?limit=${limit}`)
  const real = first.dataset === 'real'
  assert.ok(first.data.total > 0)
  assert.equal((await json(origin, '/api/v1/topics')).data.total, 0)
  const article = first.data.items[0]

  await navigate(real ? '/topics' : '/')
  await check('기본 메뉴에 수집 문서 탐색 표시', exists(`.navigation a[href="${route}"]`))
  await click(element(`.navigation a[href="${route}"]`))
  const demo = exists('[data-testid="topic-demo-banner"]')
  await check('확정 Topic 0개 게시물에서도 기사와 세대 표시',
    `location.pathname === '${route}' && ${real ? `!${demo}` : demo}
     && ${contains(page, article.doc_id)} && ${contains(page, article.revision_id)}
     && ${contains(`${page} .panel-head`, `총 ${first.data.total}건`)} && ${exists('[data-testid="topic-metadata"]')}`)
  if (article.title) await check('API가 제공한 제목 표시', contains(page, article.title))
  if (article.canonical_url) await check('API가 제공한 원문 링크와 일치',
    `[...${element(page)}.querySelectorAll('li a')].some(link => link.getAttribute('href') === ${JSON.stringify(article.canonical_url)})`)
  if (real) return

  assert.ok(first.data.total > limit && first.data.total <= limit * 2)
  const reference = refParts(first)
  const nextPage = await json(origin, `${endpoint}?${new URLSearchParams({ ...reference, limit, offset: limit })}`)
  const firstId = article.doc_id
  const lastId = nextPage.data.items.at(-1).doc_id
  assert.equal(await evaluate(`document.querySelectorAll(${JSON.stringify(records)}).length`), limit)
  await screenshot('r01a-documents-mobile', 390, 844, true)
  await screenshot('r01a-documents-first', 1440, 1000)

  await click(element(next))
  await check('다음 페이지는 같은 게시물의 나머지 기사만 표시', `${contains(page, lastId)} && !${contains(page, firstId)}`)
  const read = apiRequests().find(request => {
    const url = new URL(request.url)
    return url.pathname === endpoint && url.searchParams.get('offset') === String(limit) && request.status === 200
  })
  assert.ok(read)
  for (const [key, value] of Object.entries(reference)) assert.equal(new URL(read.url).searchParams.get(key), value)
  assert.equal(read.cacheControl, 'no-store')
  assert.deepEqual(await responseJson(read), nextPage)
  pass('실제 동일 출처 HTTP에서 페이지 참조·응답·캐시 계약 확인')
  await screenshot('r01a-documents-next', 1440, 1000)

  await click(element(previous))
  await check('이전 페이지로 복귀', contains(page, firstId))
  const override = (body, status, once = false) => evaluate(`(() => {
    const native = window.r01aNativeFetch ??= window.fetch.bind(window);
    window.fetch = (input, init) => {
      if (new URL(input, location.origin).pathname !== '${endpoint}') return native(input, init);
      if (${once}) window.fetch = native;
      return Promise.resolve(Response.json(${JSON.stringify(body)}, { status: ${status} }));
    };
  })()`)

  await override({ error: { code: 'topic_snapshot_changed' } }, 409, true)
  await click(element(next))
  await check('게시물 변경에 첫 페이지로 돌아가 이전 결과 제거',
    `${exists('[data-testid="topic-snapshot-changed"]')} && ${contains(page, firstId)} && !${contains(page, lastId)}`)

  await override({ ...first, data: { limit, offset: 0, total: 0, items: [] } }, 200)
  await click(button('새로고침', page))
  await check('정상 0건과 기존 결과 제거', `${contains(page, '조회 가능한 수집 문서가 없습니다 · 0건')} && !${exists(records)}`)
  await screenshot('r01a-documents-empty', 1440, 1000)

  await override({ error: { code: 'topic_serving_not_ready' } }, 503)
  await click(button('새로고침', page))
  await check('게시물 준비 실패는 정상 0건과 구분',
    `${contains(page, '현재 사용할 수 있는 Topic 게시물이 없습니다.')} && !${exists(records)} && !${contains(page, '0건')}`)
  await screenshot('r01a-documents-unavailable', 1440, 1000)

  await override({ ...first, data: { ...first.data, items: [{ ...first.data.items[0], revision_id: null }] } }, 200)
  await click(button('새로고침', page))
  await check('잘못된 기사 응답은 화면에 오류로 표시',
    `${contains(page, '분석 서버 응답이 현재 데이터 계약과 일치하지 않습니다.')} && !${exists(records)}`)
  await evaluate('window.fetch = window.r01aNativeFetch')
  await click(button('새로고침', page))
  await check('정상 기사 목록을 새로고침으로 복구', contains(page, firstId))
}
