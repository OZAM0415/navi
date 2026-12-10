import assert from 'node:assert/strict'

const status = '/api/v1/operations/status'
const topic = '/api/v1/topics'
const selector = name => `[data-testid="operations-${name}"]`

export async function run({
  origin, send, evaluate, navigate, check, pass, element, exists, contains, button, click, allRequests, screenshot,
}) {
  const response = await fetch(`${origin}${status}`)
  const profile = process.env.NABI_OPERATIONS_BROWSER_PROFILE || 'real'
  if (profile === 'preview' || profile === 'mock') {
    assert.equal(response.status, 404)
    if (profile === 'preview') {
      await send('Page.navigate', { url: `${origin}/` })
      await check('격리 Real Preview의 기존 기본 경로', `location.pathname === '/topics'
        && ${exists('[data-testid="topic-real-preview-banner"]')} && !${exists('aside a[href="/status"]')}`)
      await navigate('/topics/search')
      await check('격리 Real Preview 기존 검색 차단', contains('main', '실제 데이터 미리보기의 질의 임베딩은 비활성'))
    } else {
      await navigate('/')
      await check('Mock 기본 Event 경로 보존', `location.pathname === '/' && ${exists('aside nav a[href="/"]')}`)
      await navigate('/status')
      await check('Mock 기존 Event 기반 상태 화면 보존', `${contains('main', '서비스 준비 상태')} && !${exists('[data-testid="operations-status"]')}`)
    }
    return
  }
  assert.equal(response.status, 200)
  const production = await response.json()
  assert.equal(production.dataset, 'real')
  const rows = Object.fromEntries(production.components.map(row => [row.name, row]))
  assert.equal(rows.topic_serving.state, 'healthy')
  assert.equal(rows.event_serving.state, 'pending')
  assert.equal(rows.industry_gold.state, 'disabled')

  await send('Page.navigate', { url: `${origin}/` })
  await check('실제 모드 기본 경로와 Topic 우선 메뉴', `location.pathname === '/topics'
    && ${contains('main h1', 'Topic 대시보드')}
    && document.querySelector('aside nav a')?.getAttribute('href') === '/topics'`)
  await check('확정 Topic과 미리보기 후보를 구분', `${contains('main', '확정 Topic')} && ${contains('main', 'Topic 후보')}
    && ${exists('[data-testid="topic-candidate-overview"] a[href="/topics/candidates"]')}`)
  await check('비활성 산업 필터와 사유', `${contains('[data-testid="topic-operation-features"]', '산업 분석 입력이 설정되지 않았습니다')}
    && document.querySelector('input[aria-label="산업 코드"]')?.disabled === true`)
  if (!rows.topic_serving.counts.topics) {
    await check('분석 문서가 있으나 확정 Topic이 0개인 정상 목록', contains('main', '이 게시물의 확정 Topic은 0개입니다.'))
    await check('실제 합성 HTTP 후보와 그룹 문서 수', `${exists('[data-testid="topic-candidate-overview"] tbody tr')}
      && ${contains('[data-testid="topic-candidate-overview"]', '3건')}`)
    await screenshot('operations-topic-home', 1440, 1000)
    await screenshot('operations-topic-home-mobile', 390, 844, true)
  } else {
    await check('확정 Topic 목록 준비', exists('[data-testid="topic-list"] tbody a[href^="/topics/"]'))
    await click(element('[data-testid="topic-list"] tbody a[href^="/topics/"]'))
    await check('Topic 상세 산업 탭', exists('[data-testid="topic-detail"] .topic-tabs'))
    await click(button('산업 관계'))
    await check('비활성 상세 탭의 사유', contains('[data-testid="topic-industries"]', '산업 분석 입력이 설정되지 않았습니다'))
    assert.ok(!allRequests().some(call => new URL(call.url).pathname.endsWith('/industries')), 'Disabled industry tab made a graph request')
    pass('비활성 산업 그래프 요청 차단')
  }
  assert.ok(!allRequests().some(call => ['/api/v1/status', '/ready'].includes(new URL(call.url).pathname)))
  pass('Topic 기본 화면의 Event 상태 요청 없음')

  await navigate('/topics/search')
  await check('비활성 검색은 사유를 표시하고 검색 폼을 숨김', `${contains('main', '웹의 실제 질의가 비활성화되어 있습니다')}
    && !${exists('[data-testid="topic-search-form"]')}`)
  assert.ok(!allRequests().some(call => call.method === 'POST' && new URL(call.url).pathname === `${topic}/search`))
  pass('비활성 검색 POST 차단')

  await navigate('/status')
  await check('Backend, Topic Serving과 Event Serving을 독립 표시', `${contains(selector('backend'), '정상')}
    && ${contains(selector('topic_serving'), '활성 게시 메타데이터')} && ${contains(selector('event_serving'), '대기')}`)
  await check('운영 원장의 시각과 GPU 미확인 표시', `${contains('[data-testid="operations-jobs"]', '마지막 성공')}
    && ${contains(selector('gpu'), '미확인')}`)
  const observed = `performance.getEntriesByName(location.origin + ${JSON.stringify(status)}).length`
  const checks = await evaluate(observed)
  await click(button('갱신'))
  await check('운영 상태 수동 갱신 완료', `${observed} > ${checks} && ${exists('[data-testid="operations-status"] .page-heading button:enabled')}`)
  assert.ok(allRequests().some(call => new URL(call.url).pathname === status && call.status === 200 && call.cacheControl === 'no-store'))
  assert.ok(!allRequests().some(call => ['/api/v1/status', '/ready'].includes(new URL(call.url).pathname)))
  pass('운영 상태 프록시 HTTP와 Event 상태 호출 분리')
  await screenshot('operations-status', 1440, 1000)
  await check('기존 Event 대시보드 경로 접근 가능', exists('aside a[href="/event-dashboard"]'))
  await click(element('aside a[href="/event-dashboard"]'))
  await check('별도 Event 대시보드 이동', "location.pathname === '/event-dashboard' && !!document.querySelector('main h1')")
  assert.equal(await evaluate("location.pathname"), '/event-dashboard')
}
