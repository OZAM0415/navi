# 내부 임베딩 API 계약 초안

후속 `feat/ai-inference`에서 승인 여부와 서비스 구현을 검증한다. 현재 Silver 잡은 추론 호출 없이 기본 문서·격리·계보·Pending을 게시한다.

## 배치 요청과 응답

`POST /internal/v1/embeddings`를 사설 서비스 경로로 제안한다. 서비스 인증과 입력 크기 상한은 구현 전 합의한다. 요청은 버전, 모델·리비전, 전처리 버전과 명시적 데이터셋을 지정한다. 항목에는 `doc_id`, `revision_id`, 승인된 텍스트, 항목별 멱등 키가 필요하다. 응답 순서에 관계없이 해당 키로 원래 문서의 정확한 리비전을 찾아야 한다.

합성 계약 예시이며 예시 모델과 벡터는 실제 추론 결과가 아니다.

```json
{
  "schema_version": 1,
  "dataset": "mock",
  "model_id": "example-model",
  "model_revision": "fixture-v1",
  "preprocessing_version": "title-v1",
  "items": [
    {"doc_id": "example-doc-1", "revision_id": "example-revision-1", "embedding_key": "example-key-1", "text": "합성 표제"},
    {"doc_id": "example-doc-2", "revision_id": "example-revision-2", "embedding_key": "example-key-2", "text": "합성 오류 표제"}
  ]
}
```

```json
{
  "schema_version": 1,
  "dataset": "mock",
  "model_id": "example-model",
  "model_revision": "fixture-v1",
  "preprocessing_version": "title-v1",
  "dimension": 3,
  "results": [
    {"doc_id": "example-doc-1", "revision_id": "example-revision-1", "embedding_key": "example-key-1", "status": "embedded", "vector": [1.0, 0.0, 0.0]},
    {"doc_id": "example-doc-2", "revision_id": "example-revision-2", "embedding_key": "example-key-2", "status": "retryable_error", "error_code": "model_unavailable"}
  ]
}
```

HTTP 200은 항목별 성공이나 오류를 담는다. 호출자는 입력 키가 빠지거나 중복됐는지, 모델·전처리·데이터셋이 일치하는지와 벡터 차원·유한성·영벡터 여부를 검사한다. 영속 출력은 문서 리비전과 모델 구성을 함께 저장한다. 배치 전체 형식 오류와 인증·권한 오류는 자동 재시도 대상에서 제외하며, 시간 초과, 연결 오류, 429 및 일시적 5xx는 일시 오류로 기록한다. 429는 `Retry-After`를 우선 적용한다.

## Pending과 재처리

- Silver는 각 신규 `(doc_id, revision_id)`에 대해 안정적인 `pending_id`를 게시한다. 실제 정책뉴스 임베딩의 권리가 확인되기 전 상태는 `blocked_source_rights`이다. 별도 합성 경로는 `pending`과 `ai_endpoint_unconfigured` 상태 이유를 사용한다. Collector와 Spark 정제는 추론 장비 상태에 의존하지 않는다.
- 후속 소비자는 Spark 배치 디렉터리 목록에서 확정된 Pending만 읽는다. 승인된 모델이 지정되면 `dataset`, `doc_id`, `revision_id`, 모델 ID·리비전과 전처리 버전을 정규화한 후 해시를 임베딩 키로 쓴다. 모델의 실제 배포 리비전을 알 수 없으면 전송하지 않는다.
- 다음 구현에서 Pending을 내구성 있게 선점하고 시도 번호, 만료와 다음 재시도 시각을 기록한다. 클라이언트 타임아웃, 최대 재시도, 지수 backoff와 동시성 상한은 장비 실측 후 확정한다. 호출 또는 응답 기록이 실패하면 동일 키를 재사용한다. 키가 붙은 결과가 확정된 뒤 완료 상태를 기록한다.
- 응답 유실 시 추론 자체가 다시 실행될 수 있다. 서버의 키별 재사용과 결과 저장의 고유 키 제약은 재시도·충돌 시험으로 확인한다. Spark 체크포인트는 HTTP 실행 횟수와 모델 연산을 보증하지 않는다. 실제·Mock 요청과 결과 경로를 분리하고 Mock을 P0-05에 사용하지 않는다.
