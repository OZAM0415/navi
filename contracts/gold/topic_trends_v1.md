# Topic Gold v1

G01-D01~D06의 별도 합성 Gold 계약이다. [Event Gold v1](trends_v1.md), [Silver v1](../silver/bronze_to_silver_v1.md), [Topic Input v1](../input/topic_input_v1.md), [Topic Catalog v1](../topics/catalog_v1.md), [Coverage v1](../input/collection_coverage_v1.md), [Rights v1](../input/source_rights_v1.md)을 입력 또는 호환 기준으로 사용한다.

새 비공개 실제 캡처는 `source_scope`에 데이터셋과 등록 소스를 고정한다. `rights_generation`은 이 범위의 지문을 참조한다. 이전 분석의 `rights` 캡처도 해당 지문과 함께 읽는다. 시간창·관측 기준선 및 집계 결과 형식은 기존 계약을 따른다. [소스 범위 결정](../../docs/adr/0016-source-scoped-private-analysis.md)

## 모집단과 시각

- 문서 키는 `(dataset, source, doc_id)`, 리비전 키는 이에 `revision_id`를 더한다. 고정 Silver의 마지막 **수집 관측**에서 최신 리비전을 먼저 선택한다. 원천 버전 번호가 없으면 뒤늦게 수집된 옛 내용과 실제 원천 최신 버전을 구별할 수 없다. 기존 리비전 재관측도 Silver v1 규칙을 따른다. 권리가 없는 최신 리비전을 과거 리비전으로 대체하지 않는다.
- 동일 모델 공간의 Topic Input에서 권리가 확인된 완료 벡터의 문서를 분석 모집단으로 사용한다. `(topic_id, dataset, source, doc_id, revision_id)`가 소속 키다. 동일 참조를 한 번 세고 상충하는 값이나 불명 참조는 거부한다. 전체 소속은 문서 합집합이다. 적격 문서만 소속·미할당으로 분할한다. 미완 임베딩은 미할당에 포함하지 않는다.
- 수집·정제·격리는 원천 관측 행 수준의 운영 지표다. 적격·소속·미할당은 분석 문서 수준이다. 정제에는 재관측 lineage가 포함된다. 적격·권리 제외·임베딩/근거 대기는 최신 리비전 판정이며, 시각 미확인은 적격 문서의 별도 품질 지표다. 서로 다른 Grain의 수를 더하여 분모를 만들지 않는다.
- 기본 시간축은 검증된 `published_at`이다. `event_time`은 Silver의 `source_event_time`에서만 읽는다. `collected_at` 프로필은 고정 lineage의 문서별 최초 관측으로 계산하며 `observation_only` 상태를 유지한다. 결측·불허 시각은 다른 시간축으로 대체하지 않는다. `last_observed_at` 및 Topic Input의 `observed_at`은 마지막 관측이다. 창은 UTC `[start,end)`이며 허용 지연 이후 닫힌 창만 보고한다.

## 출처와 발행 기관

`source`는 수집 출처, `publisher`는 Silver에 출처가 기록한 발행 메타데이터다. 설정에 명시한 출처별 Silver 값→기관 ID 대응과 권리가 있는 경우만 기관을 식별한다. 기관 ID는 합성 검증에서 명시적으로 제공한다. `source_record_id`는 출처 내 ID이고 `origin_ref`는 독립적인 정보 기원을 설명하는 별도 근거다. 교차 API 콘텐츠는 동일성이 검증되지 않으면 각각의 수집 문서로 남는다. 같은 보도자료를 발행한 기관의 보도 참여를 각각 집계할 수 있다.

분모는 소속 조인 전 적격 문서에서 만든다. 미확인 기관 문서는 전체 집계에 남고 기관 출력에는 nullable ID로 나타난다. 기관별 비율은 해당 기관의 관측 범위와 식별이 완전하고 적격 분모가 양수일 때 계산한다. 참여율의 분자는 해당 Topic을 보도한 대상 기관 수이며 분모는 설정된 관측 대상 기관 집합 크기다. 모든 대상 기관의 예상 출처가 분석 완료 상태이고 미확인 기관이 그 범위에 없을 때만 참여율을 계산한다. 기관의 양상은 `trend-v1`의 출처 다양성에 영향을 주지 않는다.

## 출력

각 테이블은 `schema_version:int`, `dataset:string`, `generation_id:string`을 가진다. 아래 필드는 함께 기록할 논리 스키마다. `s`는 string, `l`은 long, `d`는 double, `t`는 UTC timestamp, `b`는 boolean이다. `?`는 nullable이며 다른 항목은 필수다. 시각표의 `window_start`, `window_end`는 `t`이다.

