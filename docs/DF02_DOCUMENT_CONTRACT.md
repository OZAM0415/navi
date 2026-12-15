# DF02 · 공통 문서 계약 검토와 전환

**Completed · 설계·문서화·검토·승인 한정** · 2026-12-15 KST · [개발 계획](NABI_0.0.4_PLAN.md) · [필드·해시 계약](../contracts/silver/document_v2.md) · [대안과 채택 범위](adr/0017-document-contract.md)

운영 기준은 개발자가 지정한 `v0.0.3`, `b68a0bbc8b5345cf4c852076250608b486340959`이다. 최초 설계 조사 시 로컬 `main`, 태그 대상 및 로컬 추적 `origin/main`이 일치했다. 최종 검토를 시작할 때는 추적 문서 7개 수정과 신규 문서 6개가 있었다. 실행 코드는 기준과 같다. 배포 인계 문서의 “제안 버전” 표기는 작성 당시 기록이다. VM 이미지·파일·활성 프로필은 원격에서 재확인하지 않았다.

## 현재 구현과 변경 지점

**문제**는 여러 소스의 파일을 받을 수 있는 폴더 구조와 한 소스만 증명할 수 있는 소비 계약의 차이다. `scoring.sources`에 값만 추가하면 검증에 실패한다. 반대로 등록 전에 파일만 넣으면 발견 범위가 달라진다. 아래 경로는 `b68a0bbc` 소스에서 확인한 것이다.

