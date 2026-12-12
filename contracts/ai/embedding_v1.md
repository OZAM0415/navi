# 내부 임베딩 API v1

`GET /health`는 프로세스 상태를, `GET /ready`는 모델 로딩 결과와 배포 신원을 응답한다. 모델 로딩 중에는 `/health`가 200, `/ready`와 유효한 임베딩 요청이 503과 `loading` 코드를 반환한다. 로딩 실패는 해당 오류 코드로 응답한다. `POST /internal/v1/embeddings`는 단일 항목도 `items` 배열로 받는다. `Authorization: Bearer …`와 `Content-Type: application/json`을 사용한다. 호출 서버는 LAN/WireGuard의 승인된 경로에서 이 포트에 접근한다.

## 식별자와 입력 상한

- `schema_version`은 정수 1이다. `dataset`은 합성 입력의 `mock` 또는 선택된 소스의 CUDA 입력인 `real`이다. `real`에는 아래의 용도별 자격 증명과 입력 봉투를 사용한다. 응답의 `inference_mode`는 `mock`, `cpu`, `cuda` 중 하나다. 실제 BGE-M3로 합성 문장을 검증할 때도 데이터셋은 `mock`이다.
- 기존 `model_id`, `model_revision`, `preprocessing_version`을 보존한다. 요청 값은 서버 설정과 일치해야 한다. `embedding_key`는 `[dataset, doc_id, revision_id, model_id, model_revision, preprocessing_version]`을 UTF-8의 공백 없는 JSON 배열로 직렬화한 SHA-256의 소문자 16진수다. 한 요청에서 같은 키는 한 번만 허용한다. 응답은 배열 순서에 의존하지 않고 키와 두 문서 식별자로 대조한다.
- 초기 상한은 JSON 본문 128 KiB, 32개 항목, 항목당 8,192자, 모델 입력 512토큰(특수 토큰 포함), 한 번에 한 추론 배치다. 토큰 초과 항목은 `input_too_long`으로 거절하며 다른 정상 항목을 처리한다. 512는 BGE-M3 모델 자체의 8,192토큰 상한보다 낮은 초기 운영 정책이다. 정책이나 토큰 처리 의미가 바뀌면 전처리 버전을 갱신한다.

합성 요청 예시

```json
{
  "schema_version": 1,
  "model_id": "nabi/mock-embedding",
  "model_revision": "mock-v1",
  "preprocessing_version": "title-v1",
  "dataset": "mock",
  "items": [
    {
      "doc_id": "example-doc",
      "revision_id": "revision-1",
      "embedding_key": "31098d9b08768a3fe7e755fd5fcc4db0fa40aba5add9b6f22f8fb5e12f72519f",
      "text": "합성 제목"
    }
  ]
}
```

## 응답과 오류

HTTP 200 응답은 요청 버전·데이터셋·모델 ID·revision·전처리 버전, `inference_mode`, `dimension`, `inference_ms`, `results`를 포함한다. 성공은 `doc_id`, `revision_id`, `embedding_key`, `status: embedded`, 1,024개 수로 구성된 `vector`, UTC `embedded_at`을 가진다. 서버는 유한한 성분, 차원 및 영벡터 여부를 검사한 뒤 L2 정규화한다. 클라이언트는 응답의 신원과 L2 norm도 검증한다. 항목 오류 상태는 `retryable_error` 또는 `permanent_error`이며 `error_code`를 포함한다.

| HTTP | 의미 | 소비자 동작 |
|---|---|---|
| 400 / 413 / 415 / 422 | 잘못된 JSON·본문 한도·미지원 형식·스키마/키 문제 | 영속 오류, 자동 재시도 제외 |
| 401 / 403 | 인증 실패 또는 허용하지 않은 데이터셋 | 자동 재시도 제외 |
| 409 | 요청 모델 / revision / 전처리 불일치 | 자동 재시도 제외 |
| 429 | 하나의 추론 배치가 실행 중 | `Retry-After`와 backoff 적용 |
| 503 | 모델 미준비, 추론 실패 또는 요청 응답 시간 초과 | 유한 횟수 재시도 |