| 테이블과 세대 내 키 | 필드 |
|---|---|
| `topics` · `topic_id` | `topic_id:s`, `status:s`, `catalog_document_count:l`, `undated_eligible_document_count:l`, `first_dated_window:t?` |
| `topic_windows` · `topic_id,window_start` | `topic_id:s`, `topic_window_id:s`, `window_start`, `window_end`, `observed_document_count:l`, `document_count:l?`, `observed_source_count:l`, `covered_sources:l`, `source_cohort_size:l`, `coverage_complete:b`, `last_mention_at:t?`, `baseline_windows_observed:l`, `baseline_total_documents:l?`, `baseline_mean:d?`, `baseline_status:s`, `persistence_windows_observed:l`, `active_windows:l`, `growth_raw_ratio:d?`, `volume_score:d?`, `growth_score:d?`, `diversity_score:d?`, `persistence_score:d?`, `recency_score:d?`, `trend_score:d?`, `confidence:d`, `diversity_status:s`, `analysis_status:s`, `scoring_version:s`, `verified_publisher_count:l`, `participating_publisher_count:l`, `publisher_cohort_size:l`, `publisher_participation_rate:d?`, `publisher_participation_status:s` |
| `topic_window_sources` · `topic_window_id,source` | `topic_window_id:s`, `window_start`, `window_end`, `source:s`, `source_observed_mentions:l`, `source_document_count:l?`, `source_relative_rate:d?` |
| `topic_window_publishers` · `topic_window_id,publisher_id` | `topic_window_id:s`, `window_start`, `window_end`, `publisher_id:s?`, `publisher_observed_mentions:l`, `publisher_document_count:l?`, `publisher_relative_rate:d?` |
| `corpus_windows` · `window_start` | `window_start`, `window_end`, `observed_eligible_documents:l`, `observed_assigned_documents:l`, `observed_unassigned_documents:l`, `eligible_document_count:l?`, `assigned_document_count:l?`, `unassigned_document_count:l?`, `covered_sources:l`, `source_cohort_size:l`, `coverage_complete:b` |
| `corpus_window_sources` · `window_start,source` | `window_start`, `window_end`, `source:s`, `collection_scope:s`, `coverage_status:s`, `coverage_generation:s?`, `collection_observed_count:l?`, `collected_rows:l?`, `silver_rows:l?`, `quarantined_rows:l?`, `rights_excluded_documents:l?`, `embedding_pending_documents:l?`, `undated_eligible_documents:l`, `processing_status:s`, `source_covered:b`, `source_observed_eligible_documents:l`, `source_eligible_documents:l?`, `source_assigned_documents:l?`, `source_unassigned_documents:l?` |
| `corpus_window_publishers` · `window_start,publisher_id` | `window_start`, `window_end`, `publisher_id:s?`, `publisher_status:s`, `publisher_observed_eligible_documents:l`, `publisher_eligible_documents:l?`, `publisher_assigned_documents:l?`, `publisher_unassigned_documents:l?` |

`topic_window_id`는 Topic ID, 시간축, 창 시작, 크기의 결정적 해시다. Topic 세부 테이블은 해당 Topic 창과 같은 창의 corpus 차원을 참조한다. `null` 기관 ID는 창당 한 미확인 버킷이다. 완전 관측에서 적격 = 소속 합집합 + 미할당이다. Topic별 합계는 이 식의 항이 아니다. 모든 테이블은 세대별 비파티션 Parquet로 시작한다.

## Coverage와 분석 시점

- Coverage `complete`, `source_empty`, `filtered_empty`, `partial`, `failed`, `not_collected`, `unknown`을 보존한다. 완전성이 증명된 0과 불완전 평가값 `null`을 구별한다. 관측 입력에서 센 개수는 하한으로 표시한다. 수집 완료와 별도로 권위 있는 Bronze 행을 lineage·격리와 대조하고 최신 문서의 권리 제외·미완 처리·적격 결과를 확인한다. 근거 충돌, 날짜 미확인 또는 처리 대기 상태는 완전한 분석 창으로 승격하지 않는다.
- PIT는 당시 실제로 확인한 불변 입력 명세를 요구한다. 시점은 소급 지정하지 않는다. `processed_at`, 파일 존재 여부, 정책 발효일만으로 과거 가용성을 증명할 수 없다. 미래 수집 완료·리비전·카탈로그는 이전 명세를 변경하지 않는다. Backfill은 이후에 확보한 자료와 권리를 사용해 더 이른 `analysis_as_of`의 창을 재계산한다. 역사 결과는 활성 포인터와 분리된다.
- 기준선은 조밀한 UTC 달력에서 현재 창 이전의 적격 완료 창만 사용한다. `trend-v1`의 40/25/15/10/10, null 전파, 저표본·단일 출처, 관측 전용, 신뢰도 조건을 보존한다. `insufficient_baseline`은 점수 조건이며 수집 상태와 별개다.

## 입력과 게시

입력 명세는 확정 Silver 배치 목록·해시, 정확히 일치하는 Topic Input·Catalog, 선택된 Coverage와 시도/파일 근거, 권리 정책 참조, 모델 공간과 Topic 정책, 설정·기관 관측 대상, 분석 기준시각과 실제 입력 확인 시각을 고정한다. 현재 권리와 최신 리비전은 계산·승격·읽기에 재검증한다. 기존 RightsStore를 사용하며 만료와 최신 차단을 포함한다. 당시의 허용과 현재 이용 허용은 별개다.

별도 Topic Gold 루트에서 프로필별 단일 작성자가 staging, 7개 테이블 검증, 논리 입력 SHA-256, 파일 SHA-256과 스키마·행 수를 담은 manifest, 디렉터리 rename, JSON pointer 교체 순서로 게시한다. 불완전한 세대는 노출하지 않는다. 동일 입력은 검증된 세대를 재사용한다. 이전 세대는 무결성과 현재 적격성이 입증될 때만 반환한다. 손상 산출물과 기존 체크포인트는 보존한다. 기존 Event API·Gold·ID와 P0 기준은 유지한다.
