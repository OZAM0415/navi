# 출처 이용 권한 v1

개발자가 확인한 승인 근거를 로컬 정책 스냅샷에 등록한다. JSON 봉투는 `schema_version: 1`과 `policies` 배열을 갖는다. 규칙은 `dataset`, `source`, `policy_id`, `evidence_ref`, `effective_from`, `expires_at`, `permissions`를 가진다. 시각은 offset이 필요하며 효력은 `[effective_from, expires_at)`이다. 종료 제한이 없다면 `null`을 명시한다.

- `doc_id`, `revision_id`가 모두 있으면 해당 리비전의 예외다. 출처 규칙의 범위를 좁힐 수 있다. `revoked` 규칙은 발효 이후 우선 차단한다.
- 용도는 `collect`, `persist_metadata`, `embed`, `persist_vector`, `analyze`, `index_search`, `display_evidence`다. 각각 허용 필드 배열 또는 `null`(명시 거부)을 사용한다. 누락·충돌·만료·철회·필드 초과를 차단한다.
- `rights_generation`은 정책 스냅샷의 SHA-256이며 `decision_id`는 세대·대상·용도·필드 및 판정의 해시다. 게시와 복구에서 세대와 현재 효력을 모두 재검증한다.
- 로컬 정책 변경은 `RightsStore.replace`로 수행한다. Topic 게시의 최종 검증과 정책 변경은 같은 advisory lock으로 조정한다. 파일을 직접 편집하는 실행은 이 동시성 계약 밖이다.
- 정책 근거에는 인증키와 기사 원문을 넣지 않는다. 철회 시 물리적 삭제와 실제 원천의 AI 전송·조회는 별도 승인 범위다.