| 단계와 근거 | v0.0.3 동작 | v0.0.4 개발 기준과 구현 검토안 |
|---|---|---|
| [models.py](../collectors/nabi_collector/models.py) `SourceRecord`, `BronzeRecord.from_source`, [policy_news.py](../collectors/nabi_collector/policy_news.py#L134-L163) | 선택 메타데이터와 dict를 받아 UTC 텍스트와 JSON 문자열 payload를 만든다. 정책뉴스는 제목과 허용 메타데이터만 선택해 부제목이 남지 않는다 | DF03에서 봉투를 유지하고 세 슬롯 키만 추가했다. GAL은 혼합 언어 파일을 저장하기 전에 필터링한다 |
| [runner.py](../collectors/nabi_collector/runner.py) `run_collection`, [storage.py](../collectors/nabi_collector/storage.py) `CollectionStorage`, [operations_collection.py](../jobs/operations_collection.py) `one_slot`·`_verify_receipt` | 소스 잠금, staging rename과 완료 기록이 분리된다. 정방향 수집은 policy-news 전용 슬롯·승인·요청/응답·파일 해시·건수를 대조한다. 빈 응답과 필터 후 빈 결과도 구분한다 | 기존 정책뉴스 원장 유지. GAL은 UTC 파일 슬롯과 검증 완료·제외·미확인 이력을 독립 관리한다 |
| [bronze_v1.py](../jobs/bronze_v1.py), [bronze_decode.py](../jobs/streaming/bronze_decode.py) `decode_bronze` | 실제 Streaming은 text 행과 파일 URI를 읽어 디코딩한다. 버전 1, `SOURCES` 두 항목, dataset·타입·날짜·ID·경로와 내부 JSON을 검사한다. 정책뉴스 외 분기는 Mock 제목만 꺼낸다 | 등록표에 G만 추가해도 Mock 분기에 빠진다. 전용 디코더와 개정된 출력 스키마를 함께 검증한다 |
| [bronze_to_silver.py](../jobs/streaming/bronze_to_silver.py) `identify_documents`·`classify_revisions`·`read_current_documents` | 12개 필드 순서·null 포함 JSON 해시, 중복 리비전은 계보만 추가한다. 수집 시각 기준 최신 관측을 선택한다 | 과거 P 투영은 동일하게 재현한다. 부제목·설명문과 지연 파일은 [키와 순서 규칙](../contracts/silver/document_v2.md#해시와-개정)으로 비교한다 |
| [SilverWriter](../jobs/streaming/bronze_to_silver.py#L103-L153), [silver_snapshot.py](../jobs/silver_snapshot.py) `batch_inventory`·`check_batch_proof`·`select_silver` | 바인딩은 쿼리 ID·입력 경로·dataset·처리 버전, 체크포인트는 출력 경로를 고정한다. 파일 증명은 네 표의 Parquet·`_SUCCESS`·지표를 대조한다. 분석 시점 선택은 별도로 경로·바인딩·배치 지표를 지문화한다 | 버전과 소스별 배치·체크포인트·파일 증거를 분리한다. 같은 batch 번호라도 다른 소스와 합치지 않는다 |
| [operations_pipeline.py](../jobs/operations_pipeline.py#L271-L332) `_silver_receipt`·[`process`](../jobs/operations_pipeline.py#L420-L430), [Spark 읽기](../jobs/streaming/bronze_to_silver.py#L335-L344) | 실행 전후의 파일 목록은 `source=policy-news/ingest_date=*/*.jsonl`, Spark는 루트 아래 모든 JSONL을 재귀 조회한다. 다른 소스만 추가되면 실행 키가 그대로이고, 다른 변경으로 실행하면 미등록 행이 격리될 수 있다 | 입력 루트, 슬롯 목록과 체크포인트의 입력 집합을 일치시킨다. 완료 여부에 다른 소스의 증표를 쓰지 않는다 |
| [embedding_pending.py](../jobs/embedding_pending.py#L17-L51) `read_items`, [consumer.py](../ai/consumer.py) `send`·`write`·`_saved` | `v1/real`, CUDA와 `REAL_PREVIEW_SOURCE`에 맞는 최신 제목만 처리한다. 과거 `blocked_source_rights`는 재평가하고 새 `pending`과 합쳐 키별 한 번 소비한다. 저장·재사용 때도 실제 출처를 고정한다 | 출처를 문서부터 요청·결과까지 전달하고 소스별 묶음으로 제한한다. 과거 표식·재시도·벡터 유효성 검사를 보존한다 |
| [AI contract](../ai/contract.py) `REAL_CONTENT`·`parse_request`, [service.py](../ai/service.py) `EmbeddingService` | 실제 문서 소스는 정책뉴스, 나머지는 질의·산업 프로파일 용도다. CUDA 고정 공간과 용도별 인증을 적용한다 | GAL을 정책뉴스로 위장할 수 없다. 새 문서 소스의 요청 계약·서버 호환·인증이 확인될 때까지 Silver 이후 소비를 보류한다 |
| [real_preview.py](../analysis/real_preview.py) `topic_source`, [source_scope.py](../analysis/source_scope.py) `SourceScope`·`permits` | `real`은 단일 `policy-news`다. 일반 경로에서는 소스 소속 여부로 판단하고 과거 권리 캡처는 기존 계약으로 읽는다 | 소스별 목적·허용 필드를 반영하는 정렬된 범위와 지문을 제안한다. 단일 소스의 기존 지문과 이전 정책 읽기를 보존한다 |
| [topic_input.py](../jobs/batch/topic_input.py) `operation_input_evidence`·`spark_rows`·`eligible_members` | Silver 기준 시점, 현재 리비전과 완료 벡터, 문서·임베딩 양쪽 출처, 처리 공간, 키를 검사한다. 무결성 통과 후 Input 세대를 만든다 | 소스별 검증 스냅샷을 고정하고 허용 범위와 정확히 일치하는 벡터만 합친다. 범위가 바뀌면 입력 증거도 갱신한다 |
| [topics.py](../analysis/topics.py#L77-L83), [topic_discovery.py](../analysis/topic_discovery.py#L22-L35), [topic_catalog.py](../jobs/batch/topic_catalog.py) `run_batch` | 멤버·발견 근거에도 단일 소스 검사가 있다. [후보](../analysis/topic_candidates.py)의 비교 예산과 Catalog v1의 독립 근거 조건이 별도다. [R01b](../analysis/topic_singletons.py#L111)도 Silver 경로를 검사한다 | 범위 검증과 경로를 연계 변경한다. 언어·도메인 개수를 독립 기원으로 만들지 않는다. 탐지 정책과 R01b 단발 실행은 유지한다 |
| [topic_gold_inputs.py](../jobs/batch/topic_gold_inputs.py#L131-L149) `scoring_settings`, [topic_gold.py](../jobs/batch/topic_gold.py#L44-L82) | `scoring.sources`는 `{topic_source(dataset)}`와 집합 동등, `collections` 키도 동일해야 한다. real은 `collected_at` 관측이고 단일 출처 계보를 선택한다 | 소스별 수집 범위와 미확인 구간을 캡처한다. 관측 불가를 0이나 완전한 coverage로 만들지 않는다 |
| [I01 매핑](../jobs/batch/topic_industry_mapping.py#L59-L68)·[산업 Gold](../jobs/batch/topic_industry_gold.py#L280), [F01 입력](../jobs/batch/topic_search_inputs.py#L179)·[교환본](../jobs/batch/topic_search_snapshot.py#L65) | 단일 소스 필터·멤버 검사가 각 경로에 남아 있다. 같은 G01 아래에서 산업·검색을 독립 검증한다 | 정확한 새 G01에 각 결과를 재결합한다. 기존 산업표·유효 프로파일은 재사용하고 새 검색 모집단은 교환본·Parquet 증거·FAISS를 대조한다 |
| [topic_serving.py](../jobs/batch/topic_serving.py) `relations`·`publish_read_model`, [입력 검증](../analysis/topic_serving_inputs.py) `current_topic_input`·`display_allowed` | 단일 출처의 Silver와 Input·Catalog를 대조한다. 코어와 선택 기능을 구분하고 논리 세대와 실제 게시물을 식별한다 | 올바른 소스별 계보와 허용 필드만 표시한다. 손상된 선택 기능은 분리하고 다른 G01 결과를 섞지 않는다 |
| [topic_profile.py](../api/topic_profile.py#L41), [operations_status.py](../api/operations_status.py#L214), [topic_routes.py](../api/topic_routes.py#L42-L45), [문서 화면](../web/src/pages/PipelineDocuments.vue) | 프로필·후보·상태에 v1 경로 검사가 있다. `/api/v1/topics/documents`와 `/pipeline/documents`는 S01 기준이다. [출처 라벨](../web/src/topic-display.ts#L24)은 정책뉴스 외 값을 그대로 표시한다 | 구·신 프로필을 명시적으로 선택한다. 문서·출처·리비전과 페이지의 논리/물리 참조를 확인한다. 신규 텍스트를 기존 응답에 자동 노출하지 않는다 |
| [Runner](../jobs/operations_runner.py#L385-L416), [Compose](../infra/ops/compose.yaml) | collect/process/index가 별도로 실행된다. 기존 증표와 실제 결과를 대조한 뒤 `verified_completion`으로 건너뛴다. Backend는 데이터를 읽기 전용으로 마운트한다 | 동일 잠금과 한도 아래 소스별 증거를 대조한다. 웹 요청에서 수집·Spark·추론을 시작하지 않는다 |

## 입력 규모와 분석 한도

후보 비교보다 먼저 **Topic Input의 행 한도**를 만난다. 두 단계의 분모와 초과 처리가 다르다.

| 검사 지점 | 현재 기준과 결과 |
|---|---|
| [`spark_rows`와 CLI](../jobs/batch/topic_input.py#L370-L416) | 현재 문서와 동일 모델 공간의 완료 벡터를 결합한 뒤 중복을 제거한 **행**을 센다. `--max-rows`의 기본·최댓값은 1,000이다. 한도보다 한 행 더 읽어 초과를 검출하고 부분 스냅샷 게시를 거부한다 |
| [`discover_candidates`](../analysis/topic_candidates.py#L42-L55) | Input 문서 수 `n`과 `n(n−1)/2`를 `max_candidates`와 `max_pair_comparisons`에 각각 대조한다. 하나라도 넘으면 후보 생성을 실패 처리한다. [합성 설정](../analysis/topic_policy.synthetic.json)의 1,000건·499,500쌍은 운영 설정의 증거가 아니다 |
| [Catalog v1 발견](../analysis/topic_discovery.py#L104-L129) | 유효 기간 안의 대기 문서 중 예산까지 순환 선택하고 나머지를 `discovery_budget`으로 남긴다. [자동 실행](../jobs/operations_pipeline.py#L523-L565)에서는 후보가 실패해도 Catalog가 진행될 수 있다. Catalog 성공으로 후보의 최신성을 판정할 수 없다 |

[DF01](DF01_GAL_PROFILING.md)의 5,380건은 설명문 필터 전 한국어 레코드다. 전부 하나의 Input에 들어간다고 가정한 14,469,510쌍은 규모 비교용 계산이다. 실제 적격 건수·누적량·벡터 완료 수·운영 예산은 미확인이다.

**DF07 측정 및 중단 기준**

1. 소스와 시간 구간별로 원본, [제외 사유와 적격 수](SOURCE_REGISTRY.md#gdelt-gal), 고유 문서·개정, 현재 선택, 큐 대상, 실제 신규 저장, 재사용, 실패·대기, 결합 행과 최종 Input을 각각 기록한다. 수집 건수/시간과 실제 임베딩 완료 건수/시간, 미처리 잔량의 증감을 비교한다.
2. [`verify_embedding`](../jobs/operations_pipeline.py#L223-L241) 기준 `queue_candidates`는 `embedded + already_final + deferred + retryable_error + permanent_error`다. `already_final` 중 `already_embedded`만 기존 성공이다. `legacy_queue_count`는 큐에 포함된 과거 표식 수다. 재사용을 신규 추론량에 더하지 않는다.
3. 초과 단계의 분모·한도·미처리 수를 보고하고 이전 유효 게시물과 실제 Input 참조를 보존한다. 새 결과로 오인시키거나 잘라서 성공 처리하지 않는다. 소스별 검증 뒤 합산 시에도 확인한다. 규모 대응안과 품질·자원 검증이 없으면 해당 범위의 운영 전환을 보류한다. 이번 설계에서 예산이나 군집 방식을 변경하지 않는다.
4. 시간대별 적격 수를 기준으로 GPU 처리량, Spark 처리 시간과 메모리 사용량을 측정한다. 초과 입력의 지연·재개와 장애 복구 시 미처리 건수까지 대조한다. 한도 상향을 전제하지 않으며 검증 전에는 GAL 전체를 운영 분석에 투입하지 않는다.

## 이행과 롤백

[ADR 0017의 B안](adr/0017-document-contract.md#비교-considered-options)을 개발 기준으로 채택했다. 아래 **실제 경로**는 [운영 실행기](../jobs/operations_pipeline.py)와 [배포 계약](../infra/ops/RELEASE_0.0.3.md)에 따른 상대 위치다. `W`는 기존 workspace, `A`는 `W/source-scope-v1`이다. **분리안**의 이름과 전환 방식은 제안이며 아직 적용하지 않았다.

| 자산 | v0.0.3 실제 경로·증거 | v2 분리안 |
|---|---|---|
| Bronze | `<collections>/bronze/v1/source=policy-news/`, 호출 원장·슬롯별 완료 기록 | P는 기존 작성자 하나가 게시하고 v2는 고정한 파일을 읽는다. G는 `<gal-collections>/bronze/v1/source=gdelt-gal/`, 과거 재수집도 별도 루트다. 실제 경로를 해석한 뒤 서로 동일하거나 상하위인 입력 루트를 거부한다 |
| Silver와 Checkpoint | `<silver>/v1/real` ↔ `<checkpoint>/silver-v1/real` | `<silver>/v2/real/source=<source>` ↔ `<checkpoint>/silver-v2/real/source=<source>`를 소스별로 고정한다. `_stream.json`과 `_silver_target`의 입력·출력·쿼리 바인딩과 버전을 대조한다. Mock은 별도다 |
| Batch proof | 배치별 `artifacts.json`, `W/silver-verification` | 새 검증 루트와 소스별 바인딩에 배치 ID를 결합한다. 입력 로그·`offsets`·`commits`·네 표의 파일 지문과 `_SUCCESS`·지표를 대조한다. v1 증거를 복제하지 않는다 |
| Operations | [Runner](../jobs/operations_runner.py#L194-L237)의 `<state_root>/v1/real/<lane>/<job>/inputs/<input_ref>.json`과 최신 기록 | v2 처리·인덱싱은 별도 상태 루트를 쓴다. Silver 실행 키에 버전·출처·입력 목록·경로 바인딩을 포함하고 실제 증거를 재검증한다. P의 수집 슬롯·호출 예산을 이중으로 만들지 않는다. G는 별도 원장으로 구분한다 |
| Pending과 벡터 | Silver 배치 내 큐와 `W/embeddings/v1/real/cuda` | v2 확정 배치의 현재 키만 소비한다. 동일 키의 검증된 상태를 재사용하고 신규 쓰기는 격리한다. 아래 단일 저장소 조건을 적용한다 |
| Topic | `A/input`, `A/candidates`, `A/catalog` | 독립 분석 루트에 소스별 Silver 참조와 모델 공간을 고정한 새 Input과 파생 세대를 게시한다. 단발 R01b도 해당 Input으로 분리한다 |
| Gold와 Industry Gold | `A/gold-captures`, `A/gold`, `A/industry-captures`, `A/industry` | 새 캡처와 G01에서 I01을 검증한다. 검증된 표·프로파일 자산을 재사용해도 이전 G01의 매핑을 연결하지 않는다 |
| 검색 | `A/search-snapshots/<G01>`, `A/search-handoff.json`, `A/search`, `A/search-receipts` | 새 G01별 교환본과 별도 Parquet 검증 증거·색인·물리 게시 ID를 새 루트에서 대조한다. I01 준비 여부와 독립이다 |
| Serving | `A/serving`과 **작업 루트 밖**의 [후보](../jobs/operations_pipeline.py#L545-L548)·[Serving](../jobs/operations_pipeline.py#L702-L714) 프로필 | 검증 중에는 `<data_root>/topic-candidate-profile.json`, `<data_root>/topic-profile.json`에 쓰지 않는다. 별도 프로필로 논리 세대·물리 게시물·상위 참조를 검증한다 |

**전환 중 공유 위험**

- [현재 실행기](../jobs/operations_pipeline.py#L420-L470)는 workspace만 바꿔도 Silver 완료 증거의 입력 목록이나 활성 프로필 위치가 자동으로 분리되지 않는다. 기존 명령 두 개를 다른 workspace에서 동시에 돌리는 전환은 안전하지 않다.
- [`.lane.lock`](../jobs/operations_runner.py#L201-L214)과 [`.writer.lock`](../jobs/streaming/bronze_to_silver.py#L327-L332)은 경로별 잠금이다. [Spark 준비 검사](../jobs/operations_pipeline.py#L147-L157)만으로 상호 배제할 수 없다. 비교 시에는 v1을 읽기 서비스로 유지하고 자동·수동 작성자를 일시 정지해 진행 중인 작업 종료를 확인한다. 같은 Spark·GPU 자원을 쓰는 검증은 순차 수행한다. 다시 시작할 때도 수집 슬롯·큐·활성 프로필마다 작성자는 하나다.
- [`spark_rows`](../jobs/batch/topic_input.py#L382-L398)는 벡터 저장소 한 곳만 읽는다. 단순히 새 저장소로 바꾸면 기존 완료 벡터가 빠진다. 전환안은 정지 시점에 검증한 상태를 **동일 키·동일 형식**으로 격리한 스냅샷에서 시작하는 것이다. 재시도 이력을 유지하고 진행 중 상태는 기존 복구 규칙으로 대조한다. 변하는 파일을 하드링크로 공유하거나 다른 R의 결과로 대체하지 않는다. 실제 복사 범위·공간·비용은 DF07에서 결정한다.

1. DF03~04에서 허용 필드와 슬롯별 수집 결과를 검증한다. 먼저 합성 입력으로 기존 리더가 P의 선택 필드 추가를 받아들이는지 확인한다. 호환 실패 시 같은 입력 루트에 배포하지 않는다.
2. DF05에서 보존된 Bronze 목록과 기준 시점과 [관측 종류](../contracts/silver/document_v2.md#관측-순서와-시각)를 고정하고 새 쌍에 순차 재생한다. 보존되지 않은 파일, 손상 배치, 기존 증표 누락 범위를 먼저 기록한다. 기존 `SilverWriter.verify_legacy`는 당시 입력 로그와 Bronze로 동일성을 확인할 때만 사용한다. 없는 부제목을 보충하려고 API를 재호출하지 않는다.
3. DF07에서 동일 범위 P의 ID·현재 리비전·계보·유효 벡터 재사용을 대조한다. `select_silver`의 절대 경로와 처리 시각이 달라져 같은 ID여도 입력 세대가 달라질 수 있다. 처리 버전·소스 집합·배치 증거·모델·실제 상태와 재시도 구간을 실행 키 또는 완료 검증에 반영한다. 무변경이면 건너뛰고 파일 유실 시 필요한 키만 복구한다.
4. 새 세대에서 G01과 선택 I01·F01, S01의 상위 참조와 현재 범위를 검증한다. 기존 `search-handoff.json`과 `search-receipts`를 새 workspace에서 읽지 않는다. R01b가 필요하면 정확한 새 Input에 단발로 다시 게시한다. 기사 목록은 [S01](../contracts/serving/topic_v1.md)의 게시 참조로 대조한다.
5. DF08에서 자동·수동 작성자 겹침을 막고 이전 이미지·설정·프로필·게시 ID와 마지막 처리 위치를 기록한다. 승인 후 프로필·상태 조회·활성 설정을 같은 묶음으로 전환한다. 두 파일을 한 번에 교체할 수 없다면 전환 중 조회를 중지하고 양쪽 검증 후 재개한다. HTTP·화면·다음 무변경 실행까지 확인한다.
6. **중단 기준**은 설명되지 않는 키 차이·누락, 불완전한 증거, 사용 범위 위반, 벡터/세대 혼합, 이전 정상 결과 손상이다. 새 작성자를 중지하고 기존 이미지·설정·활성 프로필과 기존 체크포인트 쌍으로 복귀한다. 기존 권한이 유효한 이전 게시물만 제공한다. 새 경로와 원장은 조사용으로 보존하고 전환 중 유입분은 슬롯으로 대조한다. v1이 읽을 수 있는 P만 기존 경로에서 이어 처리한다. G와 과거 재수집분은 분리해 보존한다. 누락 범위는 명시하며 새 체크포인트를 역복사하지 않는다.

## DF06 산업연관표 독립 조회

**코드에서 확인한 원인**은 조회 대상의 결합이다. 특정 VM에서 어느 데이터가 빠졌는지는 확인하지 않았다.

- `/industry`의 [useSnapshot](../web/src/data.ts#L39-L49)은 Event 활성 세대가 없으면 요청을 시작하지 않는다. [Industry.vue](../web/src/pages/Industry.vue#L12-L26)는 사건 목록에서 선택한 사건과 `industry_generation`이 함께 있어야 사건별 1·2홉을 요청한다. 따라서 사건이 0개인 경우에도 표 자체를 볼 경로가 없다.
- [api/app.py](../api/app.py#L226-L244)의 `active`는 Event view 부재 시 `503 serving_not_ready`를 반환한다. [`GET /api/v1/industries`](../api/app.py#L304-L311)도 이 의존성과 [`require_industry`](../api/service.py#L19-L21)를 거친다. 산업 세대가 없으면 `503 industry_not_ready`다. 목록 호출만으로는 독립 원표를 조회할 수 없다.
- [TopicDetail.vue](../web/src/pages/TopicDetail.vue#L61-L84)의 실모드 `allowsIndustry`는 작업 상태와 기능 준비를 확인한다. [Topic 산업 경로](../api/topic_routes.py#L109-L113)는 S01과 Topic ID에 연결된다. [`load_assets`](../jobs/batch/topic_industry_gold.py#L76-L82)는 표와 함께 의미 프로파일과 매핑 설정도 요구한다. 이들 경로의 미준비로 XLSX 부재를 단정할 수 없다.

| 구분 | DF06에서 필요한 입력과 결과 |
|---|---|
| 한국은행 원천 | [2020년 전국 생산자가격 통합대분류 계약](../contracts/industry/bok_2020_v1.md)의 등록 SHA-256을 실제 XLSX와 대조한다. [`load_trade_table`](../analysis/industry.py#L108-L158)은 해시를 계산해 반환하므로 호출자가 등록값 비교를 별도로 수행한다 |
| 공식 거래표 | 기준 연도·시트·단위·행열 코드와 33×33 전체 1,089셀을 검증한다. 원천 셀, 공급→사용 방향, 부호, 0과 백만원 단위를 보존한 버전별 읽기 자료로 원자 게시한다 |
| 그래프 | [`trade_paths`](../analysis/industry.py#L161-L179)를 재사용한다. 공급 상품 선택, 1·2홉, 0 간선 생략과 2홉 순환 방지는 표의 셀 보존과 구분한다. 경로별 실제 거래액을 표시한다 |
| Topic 매핑 | 선택한 Topic·G01과 I01 프로파일의 의미 관련성 및 근거를 별도 표시한다. 매핑 부재 시 표 조회를 유지한다 |
| Event 매핑 | 기존 Event 게시물·사건별 근거와 산업 세대를 유지한다. Event 미게시 시 해당 매핑만 미제공한다 |

**최소 연동안**은 기존 산업표 변환 결과와 원천 해시·출력 지문을 오프라인에서 검증하고 Backend가 읽기 전용으로 제공하는 것이다. 별도 표 목록·거래·경로 조회에 동일 표 버전과 지문을 사용한다. 기존 Event API 의미를 바꾸지 않는다. Vue에서 상품 코드로 바로 진입하고 표의 출처·기준 연도·단위를 표시한다. 필요시 기존 그래프 배치를 재사용하되 매핑 점수와 공식 거래액은 다른 항목으로 표시한다. 웹 요청에서 XLSX 재처리·Spark·AI를 실행하지 않는다.

원본 없음, 등록 해시 불일치, 시트·분류·단위·셀 검증 실패, 검증 결과 미게시 또는 손상은 구분된 상태로 제공한다. 변환 단계에서 확인한 원인만 노출하고 근거가 없으면 미확인으로 둔다. 내부 경로와 예외 본문은 제외한다. 정상 거래 0과 자료 부재를 구분한다. 공식 거래로 경제적 피해·수혜나 인과를 단정하지 않는다.

## 회귀 검증 계획

DF03에서 T01~T03의 Collector·v1 호환 구간과 T16~T17의 합성 관측·재생 입력을 [검증](DEVELOPMENT_STATUS.md#df03-정책뉴스-부제목)했다. [Fixture](../tests/fixtures/policy_news_subtitles.json)의 해시는 독립 계산한 기대값이다. v2 변환·최신 선택, 실출처, 모델 요청과 후속 단계는 이번 실행 범위에서 제외한다.

| ID | 입력 또는 장애 | 기대 결과 · 기존 근거 |
|---|---|---|
| T01 | 과거 P Bronze, 한글·escape·null·UTC 소수 초 포함 | v1·v2의 `doc_id/content_hash/revision_id` 재현. 새 null 열을 직렬화하지 않음. [Silver 시나리오](../tests/silver_scenario.py) |
| T02 | 부제목 3개, 중간 누락, 전체 누락, HTML·엔티티·공백 | 순서 보존, 한 번 정제, 전부 없으면 null과 기존 기사, 부제목만 변경하면 새 R. [정책뉴스](../collectors/tests/test_policy_news.py) |
| T03 | 본문·이미지·비허용 유형·자격증명 쿼리·건수 불일치 | 출력·오류·로그·모델 요청에 금지 필드 없음. 부적격 응답 게시 차단 |
| T04 | 정상 ko, 비한국어, 누락·공백·태그뿐인 설명, 빈 제목, 잘못된 URL | 교집합만 Bronze에 남고 나머지는 원문 없이 사유별 수 대조 |
| T05 | 매우 짧은 유효 설명, 제목 동일, 비기사·언어·유사 문서 의심 | 유효 행 유지, 해당 표식만 기록. 미평가와 해당 없음 구분 |
| T06 | 기본 포트·fragment·쿼리 순서·경로 대소문자·정규화 충돌 | 규칙 버전별 ID 재현, 의미 충돌 보류, 다른 URL의 유사 기사 별도 유지 |
| T07 | 같은 파일 재시도, 같은 URL 재수집, 설명문만 변경 후 복원 | 슬롯 중복 게시 없음, 새 관측 보존, A→B→A는 리비전 2개와 최신 A |
| T08 | 404 후 지연 가용, 429·5xx, 깨진 GZIP·JSONL, 적격 0 | 미확인·실패·필터 후 0 구분, 요청 한도와 지연 재확인, 손상 파일 미게시 |
| T09 | GAL 조건 미확인, 수집만 허용, 범위 축소, Mock 혼입 | 허용된 단계까지만 진행하고 P 조건을 상속하지 않음. 이전 게시물과 새 표시 범위 대조 |
| T10 | 늦은 과거 파일, 동일 시각 충돌, 과거 시점 조회 | 과거 관측 보존, 최신 선택과 시점 컷오프 대조. [Input](../tests/test_topic_input_spark.py) |
| T11 | 배치 게시 직후 중단, 체크포인트 불일치, Parquet·증거 유실 | 같은 배치만 복구, 증거 부족 시 차단, v1 불변. [운영 Silver](../tests/test_operations_silver.py) |
| T12 | 완성 벡터·레거시 표식·상태 파일 유실·공간 불일치·무변경 | 유효한 정확 키만 재사용, 누락만 재처리, 다른 공간 거부, 완료 재사용. [Pending](../tests/test_real_preview_pending.py) · [Runner](../tests/test_operations_pipeline.py) |
| T13 | P 단독과 P+G의 고정 스냅샷, 한 소스만 변경 | 변경된 입력으로 재실행, 선택 소스 누락 검출, 실측 공백 보존. 비교 예산 초과를 정상 빈 결과로 처리하지 않음 |
| T14 | G01·I01·F01 교환본 오류, S01 중단, 구 프로필 복귀 | 이전 유효 게시물 읽기, 혼합 세대 차단, HTTP와 문서 화면의 정확한 참조. [게시 복구](../tests/test_topic_serving_recovery.py) · [실제 프로필 HTTP](../api/tests/test_real_topic_operations.py) |
| T15 | Event·Topic 미게시, 프로파일 없음, 표 정상 또는 훼손 | 정상 표의 1,089셀·단위·부호·1~2홉 독립 조회. 실패별 안내와 기존 매핑 화면 회귀 확인. [산업표](../tests/test_industry.py) |
| T16 | P 부제목 없음→추가→변경→제거, 품질 플래그만 변경, 구 수집기 재생 | [검산값](../contracts/silver/document_v2.md#해시와-개정)과 버전 일치, 기존 R 재사용, 관측은 보존. 옛 슬롯 누락을 제거로 해석하지 않음 |
| T17 | 최신 P 뒤에 과거 P를 재수집하거나 새 G 파일 뒤에 과거 G 파일 도착 | 다른 R·같은 R 모두 기존 최신 선택과 최근성 유지. 모호한 충돌 보고. v1 재귀 입력 불변 |
| T18 | G 원본 0·전부 제외·정상 게시 후 중단·완료 기록 유실·손상 | 검증된 0건은 반복해도 중복 요청·빈 Bronze 없음. 불완전한 근거는 성공 처리하지 않음 |
| T19 | 결합 1,000/1,001행, 문서·비교 예산 각각 경계와 초과 | Input 초과와 후보 초과를 구별하고 이전 유효 게시를 보존한다. Catalog의 대기 사유는 별도로 확인한다 |
| T20 | v1·v2 동일 배치 번호, 작업 겹침, 잘못된 프로필, 전환 중단 | 교차 증표 거부, 중복 작성 방지, v1 프로필·벡터·큐·원장 불변, 이전 게시 참조 복구 |

## 구현 전 검토 체크리스트

- [x] [ADR 0017](adr/0017-document-contract.md)의 B안과 [공통 문서 계약](../contracts/silver/document_v2.md)을 채택했다. Collector는 부제목 슬롯별 평문을 정제하고 Silver는 원천 순서대로 LF 결합한다. 모두 없으면 NULL이다.
- [x] DF03 · [키 존재 방식](../contracts/silver/document_v2.md#정제와-품질)으로 미수집·결측·관측을 구분하고 본문·이미지 제외를 합성 입력에서 검증했다. 원천 변경 정보는 계속 제외한다.
- [ ] DF03 · 실제 XML 대조, 저장·분석 허용 범위 및 운영 Collector 실행은 로컬 합성 검증과 별도로 확인한다.
- [ ] DF04 · GAL URL 정규화 세칙과 충돌 처리, 파일 상태별 완료 증거를 검증한다.
- [ ] DF05 · 소스별 경로와 해시 계약 버전의 물리 저장 방식, 과거 정책뉴스 재수집과 GAL 지연 도착 시 최신 리비전 선택 우선순위를 확정한다.
- [ ] DF06 · 독립 산업표의 검증 증거와 HTTP 경로, 화면을 대조한다.
- [ ] DF07 · 임베딩 저장소 이전·재사용 범위, 다중 소스 지문·인증·GPU 호환성, Topic 처리량 한도와 초과 대응을 검증한다.
- [ ] DF08 · 전환 대상 기간·공간·미복원 범위를 확인하고 운영 프로필 전환, 중단 조건과 롤백을 실증한다.
