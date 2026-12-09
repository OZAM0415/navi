# 출처 이용 권한 v1

개발자가 확인한 승인 근거를 로컬 정책 스냅샷에 등록한다. JSON 봉투는 `schema_version: 1`과 `policies` 배열을 갖는다. 규칙은 `dataset`, `source`, `policy_id`, `evidence_ref`, `effective_from`, `expires_at`, `permissions`를 가진다. 시각은 offset이 필요하며 효력은 `[effective_from, expires_at)`이다. 종료 제한이 없다면 `null`을 명시한다.

- `doc_id`, `revision_id`가 모두 있으면 해당 리비전의 예외다. 출처 규칙의 범위를 좁힐 수 있다. `revoked` 규칙은 발효 이후 우선 차단한다.
- 용도는 `collect`, `persist_metadata`, `embed`, `persist_vector`, `analyze`, `index_search`, `display_evidence`다. 각각 허용 필드 배열 또는 `null`(명시 거부)을 사용한다. 누락·충돌·만료·철회·필드 초과를 차단한다.
- `rights_generation`은 정책 스냅샷의 SHA-256이며 `decision_id`는 세대·대상·용도·필드 및 판정의 해시다. 게시와 복구에서 세대와 현재 효력을 모두 재검증한다.
- 로컬 정책 변경은 `RightsStore.replace`로 수행한다. Topic 게시의 최종 검증과 정책 변경은 같은 advisory lock으로 조정한다. 파일을 직접 편집하는 실행은 이 동시성 계약 밖이다.
- 실제 문서·산업 프로파일 요청과 승인된 정방향 수집 요청은 연결 후 소켓 쓰기 직전에 정책을 읽고 공유 잠금 아래 전송한다. 소켓 쓰기에는 제한 시간을 적용하고 응답 대기 전에 잠금을 해제한다. 공유 잠금을 즉시 확보하지 못하면 요청을 진행하지 않는다. 벡터 저장에는 별도의 현재 권리 확인과 게시 경계를 사용한다.
- 정방향 수집은 원천 Writer 잠금 다음에 정책 공유 잠금을 잡는다. Bronze 파일과 완료 기록을 각각 확정하기 직전에 저장 권리와 유효 기간을 확인한다. 먼저 확정된 Bronze는 완료 기록이 중단된 경우에도 보존하며, 완료 기록을 새로 쓸 때는 그때의 정책을 다시 검사한다.
- 정책 근거에는 인증키와 기사 원문을 넣지 않는다. 철회 시 물리적 삭제와 실제 원천의 AI 전송·조회는 별도 승인 범위다.
