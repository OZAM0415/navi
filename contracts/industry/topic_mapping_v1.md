# Topic 산업 매핑 v1

## 입력과 모집단

합성 `mock` 전용이다. 선택한 G01 세대의 Manifest, 입력 캡처와 고정 Topic Catalog·Input·Silver·Coverage·Rights 및 정책 참조를 검증한다. G01 topics의 ID·상태·소속 수와 Catalog가 일치해야 한다. Catalog 소속 전체가 분석 모집단이며, G01의 개별 시간창과 수집 범위는 산업 유사도의 분모에 사용하지 않는다. 문서는 `(dataset, source, doc_id, revision_id)`, 벡터는 `embedding_key, vector_sha256`까지 정확히 결합한다. 고정 시점의 최신 Silver 리비전, 당시와 현재의 적격성을 확인한다. 이전 리비전 자동 대체는 허용하지 않는다.

## 프로파일과 순위

프로파일은 [Event 형식](event_mapping_v1.md)에 `profile_version`, `generation_method` 문자열을 더한다. v1의 생성 방식은 승인된 합성 `synthetic_fixture`다. `description_ref`로 설명 출처를 기록하고 파일 SHA-256과 버전, 공식 상품 수와 실제 비교 수를 보존한다. 파일 검증은 임베딩의 실제 생성 증명이 아니다. 모델 ID·revision·전처리·mode·dataset·차원이 모두 같아야 하며, 유한 비영 프로파일 벡터를 정규화한다. 장기 프로파일은 공식 상품명·정의·대표 상품을 검토하되 실제 설명의 확보와 임베딩은 별도 승인 범위다.

Catalog의 유효한 단위 Centroid와 프로파일을 비교하여 `candidate_min_score` 이상에서 `max_candidates`개를 고른다. 내림차순 코사인, 오름차순 공식 코드로 정렬한다. 후보별 적격 소속 문서의 코사인을 계산한다. `evidence_min_score` 이상에서 내림차순 문서 점수, 오름차순 `source, doc_id, revision_id`로 한 건을 선택한다. 두 점수는 소수점 12자리 정밀도의 코사인이고, 최종 순위는 Centroid 점수와 공식 코드로 다시 매긴다. 두 임계값은 명시적 합성 설정이고 `max_hops`는 1 또는 2다. 후보 없는 활성 Topic은 `no_match`(비교한 프로파일 범위), 후보가 있으나 확인된 것이 없으면 `insufficient_evidence`다. 하나 이상 확인하면 `mapped`, 비활성은 `inactive`다. 세대·권리 오류는 게시 실패다.

Centroid 비교 횟수는 활성 Topic 수 × 프로파일 수다. 근거 비교 횟수는 Topic별 소속 수 × 후보 수의 합이다. 직교하는 두 상품 방향의 문서 수가 같으면 정규화 Centroid의 두 코사인은 약 0.707이다. 합성 기준 0.8에서 두 후보가 모두 누락될 수 있다. 일부 하위 주제 누락을 실제 수용 임계값으로 일반화하지 않는다.

## 6개 Parquet 테이블

공통 필드는 `schema_version INT`, `dataset STRING`, `generation_id STRING`, `topic_gold_generation STRING`, `topic_id STRING`이다. 표의 키는 데이터셋·세대 안에 적용한다. `?`만 nullable이며 나머지 필드와 배열 원소는 논리적으로 필수다.

| 테이블 | 논리 키 | 추가 필드 |
|---|---|---|
| `topic_industry_status` | `topic_id` | `mapping_status STRING`, `reason_code STRING?`, `eligible_document_count BIGINT`, `profile_count INT`, `official_product_count INT`, `candidate_count INT`, `mapped_count INT` |
| `topic_industries` | `topic_id, industry_code` | `industry_code STRING`, `profile_version STRING`, `description_ref STRING`, `relevance_score DOUBLE`, `rank INT` |
| `topic_industry_evidence` | `topic_id, industry_code, source, doc_id, revision_id` | `industry_code, source, doc_id, revision_id, embedding_key, vector_sha256, analysis_decision_id STRING`, `document_relevance_score DOUBLE`, `evidence_rank INT` |
| `topic_industry_nodes` | `topic_id, industry_code` | `industry_code, industry_name STRING`, `is_mapped BOOLEAN` |
| `topic_industry_edges` | `topic_id, source_sha256, cell` | `source_sha256, cell, supplier_code, using_code STRING`, `amount_million_krw BIGINT` |
| `topic_industry_paths` | `topic_id, route_id` | `route_id, anchor_industry_code, direction STRING`, `hop_count INT`, `path_codes, cells ARRAY<STRING>` |

