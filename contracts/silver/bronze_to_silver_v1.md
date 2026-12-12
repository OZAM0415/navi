# Bronze v1 → Silver v1 운영 계약

## 입력과 정제

기존 Collector의 `bronze/v1/source=<source>/ingest_date=<UTC 수집일>/<collection_id>.jsonl`을 읽는다. 입력 경로와 봉투의 버전·필드는 그대로 적용한다. 처리 모드는 `real`(정책뉴스)과 `mock`으로 명시해 입력과 출력을 격리한다. 현재 정책뉴스의 허용 필드는 공공누리 제1유형 제목·원문 URL·제공처·승인일 문자열·부처 코드·원천 ID이다. 본문·편집자 정보·봉투 원문을 Silver 또는 격리에 복제하지 않는다. [Bronze 계약](../../collectors/docs/initial-plan.md#bronze-v1) · [출처 등록부](../../docs/SOURCE_REGISTRY.md)

| Silver 필드 | 매핑 및 검증 |
|---|---|
| `schema_version`, `bronze_schema_version`, `processing_version` | Silver 정수 버전 1, 요청된 Bronze 정수 버전 1의 원본 값, 정제·해시 방식 버전 |
| `source`, `source_record_id`, `record_type`, `collection_id` | 원천과 문서 및 수집 실행 ID를 함께 보존한다. 현재 두 출처에 대해 문서 ID가 없거나, 파티션·파일명과 봉투가 불일치하면 격리한다. |
| `title`, `canonical_url`, `publisher`, `license_code`, `approve_date_raw`, `ministry_code` | 허용된 출처별 필드만 추출한다. 정책뉴스는 유형·제공처·일치하는 기사 ID 및 정책브리핑 링크를 확인한다. Mock은 합성 제목을 사용한다. |
| `target_region`, `event_region`, `language` | 선택 문자열이며 null을 보존한다. 대상 지역과 사건 지역을 구분한다. |
| `event_time`, `published_at`, `collected_at`, `processed_at` | 사건, 게시, 수집, 처리 시각 각각 UTC timestamp. 수집은 필수이며 공급 시각 문자열에 명시된 UTC offset을 확인한다. 발생·게시 시각은 비어 있을 수 있다. 처리 시각은 microbatch에서 부여한다. |
| `event_time_basis` | 제공 시 `source_event_time`, 그 외 `unavailable`. `ApproveDate`는 원문 메타데이터에 머문다. 필요 시 조회 화면에서 `collected_at`을 수집 기준 관측 시각으로 표시하며 과거 사건의 시계열이나 기준선으로 사용하지 않는다. |
| `doc_id`, `content_hash`, `revision_id` | `doc_id`는 원천과 원천 ID의 정규 JSON을 SHA-256 한다. 내용 해시는 허용 내용과 원천 시각·분류 필드의 정규 JSON이며 수집 ID와 수집·처리 시각은 제외한다. 리비전 ID는 문서 ID와 내용 해시의 SHA-256이다. |
| `is_mock`, `bronze_file`, `bronze_sha256`, `batch_id` | dataset 표시, Spark가 읽은 원천 파일 URI, JSONL 행의 SHA-256, 실제 microbatch 번호. 해시와 URI로 원본을 재검사할 수 있다. |

현재 source ID가 없는 레코드는 임의 식별자를 만들지 않고 격리한다. 문자열 필드에 객체·숫자, 버전에 문자열, offset 없는 시각이나 손상된 JSON이 들어오면 실패 이유 코드로 기록한다.

## 문서 중복·갱신과 계보

Bronze Collector는 실행 ID에 따른 파일 재게시를 방지한다. Silver는 다른 파일에도 등장할 수 있는 `revision_id`로 문서 리비전 중복을 검사한다. 같은 batch에서 리비전이 반복되면 수집 시각 및 원천 URI·해시로 최초 관측을 선택하고, 이전 확정 batch에 같은 리비전이 있으면 문서와 Pending을 다시 게시하지 않는다. 모든 유효 관측은 `lineage`에 남겨 중복 처리 여부와 관측 시각을 추적한다.

한 문서의 허용 메타데이터가 바뀌면 문서 ID는 유지하고 새 리비전을 게시한다. 수정 전 리비전도 보존한다. 동일 내용으로 되돌아온 경우 기존 리비전의 새 관측만 기록한다. `read_current_documents()`는 계보의 최신 수집 관측에서 문서당 한 리비전을 선택한다. 동시 관측은 batch·파일·행 해시로 순서를 결정한다. 이 뷰는 수집에서 마지막으로 본 내용이다.

## 영속 출력과 복구

`<silver-root>/v1/<dataset>/batches/<batch_id>/`에 `documents/`, `lineage/`, `quarantine/`, `embedding_pending/` Parquet와 `metrics.json`이 함께 게시된다. 격리는 원천 참조·행 해시·사유·처리 시각을 보존한다. 잘못된 레코드의 원천은 Bronze에 유지하고, 정정한 입력은 기존 봉투를 덮어쓰지 않고 새 수집 ID의 Bronze 파일로 게시할 수 있다. 정책이 허용하는 과거 재생은 별도 출력·체크포인트 쌍으로 진행한다.

지표는 전체 입력, 새 리비전, 중복 행, 격리 건수와 사유별 건수, 큐 레코드 수를 포함한다. `입력 = 새 리비전 + 중복 + 격리`이며 같은 batch의 Pending 수는 새 리비전 수와 같다. 새 실제 행은 `status=pending`, `reason=awaiting_embedding`으로 기록한다. Mock의 `pending`과 기존 사유를 유지한다. 과거 실제 파일은 `status=blocked_source_rights`, `reason=embedding_permission_unverified`의 조합으로 유효하며 선택된 소스와 최신 리비전을 기준으로 재평가한다. [AI 계약 v1](../ai/embedding_v1.md)

체크포인트는 `<checkpoint-root>/silver-v1/<dataset>/`에 영속 저장한다. 배치는 Spark 쓰기가 모두 끝난 뒤 같은 파일시스템의 staging에서 한 번의 디렉터리 rename으로 게시한다. 출력과 체크포인트에 각각 단일 작성자 잠금을 적용한다. 체크포인트에는 출력 경로를, Silver에는 Spark 쿼리 ID·입력 URI·정제 버전을 기록한다. Spark가 같은 batch를 재요청하면 이미 게시된 batch를 재사용한다. 바인딩 불일치나 게시 배치 유실이 발견되면 실행을 중단한다. 이 규칙은 로컬 파일 게시와 재시작을 다룬다.

새 배치의 `artifacts.json`에는 스트림 바인딩과 배치 번호, 네 Parquet 테이블의 데이터 파일·`_SUCCESS`·`metrics.json`의 SHA-256이 포함된다. 자동화는 체크포인트 커밋과 파일 증거를 모두 확인하며 검증한 바이트를 Topic Input 실행 참조에 포함한다. 과거 배치에 파일 증거가 없으면 Spark가 남아 있는 체크포인트의 정확한 Bronze 입력을 다시 읽어 기존 지표·문서·계보·격리·Pending을 대조한다. 실제 Pending 표식은 위 두 형식 중 한 가지와 정확히 일치해야 한다. 성공 증거는 지정된 별도 `--verification-root`에 기록한다. 원본 Bronze, Silver 및 체크포인트는 그대로 보존하며 기존 결과나 입력을 확인할 수 없는 배치는 자동 분석을 차단한다.

파일 입력의 기본 처리 트리거는 60초이고 검증 실행은 AvailableNow로 배수할 수 있다. 원천 시각 의미와 지연 분포 확인 전에는 watermark와 분석 창을 지정하지 않는다.