서버 응답 대기는 20초가 기본이다. 이보다 오래 실행 중인 계산은 완료될 때까지 다음 배치를 받지 않는다. 소비자는 25초 HTTP 소켓 대기 시간과 최대 5회 시도, 기본 2초부터 최대 5분까지 지수 backoff를 적용한다. 연결 오류, 응답 시간 초과, 일시적 5xx, 408 및 429는 재시도한다. `Retry-After`는 소비자의 backoff보다 이후일 경우 우선한다. 인증·스키마 오류에는 요청 본문과 인증값을 담지 않는다.

## Silver Pending과 재처리

- 확정된 Silver 배치의 `embedding_pending`과 `documents`를 `(doc_id, revision_id)`로 연결한다. 실제 소비는 운영 소스와 일치하는 최신 적격 리비전의 `pending`과 과거 `blocked_source_rights`를 같은 대기열로 읽는다. `legacy_queue_count`는 이전 Silver 표식의 수다.
- 소비자는 `<state-root>/v1/<dataset>/<inference_mode>/`의 단일 작성자 잠금 아래 상태 레코드를 원자적으로 교체한다. `pending`은 Silver의 게시 상태이며 소비자는 `in_progress`, `embedded`, `retryable_error`, `permanent_error`를 기록한다. 중단된 프로세스의 잠금은 운영체제가 해제한다. 다음 실행은 남아 있는 `in_progress`를 같은 키로 재시도한다.
- `embedded` 레코드는 상태와 벡터를 한 파일로 교체해 게시한다. 전송 결과가 유실되면 모델 계산이 다시 실행될 수 있다. 동일 모델·문서 리비전에 대한 논리적 결과는 키별 한 파일에 있으며 이미 완료된 항목은 다시 호출하지 않는다. 상태 저장과 기본 정제는 별도 잡이다. Spark Driver에서 준비된 배치를 전송한다.
- 실제 CLI의 `--dry-run`은 전송과 상태 파일 쓰기 없이 새 작업, 완료 벡터, 종결 실패와 재시도 대기를 집계한다. `recoverable_blocked_state`는 이전 차단 상태 파일이 있던 처리 대상이다. 일반 실제 실행에는 `--endpoint`와 문서용 GPU 자격 증명을 사용한다.

### 승인된 실제 입력

기존 Mock 봉투와 인증 계약을 유지한다. 실제 입력은 고정 CUDA 모델과 세 가지 용도별 자격 증명을 사용한다. 토큰은 기본 토큰 및 다른 용도의 토큰과 구분한다.

| 용도 | `source` | Item의 본문 필드 | GPU 활성화 · 자격 증명 |
| --- | --- | --- | --- |
| 정책뉴스 문서 | `policy-news` | `title` | `NABI_AI_REAL_DOCUMENT_TOKEN` |
| 공식 산업 프로파일 | `bok-2020-product-profile` | `description` | `NABI_AI_ENABLE_REAL_PROFILE=1`, `NABI_AI_REAL_PROFILE_TOKEN` |
| 검색 질의 | `query` | `query` | `NABI_AI_ENABLE_REAL_QUERY=1`, `NABI_AI_REAL_QUERY_TOKEN` |

세 용도는 `dataset=real`과 64자리 소문자 해시 문서·리비전 ID를 사용한다. 질의는 한 번에 한 건이며 요청별 식별자를 사용한다. 프로파일 ID는 공식 코드에서, 리비전은 입력 텍스트와 근거에서 계산한다.

새 AI 이미지는 문서 토큰을 설정하면 고정 CUDA 계약에서 문서 요청을 받을 수 있다. 이전 GPU 이미지 조합은 기존 `NABI_AI_ENABLE_REAL_PREVIEW=1`과 `NABI_AI_REAL_PREVIEW_TOKEN`을 사용한다. 서비스 간 인증, TLS 경계, 타임아웃, 응답 모델과 벡터 검증, 상태 파일의 단일 작성자와 원자 교체를 적용한다. [실제 파이프라인](../../docs/REAL_PIPELINE_OPERATIONS.md#권리와-gpu-요청)

일반 실제 분석의 문서 Job은 추론을 시작하기 전에 별도 문서 토큰으로 비어 있는 배치를 검사한다. 서버가 `422 invalid_batch_size`를 반환하면 문서 인증, 소스와 모델 공간이 일치한 것이다. 이 경계에서는 제목을 전송하거나 벡터 상태를 변경하지 않는다. Runner는 검사가 실패하면 실행 시도를 예약하지 않고 대기한다. [운영 인증 확인](../../infra/ops/RELEASE_0.0.3.md#a5000-인증-순차-분석-및-게시-검증)
