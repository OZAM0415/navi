const numeric = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 })
const dates = new Intl.DateTimeFormat('ko-KR', {
  timeZone: 'UTC', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})

export function number(value?: number | null) { return value == null ? '—' : numeric.format(value) }
export function score(value?: number | null) { return value == null ? '—' : value.toFixed(1) }
export function ratio(value?: number | null) { return value == null ? '—' : value.toFixed(3) }
export function percent(value?: number | null) { return value == null ? '—' : `${numeric.format(value * 100)}%` }
export function time(value?: string | null) {
  return value && Number.isFinite(Date.parse(value)) ? dates.format(new Date(value)) : '—'
}
export function generation(value?: string | null) { return value ? value.slice(0, 10) : '—' }
export function externalLink(value?: string | null): string | undefined {
  if (!value) return undefined
  try { const url = new URL(value); return ['https:', 'http:'].includes(url.protocol) ? url.href : undefined }
  catch { return undefined }
}

export const labels: Record<string, string> = {
  ready: '준비 완료', previous: '이전 정상 세대', empty: '데이터 없음', unavailable: '사용 불가',
  rising: '급상승', emerging: '새로 관측', active: '활성', declining: '하락', dormant: '휴면', reactivated: '재활성',
  scored: '분석 완료', insufficient_baseline: '기준선 부족', coverage_incomplete: '수집 범위 부족',
  no_window: '분석 창 없음', observation_only: '수집 관측 기준', observed_zero: '관측 기준선 0건',
  no_mentions: '언급 없음', available: '사용 가능', unverified: '미확인', gold_available: 'Gold 분석 게시',
  blocked_source_rights: '출처 이용 범위 미확인', eligible: '이용 조건 충족', synthetic: '합성 검증',
  historical_probe_stopped: '과거 수집 중단', reported_in_gold: 'Gold에 보고됨',
  ready_to_request: '요청 가능 · 응답 별도 확인', ai_unconfigured: 'AI 연동 미설정', index_unavailable: '검색 인덱스 없음',
  event_time: '사건 발생 시각', published_at: '게시 시각', collected_at: '수집 관측 시각',
  supply_downstream: '공급 방향', demand_upstream: '사용 방향', within_industry: '산업 내 거래', mapped: '매핑됨', no_match: '매핑 없음',
}
export const label = (value?: string | null) => value ? labels[value] ?? value.replaceAll('_', ' ') : '—'
export const colors = (value?: string | null) => value && ['scored', 'ready', 'eligible', 'rising'].includes(value) ? 'success'
  : value && ['active', 'emerging', 'reactivated', 'synthetic'].includes(value) ? 'info'
  : value && ['previous', 'insufficient_baseline', 'blocked_source_rights', 'coverage_incomplete', 'historical_probe_stopped'].includes(value) ? 'warning' : 'muted'

export const messages: Record<string, string> = {
  backend_connection_failed: '분석 서버에 연결하지 못했습니다. 연결이 복구되면 다시 시도해 주세요.',
  operations_status_not_enabled: 'Backend가 응답했으나 실제 운영 상태 조회가 활성화되지 않았습니다.',
  serving_not_ready: '게시된 분석 세대가 아직 준비되지 않았습니다.',
  demo_disabled: '이 배포 환경에 게시된 실제 분석 데이터가 없습니다.',
  request_timeout: '응답 대기 시간이 초과되었습니다. 잠시 후 다시 시도해 주세요.',
  generation_changed: '조회 중 게시 세대가 변경되었습니다. 새 세대를 확인하고 있습니다.',
  invalid_response: '분석 서버 응답이 현재 데이터 계약과 일치하지 않습니다.',
  event_not_found: '해당 사건을 찾을 수 없습니다.',
  invalid_event_id: '사건 주소의 형식이 올바르지 않습니다.',
  industry_not_ready: '현재 세대의 산업 분석이 아직 준비되지 않았습니다.',
  semantic_embedding_unavailable: 'AI 추론 서비스에 연결하지 못해 의미 검색을 사용할 수 없습니다.',
  semantic_search_space_unavailable: '검색 인덱스와 추론 서비스의 모델 계약이 일치하지 않습니다.',
  embedding_unavailable: 'AI 추론 서비스가 준비되지 않았습니다.',
  search_index_not_ready: '현재 세대의 검색 인덱스가 아직 준비되지 않았습니다.',
  search_busy: '검색 요청이 많습니다. 잠시 후 다시 시도해 주세요.',
  invalid_search_query: '검색 문장이 모델의 처리 범위를 넘었습니다. 더 짧은 문장으로 입력해 주세요.',
  topic_serving_not_ready: '현재 사용할 수 있는 Topic 게시물이 없습니다.',
  topic_candidates_unavailable: '현재 사용할 수 있는 Topic 후보 게시물이 없습니다.',
  topic_candidate_snapshot_changed: '후보 게시물이 계속 변경되고 있습니다. 다시 확인해 주세요.',
  topic_not_found: '현재 게시물에서 해당 Topic을 찾을 수 없습니다.',
  topic_snapshot_changed: '게시물이 계속 변경되고 있습니다. 수동으로 다시 확인해 주세요.',
  topic_event_snapshot_changed: '연결에 기록된 정확한 사건 세대를 확인할 수 없습니다.',
  invalid_time_range: '시작일은 종료일보다 앞서야 합니다.',
  search_body_too_large: '검색 요청 크기 한도를 넘었습니다.',
  invalid_request: '입력 범위와 필터 값을 확인해 주세요.',
}
