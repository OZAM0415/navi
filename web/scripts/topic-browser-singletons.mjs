import assert from 'node:assert/strict'

const list = '[data-testid="singleton-topics"]'
const detail = '[data-testid="singleton-topic-detail"]'
const metadata = '[data-testid="topic-metadata"]'
const api = '/api/v2/topics'

export async function run({ origin, navigate, check, exists, contains, element, click, json, refParts, allRequests, screenshot }) {
  const first = await json(origin, api)
  const representative = first.data.items[0]
  assert.equal(first.dataset, 'real')
  assert.deepEqual(first.features, {})
  assert.ok(first.data.total > 0)
  assert.ok(first.data.items.every(item => item.document_count === 1))
  const detailPath = `${api}/${representative.topic_id}`
  const expected = refParts(first)
  const entry = await json(origin, `${detailPath}?${new URLSearchParams(expected)}`)
  const article = entry.data.documents[0]
  const title = representative.representative_title
  assert.ok(title?.includes('합성'), 'Screenshots must use a synthetic fixture')
  const link = `${list} a[href="/topics/revision/${representative.topic_id}"]`

  await navigate('/topics')
  await check('게시된 단일 기사 Topic 목록과 건수를 표시', `${contains(list, title)} && ${contains(list, `총 ${first.data.total}개`)}`)
  await check('목록에 출처와 소속 기사 수 표시', `${contains(list, article.source)} && ${contains(list, '1건')}`)
  await click(element(`${list} details summary`))
  await check('확인 가능한 Catalog·Gold 세대', `${contains(list, first.topic_catalog_generation)} && ${contains(list, first.topic_gold_generation)}`)
  await screenshot('r01b-synthetic-real-list', 1440, 900)

  await click(element(link))
  await check('정확한 문서와 리비전 및 게시 세대를 상세에 표시', `${contains(detail, title)} && ${contains(detail, article.doc_id)}
    && ${contains(detail, article.revision_id)} && ${exists(metadata)}`)
  const detailRequest = allRequests().find(request => new URL(request.url).pathname === detailPath && request.status === 200)
  assert.ok(detailRequest)
  for (const [key, value] of Object.entries(expected)) {
    assert.equal(new URL(detailRequest.url).searchParams.get(key), value)
  }
  assert.equal(detailRequest.cacheControl, 'no-store')
  const articleLink = `${detail} .topic-records a`
  if (article.canonical_url) {
    await check('허용된 원문 링크는 게시 응답과 일치', `${element(articleLink)}?.href === ${JSON.stringify(article.canonical_url)}`)
  } else await check('표시 미허용 원문 링크 숨김', `!${exists(articleLink)}`)
  assert.ok(allRequests().every(request => !/^(?:\/api\/v2\/topics\/[^/]+\/|\/api\/v1\/topics\/search)/.test(new URL(request.url).pathname)))
  await screenshot('r01b-synthetic-real-detail', 1440, 900)

  await click(element('aside a[href="/pipeline/documents"]'))
  const documents = '[data-testid="pipeline-documents"]'
  await check('기존 R01a 화면에서 같은 정확한 기사 리비전 조회', `${contains(documents, article.doc_id)} && ${contains(documents, article.revision_id)}`)
  await navigate('/topics/confirmed')
  await check('기존 확정 Topic 화면을 별도로 유지', exists('[data-testid="topic-list"]'))
}
