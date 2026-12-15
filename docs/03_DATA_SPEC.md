# 수집 및 데이터 계약

운영 기준 v0.0.3은 아래 Bronze·Silver v1을 사용한다. v0.0.4의 [공통 문서 필드와 해시](../contracts/silver/document_v2.md)는 DF02에서 승인한 개발 기준이다. 실제 Silver v2 적용은 DF05에서 검증한다. [수집 범위](SOURCE_REGISTRY.md#v004-수집-범위)와 [이행안](DF02_DOCUMENT_CONTRACT.md)을 구분한다.

## 원천과 수집 운영

[출처 등록부](SOURCE_REGISTRY.md)에서 인증·쿼터, 요청 조건, 허용 필드, 저장·임베딩·표시 권리, 출처 표기, 갱신·삭제·보존을 확인한다. 실출처는 정책브리핑 정책뉴스를 우선 검증한다. 한국은행 산업연관표는 공식 산업 관계 데이터로 따로 관리한다. GDELT, 영상, 커뮤니티, 기타 공식 통계는 별도 출처 검토 후 연동한다.

수동 CLI로 실제 하루치 응답을 먼저 검증한다. 현행 CLI의 동일 `collection_id` 재시도는 완료 결과나 게시 파일을 재사용한다. 승인된 주기 수집에서는 동일 날짜의 새 실행 구간과 같은 구간의 재시도를 구분할 ID 정책이 필요하다. 날짜·타임존·페이지·빈 응답의 실제 동작을 확인해 cursor와 재시도 정책을 정한다. 실패한 요청의 cursor는 전진시키지 않는다. timeout, 제한된 backoff/jitter, Retry-After 및 쿼터 준수는 실제 출처 규칙 적용 후 검증한다.

## 현행 Bronze v1

DF03 개발본은 `policy-news`의 JSON **문자열** `payload` 안에만 선택 필드 `SubTitle1~3`을 추가한다. [세 슬롯의 존재와 값](../contracts/silver/document_v2.md#정제와-품질)으로 과거 미수집과 이번 관측의 결측을 구분한다. `schema_version=1`, `source_record_id=NewsItemId`, UTC 수집 시각과 경로는 유지한다. [v1 호환성 시험](../tests/test_policy_news_silver.py)은 부제목만 달라져도 12개 내용 필드와 문서·내용·개정 키가 같고 관측별 계보는 남는지 확인한다. Bronze 행 자체의 SHA-256은 바뀔 수 있다.

[Collector Bronze v1 계약](../collectors/docs/initial-plan.md#bronze-v1)이 기준이다. Spark 입력은 `<data-dir>/bronze/v1/source=<source>/ingest_date=<UTC 날짜>/<collection_id>.jsonl`이고 `ingest_date`는 파티션이다. 기존 필드, 정수 `schema_version=1`, `source`, `collection_id`, JSON 문자열 `payload`, 파일 경로를 유지한다. 정책뉴스는 어댑터가 선별한 메타데이터를 payload로 저장한다. 기존 staging과 완료 기록은 각각 `<data-dir>/staging/`, `<data-dir>/state/v1/`에 있다.

Spark는 게시된 JSONL을 명시적 행 스키마로 읽고 [Bronze → Silver v1 운영 계약](../contracts/silver/bronze_to_silver_v1.md)의 타입과 출처 조건에 따라 검증한다. Silver는 Bronze의 `source`, `source_record_id`, `collection_id`와 원천 행의 경로·해시를 보존한다. URL은 허용된 payload에서 추출한다. 실데이터와 Mock은 입력·출력·체크포인트 경로를 분리한다. 정책·생산자 버전은 원천 기록에서 확인한다. Bronze 봉투·경로 변경 및 마이그레이션은 별도 승인이 필요하다.

## 시간과 식별자

- 사건 발생 시각 `event_time`, 콘텐츠 게시 시각 `published_at`, 수집 시각 `collected_at`, 처리 시각 `processed_at`을 구분한다. UTC로 저장하고 화면은 KST 표시를 지원한다. 출처 시각이 불명확하면 `null` 또는 근거가 명시된 대체 시각과 `event_time_basis`를 유지한다.
- v0.0.3 시계열은 문서의 최초 확인 관측과 리비전별 수집을 별도로 정의한다. 분석 기준 시각과 산출물 게시 시각도 별도다. 조회 기간과 집계 간격의 키는 시간축·시간 경계를 포함한다. [시간창 설계](NABI_0.0.3_ANALYSIS_DESIGN.md#조회-기간과-집계-간격)
- 정책뉴스의 `ApproveDate`는 원천 메타데이터로 보존한다. 실제 의미·시간대 검증과 시간축 계약 승인 이전에는 발생·게시 시각에 매핑하지 않는다. 과거 문서의 현재 수집 시각으로 과거 기준선을 만들지 않는다.
- Bronze 파일 재게시는 출처와 논리 수집 ID로 방지한다. Silver의 `doc_id`는 출처와 원천 문서 ID로 정하고, 문서의 허용 내용이 바뀌면 별도 `revision_id`를 게시한다. 동일 리비전의 반복 관측도 계보에 남긴다. 교차 출처 유사 문서 관계는 사건 할당에서 다룬다. 수집 대상 지역과 실제 사건 지역, 언어를 구분한다.

## Silver v1과 후속 내부 모델

현행 Silver v1은 `documents`, `lineage`, `quarantine`, `embedding_pending`을 Parquet에 쓰고 배치별 `metrics.json`을 남긴다. 검증을 통과한 새 리비전은 실제·Mock 모두 `pending`으로 등록한다. 소비자는 선택한 소스, 정확한 리비전과 모델 공간을 확인하고 키별 JSON에 임베딩과 재시도 상태를 저장한다. 초기 사건 카탈로그는 자체 v1 JSON 세대에 문서 리비전·임베딩 공간·유사도·사건 ID를 기록한다. 아래 후속 모델의 필수 여부, 타입, 키 및 직렬화는 구현 전 합의한다. 스키마·처리·모델·카탈로그·채점 버전을 산출물에 기록한다. [실행과 복구](../infra/spark/README.md#bronze--silver-운영-잡) · [내부 임베딩 계약](../contracts/ai/embedding_v1.md) · [사건 카탈로그 계약](../contracts/events/catalog_v1.md)

| 계층 | 산출물 | 필드와 의미 |
|---|---|---|
| Silver | `embeddings` | `doc_id`, 모델·전처리 버전, 차원, 벡터, 정규화 여부, 생성 시각. NaN/Inf/영벡터 및 모델 세대 혼용을 검사 |
| Silver | `event_assignments` | `doc_id`, `event_id`, 유사도·할당 방법·버전·시각, 카탈로그 버전, assigned/pending/rejected 및 이유 |
| Gold | `events`, `event_windows`, `event_window_sources` | 사건 ID·상태·대표 문서, 시간창별 고유 건수와 원천별 계수, 기준선 표본·점수·신뢰도·게시 세대. [Gold v1 계약](../contracts/gold/trends_v1.md) |
| Gold | `event_industries`, `industry_paths`, `industry_edges`, `industry_nodes` | 대표 문서 근거와 의미 점수, 방향별 1~2홉 경로, 공식 표의 거래액·단위·셀, 고유 산업 노드 및 참조 세대. [산업 Gold v1 계약](../contracts/industry/event_mapping_v1.md) |
| Gold | `quality_runs` | 출처·run·시각·버전, 입력·출력·중복·격리·pending 건수 및 분모·신선도 |
| 서빙·인덱스 | 검색 Parquet 스냅샷, 문서·사건 FAISS, ID 매핑과 manifest | 참조 Silver·Gold·카탈로그, 모델 공간, 카운트·체크섬·시각, 출처 근거. [FAISS v1 계약](../contracts/search/faiss_v1.md) |

Topic Candidate는 최신 Topic Input과 모델 공간에 연결된 별도 배치 산출물이다. 현재 분석 권리가 유효한 두 문서 이상의 Complete-link 그룹과 그룹 내 코사인 범위를 제공한다. Confirmed Topic의 Catalog, Gold, 산업, 검색의 입력으로 사용하지 않는다. [Topic Candidate v1 계약](../contracts/topics/candidates_v1.md)

## v0.0.3 계약 개정 경계

승인된 기존 Bronze·Silver·벡터와 정확한 리비전을 다시 사용한다. 단일 기사 Topic과 N:M 증거를 포함하는 개정 Catalog에서 아래 계층을 함께 재생성한다. 의미적으로 바뀐 행은 새 계약과 경로에서 게시하고, v0.0.2의 해시·식별자·포인터는 기존 온디스크 형식의 의미를 갖는다. 새 Topic ID와 과거 Candidate 또는 Topic의 대응은 확인 가능한 근거로만 기록한다. [계약별 개정 계획](../contracts/nabi_0.0.3_evolution.md) · [재사용과 재생성](NABI_0.0.3_REVISION.md#데이터-이행과-복구)

출처 권리의 관리 편의는 승인 근거·기간·허용 필드와 기존 목적별 판단을 보존하는 설정 작성 단계에서 개선한다. 업로드와 평가 데이터는 별도 관리 경계에서 자료 버전·해시·보존 조건을 확인한다. [권리·자료 관리 계획](NABI_0.0.3_PLAN.md#r05-자료-관리와-운영)

## 한국은행 산업연관표 입력

[전국 2020년 실측표 변환 계약](../contracts/industry/bok_2020_v1.md)은 생산자가격 통합대분류의 공식 출처, 33×33 중간거래 블록과 정규화 형식을 정의한다. 공급 측과 사용 측의 상품코드, 거래액 단위와 셀 위치를 보존한다. 이 표에서 제공하는 직접 거래 및 최대 2홉 연결은 공식 거래 데이터로 기록한다. 사건 연관의 의미 유사도와 AI 영향 가설은 별도 산출물로 관리한다.

## 품질과 보존

Python/Spark에서 필수 필드, 타입, ID·시간·근거 참조·산업 단위·벡터·점수 범위를 확인한다. 오류는 허용된 메타데이터와 이유만 격리하고, 정상·중복·격리·pending의 집계 정의와 분모를 기록한다. 등록되지 않은 권리 범위의 원문을 격리 디렉터리에도 저장하지 않는다.

Bronze 90일, Silver·임베딩 365일, Gold·중요 장애 이력 장기, 로그 30일을 기본으로 두며 출처 제한이 우선한다. 별도 아카이빙 계층은 두지 않는다. 만료·삭제 처리는 승인된 정책으로 상태 기록, 체크포인트, 파생물, 백업 및 인덱스 재생성 필요 여부를 함께 검증한다. 계약 변경은 호환성, 마이그레이션·재처리, 롤백, 테스트를 기록하고 승인받는다.
