import assert from 'node:assert/strict'

const candidatePage = '[data-testid="topic-candidates"]'
const endpoint = '/api/v1/topics/candidates'

export async function run(context) {
  const { send, evaluate, navigate, check, contains, exists, click, button, apiRequests, responseJson, screenshot } = context
  await send('Page.bringToFront')
  await navigate('/topics/candidates')
  await check('후보 화면과 확정 Topic 목록 이동', `${exists(candidatePage)} && ${exists(`${candidatePage} a[href="/topics"]`)}`)
  await check('실제 합성 후보 HTTP 렌더링', exists(`${candidatePage} tbody tr`))
  const read = apiRequests().find(row => new URL(row.url).pathname === endpoint)
  assert.equal(read?.method, 'GET')
  assert.equal(read.status, 200)
  assert.equal(read.cacheControl, 'no-store')
  const body = await responseJson(read)
  const first = body.data.items[0]
  const article = first.documents.find(item => item.title && item.url)
  assert.ok(article, 'The synthetic browser fixture must include a permitted article title and link')
  await check('실험 표지와 현재 권리에 적격한 기사 표시', `${contains(candidatePage, '실험 결과')}
    && ${contains(candidatePage, article.title)} && ${exists(`${candidatePage} a[href=${JSON.stringify(new URL(article.url).href)}]`)}
    && Boolean(document.querySelector(${JSON.stringify(`${candidatePage} .demo-banner`)})) === ${body.dataset === 'mock'}`)
  const cells = await evaluate(`[...document.querySelector(${JSON.stringify(`${candidatePage} tbody tr`)}).cells].map(cell => cell.innerText)`)
  assert.deepEqual(cells.slice(1, 4), [String(first.document_count), first.min_similarity.toFixed(3), first.max_similarity.toFixed(3)])
  await screenshot('topic-candidates', 1440, 1000)
  await screenshot('topic-candidates-mobile', 390, 844, true)

  // Delay one controlled response to check that the previous evidence disappears during refresh and stays removed.
  const redacted = { ...body, data: { ...body.data, items: body.data.items.map(item => ({ ...item, documents: [] })) } }
  await evaluate(`(() => {
    const nativeFetch = window.fetch;
    window.fetch = (url, options) => {
      if (new URL(url, location.origin).pathname !== ${JSON.stringify(endpoint)}) return nativeFetch(url, options);
      return new Promise(resolve => {
        window.releaseCandidateRefresh = () => resolve(Response.json(${JSON.stringify(redacted)}));
      });
    };
  })()`)
  await click(button('새로고침', candidatePage))
  await check('갱신 응답 대기 중 이전 기사 제거', `Boolean(window.releaseCandidateRefresh) && !${contains(candidatePage, article.title)}`)
  await evaluate('window.releaseCandidateRefresh()')
  await check('권리 제한 응답에서 제목과 원문 링크 제거', `${contains(candidatePage, '표시 가능한 기사 없음')} && !${contains(candidatePage, article.title)}`)
}
