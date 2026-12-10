import type { ComponentStatus } from './generated/topic-api.ts'

export const operationNames: Record<string, string> = {
  backend: 'Backend 응답', collector: 'Collector', collect: '수집', bronze: 'Bronze', silver: 'Silver',
  gpu: 'GPU AI', embedding: 'Embedding', topic_input: 'Topic Input', topic_candidates: 'Topic Candidate',
  catalog: 'Topic Catalog', gold_capture: 'Gold 입력 고정', gold: 'Topic Gold', topic_gold: 'Topic Gold',
  industry_profiles: '산업 프로파일', industry: '산업 매핑', industry_gold: 'Industry Gold',
  search_export: '검색 스냅샷', search_index: 'FAISS 생성', faiss: 'FAISS', serving: 'Topic 게시',
  topic_serving: 'Topic Serving', event_serving: 'Event Serving', topic_search: 'Topic 검색',
}

export const operationStates: Record<NonNullable<ComponentStatus['state']>, { text: string; tone: string }> = {
  healthy: { text: '정상', tone: 'success' },
  running: { text: '실행 중', tone: 'info' },
  pending: { text: '대기', tone: 'muted' },
  disabled: { text: '비활성', tone: 'muted' },
  blocked: { text: '차단', tone: 'warning' },
  failed: { text: '실패', tone: 'warning' },
  unknown: { text: '미확인', tone: 'muted' },
}

export const operationResults: Record<string, string> = {
  succeeded: '성공', running: '실행 중 기록', skipped: '건너뜀', blocked: '차단',
  failed: '실패', interrupted: '중단',
}

export const operationEvidence: Record<NonNullable<ComponentStatus['evidence']>, string> = {
  response: 'Backend 응답', configuration: '실행 설정', ledger: '마지막 원장 기록',
  publication: '활성 게시 메타데이터', probe: '마지막 GPU 점검', none: '확인 기록 없음',
}

const reasons: Record<string, string> = {
  collection_disabled: '수집이 설정에서 비활성화되어 있습니다.',
  collection_approval_unavailable: '유효한 수집 승인을 확인하지 못했습니다.',
  collection_budget_reached: '승인된 수집 호출 예산에 도달했습니다.',
  collection_rights_unavailable: '현재 수집·저장 이용 권한을 확인하지 못했습니다.',
  collection_recovery_rights_unavailable: '수집 결과를 복구할 현재 권한을 확인하지 못했습니다.',
  collection_response_unverified: '수집 응답의 증거를 검증하지 못했습니다.',
  collection_reservation_unverified: '수집 요청의 원장 기록을 검증하지 못했습니다.',
  previous_collection_unresolved: '이전 수집 시도의 완료 여부를 확인해야 합니다.',
  collection_bronze_unverified: '수집한 Bronze 게시를 검증하지 못했습니다.',
  collection_completion_unavailable: '수집 완료 기록을 읽을 수 없습니다.',
  collection_completion_unverified: '수집 완료 기록이 산출물과 일치하지 않습니다.',
  document_embedding_disabled: '문서 임베딩 실행이 비활성화되어 있습니다.',
  document_gpu_unavailable: '문서 임베딩에 필요한 GPU 준비 점검을 통과하지 못했습니다.',
  profile_gpu_unavailable: '산업 프로파일에 필요한 GPU 준비 점검을 통과하지 못했습니다.',
  gpu_unobserved: 'GPU 준비 점검 기록이 없습니다.',
  gpu_not_ready: 'GPU 서버는 응답했으나 준비되지 않았습니다.',
  gpu_unreachable: '마지막 점검에서 GPU 서버에 연결하지 못했습니다.',
  gpu_model_unverified: 'GPU 응답에서 기대한 CUDA 모델을 확인하지 못했습니다.',
  silver_not_ready: '검증된 Silver 배치를 기다리고 있습니다.',
  silver_integrity_failed: 'Silver의 현재 무결성을 확인하지 못했습니다.',
  spark_active_application: '앞서 실행 중인 Spark 작업을 기다리고 있습니다.',
  spark_unavailable: 'Spark 준비 점검을 통과하지 못했습니다.',
  no_bronze: '처리할 Bronze 입력이 없습니다.',
  gold_capture_not_ready: '현재 입력에 맞는 분석 범위를 기다리고 있습니다.',
  industry_disabled: '산업 분석 입력이 설정되지 않았습니다.',
  industry_not_ready: '현재 세대의 산업 분석을 기다리고 있습니다.',
  industry_inputs_unavailable: '산업 분석 입력을 검증하지 못했습니다.',
  search_disabled: '검색 인덱스 생성이 설정에서 비활성화되어 있습니다.',
  query_not_configured: '실제 질의 임베딩이 설정되지 않았습니다.',
  web_query_disabled: '웹의 실제 질의가 비활성화되어 있습니다.',
  search_export_not_ready: '검색 인덱스용 스냅샷을 기다리고 있습니다.',
  search_export_stale: '검색 스냅샷의 세대가 현재 Gold와 다릅니다.',
  search_export_unverified: '검색 스냅샷의 증거를 검증하지 못했습니다.',
  feature_not_published: '현재 Topic 게시물에 준비된 산출물이 연결되지 않았습니다.',
  feature_unverified: '현재 세대의 선택 기능 산출물을 검증하지 못했습니다.',
  topic_not_published: '현재 Gold에 맞는 Topic 게시물을 기다리고 있습니다.',
  topic_publication_unverified: '활성 Topic 게시 메타데이터를 검증하지 못했습니다.',
  event_not_published: '활성 실제 Event 게시물이 준비되지 않았습니다.',
  event_publication_unverified: 'Event 게시물을 검증하지 못했습니다.',
  event_previous_publication: '이전의 정상 Event 게시물을 제공하고 있습니다.',
  published: '최근 검증한 수집 슬롯이 게시되었습니다.',
  source_empty: '최근 검증한 수집 슬롯에서 원천 응답이 비어 있었습니다.',
  filtered_empty: '최근 검증한 수집 슬롯에 필터를 통과한 문서가 없었습니다.',
  verified_completion: '검증한 이전 결과를 재사용했습니다.',
  verified_existing_artifact: '기존 산출물의 완료 증거를 확인했습니다.',
  recovered_artifact: '게시물을 검증하여 완료 기록을 복원했습니다.',
  output_unverified: '작업이 반환한 산출물을 검증하지 못했습니다.',
  backoff: '다음 재시도 시각을 기다리고 있습니다.',
  shutdown: '종료 요청 이후 새 실행을 보류했습니다.',
  launch_gate_busy: '동시에 실행 중인 작업을 기다리고 있습니다.',
  attempts_exhausted: '재시도 횟수 한도에 도달했습니다.',
  terminal_failure: '재시도할 수 없는 실패가 기록되었습니다.',
  ambiguous_attempt: '이전 시도의 결과를 확인해야 합니다.',
  timeout: '실행 제한 시간을 초과했습니다.',
  shutdown_timeout: '종료 대기 제한 시간을 초과했습니다.',
  signal: '종료 신호로 작업이 중단되었습니다.',
  operation_blocked: '작업에 필요한 조건이 충족되지 않았습니다.',
  operation_failed: '작업 실패가 원장에 기록되었습니다.',
}

export function operationReason(reason?: string | null) {
  return reason && Object.hasOwn(reasons, reason) ? reasons[reason] : ''
}

export function operationsFeatureMessage(feature: ComponentStatus | undefined) {
  return operationReason(feature?.reason) || '현재 Topic 게시물의 기능 준비 상태를 확인하지 못했습니다.'
}