G01의 모든 Topic에 상태를 1행 기록한다. 매핑은 소속의 정확한 리비전 근거 하나를 요구한다. 한 문서의 여러 Topic 소속은 유지한다. 문서 제목·본문·URL은 복제하지 않는다. Graph node는 매핑 상품과 간선 끝점의 합집합이다. 두 관점의 경로가 같은 셀을 참조해도 간선은 Topic과 원본 해시·셀당 한 행이다. 다른 Topic의 같은 셀을 금액 총계로 합산하지 않는다.

[BOK 전국 2020년 생산자가격 원표](bok_2020_v1.md)의 33×33 중간거래에서 공급→사용, 원천 셀, 부호 있는 백만원을 보존한다. 직접 자기 거래는 한 번, 2홉은 서로 다른 세 코드로 기록한다. 0은 원표에 유지하고 그래프에서는 생략한다. 기준 상품별 upstream과 downstream 관점을 저장하며 경로의 코드·셀 배열은 같은 Topic의 순서 있는 간선과 일치해야 한다. 거래액, 코사인, G01 trend-v1은 독립 지표다. 피해·수혜·인과·예측 또는 합성된 유발액을 계산하지 않는다.

## 게시, 시점과 복구

Manifest는 G01 세대 및 입력 캡처 해시, Catalog·Input·Silver·Coverage·Rights·공간·정책, 산업 프로파일의 버전·설명 출처·해시, BOK의 원본 해시·연도·분류·가격·단위·시트, 알고리즘·설정, 모드와 UTC 시각을 고정한다. 설정과 입력의 canonical JSON SHA-256이 세대 ID다. 파일 목록과 SHA-256, 테이블별 스키마·행 수와 이 메타데이터의 해시를 보존한다.

산업 입력 캡처는 실행기가 현재 확인한 산업표·프로파일·설정 해시와 UTC 가용 시각을 불변 파일로 기록한다. PIT는 이 증거가 고정 G01 `input_as_of`까지 존재하고 동일 바이트가 확인된 경우에만 가능하다. 사후 캡처는 Backfill에 사용할 수 있다. BOK 기준연도는 가용 시각이 아니다. `active`, `pit`, `backfill`은 별도 포인터다.

프로필당 단일 작성자가 Staging, 전체 검증, 동기화, 불변 세대 승격, 원자적 포인터 교체를 수행한다. 활성 교체 직전에 정확한 G01 활성 세대와 현재 권리를 다시 확인한다. Centroid 기여 문서 전체를 검증하고, 근거만 삭제하여 이전 점수를 유효화하지 않는다. 현재 읽기와 fallback에는 정확한 상위 G01, 파일 무결성, 최신 리비전과 현재 권리가 필요하다. 동일한 논리 입력은 이미 정상 게시된 세대를 재사용한다. 포인터 교체 결과가 불확실하면 실제 포인터를 검사하고 재실행한다. 기존 Event 산업 계약·경로와 G01 점수·계약은 그대로 적용된다.

### 조회 선택과 장애 격리

활성 선택은 현재·이전 포인터를 검사한다. 포인터에서 제외된 불변 세대는 명시한 산업 세대 ID 또는 정확한 G01·프로필·모드의 보관 조회로 확인할 수 있다. 보관 선택은 분석 시각·입력 기준 시각·산업 입력 가용 시각을 UTC로 비교하고 동률에서는 세대 ID로 결정한다. 보관 조회는 포인터를 갱신하지 않는다.

정확한 산업 세대 ID나 입력 캡처를 지정하면 해당 세대만 검사한다. 캡처 디렉터리로 조회하여 대체가 허용된 경우 후보별 Manifest·파일 체크섬·캡처·상위 참조·현재 권리를 검증한다. 손상 또는 파싱 실패가 있는 후보를 건너뛰되 정확한 상위 G01, 프로필, 모드와 권리가 일치하는 결과만 반환한다. 조회 결과에는 반환한 세대 ID와 선택·fallback 상태를 명시한다. 요청 범위를 검증할 수 없거나 모든 후보가 부적격이면 결과를 반환하지 않는다.
