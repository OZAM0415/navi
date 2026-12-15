# v0.0.3 계약 개정 계획 초안

개발자가 채택한 제품 방향의 영향과 새 계약 후보를 기록한다. 버전명·타입·키·경로 예시는 구현 전에 승인할 대상이다. 배포된 v1 동작은 각 v1 명세와 해당 릴리스에서 해석한다. 물리 게시 및 포인터 v2는 S01에 이미 있는 호환 저장 형식이며 분석 데이터의 새 버전과 구분한다. [영향과 마이그레이션](../docs/NABI_0.0.3_REVISION.md) · [실제 수용 순서](../docs/NABI_0.0.3_PLAN.md)

## 계층별 개정 범위

R01b는 기사 한 건의 Topic 생성과 읽기 흐름을 v2 게시물로 연결한다. 다중 소속 정책, 관계, 랭킹과 시계열은 아래의 후속 계약으로 검토한다. [R01b Catalog·Gold·Serving 계약](topics/catalog_v2.md)

| 현행 계약 | v0.0.3 판단 | 호환성과 검증 |
|---|---|---|
| [Bronze → Silver](silver/bronze_to_silver_v1.md), [AI 임베딩](ai/embedding_v1.md), [Topic Input](input/topic_input_v1.md) | 권리 내에서 문서·리비전·수집 계보 및 같은 임베딩 공간을 재사용한다. R01a는 이미 게시된 S01 문서 행을 사용한다. 기사별 추가 계보는 조회 확장에서 정확한 Silver 리비전에 연결한다. | 배치 ID·임베딩 키·벡터 해시 및 동일 모델 공간을 확인한다. 분석 정책 변경에 따른 일괄 재수집/재임베딩의 근거는 없다. |
| [Rights v1](input/source_rights_v1.md), [Coverage v1](input/collection_coverage_v1.md) | 출처 설정 간소화는 기존 규칙 전개와 대조로 시작한다. sub-daily Coverage 및 최초 관측 시간축 추가는 차이를 검증한 뒤 계약을 정한다. | 목적·필드·문서/리비전·시간·철회 우선순위의 회귀. 판단 근거가 없는 기간에는 부분 관측량과 미확인을 표시한다. |
| [Topic Catalog v1](topics/catalog_v1.md) | v2 후보는 적격 singleton, N:M, 관계 및 버전이 있는 상태 이력을 표현한다. 독립 근거 카운트·상태는 증거로 남긴다. | 동일 Input을 재생성, 구 Catalog와 ID 대응을 평가한다. 달라진 자격·의미를 기존 v1 Reader에 전달하면 필수 근거 계약이 충돌한다. |
| [Topic Candidate v1](topics/candidates_v1.md) | 기존 실험·과거 조회 기준이다. 개정 분석은 한 Topic 모델을 사용하며 후보 파일을 새 Catalog에 직접 참조하는 방식은 우선 후보에서 제외한다. | 과거 그룹의 정확한 ID/벡터 근거를 보관해서 결과를 비교한다. 전환 조건과 남길 UI·보관 범위를 승인한다. |
| [Topic Gold v1](gold/topic_trends_v1.md) | 새 집계 계약에서 1시간부터 장기까지의 Window와 실제 Bucket, 관측과 완전 집계, 랭킹별 값·근거·결측 사유를 제공한다. 단일 기사·단일 출처를 적격 모집단에 포함한다. | 같은 Topic의 v1 점수와 산식의 현행 의미를 보존한다. 비교 기간·모집단·시간축을 고정하며, 결측 상태에서 표시 데이터를 임의 생성하지 않는다. |
| [한국은행 2020 표](industry/bok_2020_v1.md), [Topic 산업 v1](industry/topic_mapping_v1.md) | I01은 33개 상품 부문을 가진 2020년 산업연관 실측표와 기존 실제 산업 프로파일·벡터의 정합성과 이용 권리를 확인한다. 정규화 거래와 방향·원본 계보를 재사용한다. 의미 Topic 모집단 및 G01 참조가 달라지면 해당 새 상위 참조로 I01을 생성한다. | 산업 행의 타입이 같아도 새 상위 참조의 스키마·버전을 인식할 Reader가 필요하다. `no_match`를 정상 응답으로 검사한다. |
| [Topic FAISS v1](search/topic_faiss_v1.md) | 문서·Topic 인덱스, float32 내적·검증 및 ID 매핑을 재사용한다. 적격 임베딩, 검색 이용 권한 및 정확한 G01 참조로 교환본과 인덱스를 준비한다. 산업 프로파일 준비와 독립적으로 진행한다. | 벡터 재사용과 인덱스 재생성을 구분한다. 정확한 교환본·Parquet 검증·Manifest·권리와 상위 참조를 확인한다. |
| [Topic Serving v1](serving/topic_v1.md) | 호환 스키마인 투영 또는 새 Serving 데이터 버전에서 통합 Topic 코어·관계·시계열, 정확한 선택 기능 참조를 제공한다. 개정 Capture 전환은 논리/물리 게시 IDs를 함께 다룬다. | `finalize_response()`와 현재 권리, 동일 상위 세대 및 포인터 확정·내구성 규칙을 재사용한다. 호환 reader를 먼저 검증하고 활성 경로를 별도 승인한다. |
| [Topic HTTP v1](api/topic_v1.md) · [합본 OpenAPI](api/openapi.topic.v1.json) · [UI v1](ui/topic_dashboard_v1.md) | R01a는 기존 URL과 게시물을 보존하며 현재 표시 적격한 전체 기사 목록을 고정 게시물 기준으로 페이지 조회한다. 새 Topic 자격·응답 의미가 기존 조회와 충돌할 때는 `/api/v2/topics` 같은 명시적 버전 경로를 우선 검토한다. | 기존 OpenAPI와 생성 타입을 기준으로 차이를 기록한다. 전체 목록의 페이지 이동을 확인하고 표본으로 리비전·표시 필드를 대조한다. |
| [Job Ledger v1](operations/job_execution_v1.md), [운영 상태 v1](api/operations_status_v1.md) | 실행·시도·게재의 근거는 그대로 사용한다. Explorer·관리 작업은 별도 범위의 DTO·권한·게재 검증을 추가한다. | 최신/마지막 성공의 의미를 유지한다. 과도한 I/O와 민감한 오류 원문을 제한하고, Job·데이터·서비스 상태를 개별 관측한다. |
| [Event Catalog](events/catalog_v1.md), [Event Gold](gold/trends_v1.md), [Event 산업](industry/event_mapping_v1.md), [Event FAISS](search/faiss_v1.md), [Event HTTP](api/backend_v1.md) | 이전 운영 및 보조 분석 경로의 검증 기준이다. Topic 대응에는 별도로 승인된 정확한 Event 참조가 필요하다. | Event를 위한 ID·검색·HTTP 호환, Mock과 격리 모드의 정상 동작을 확인한다. |

## 키와 관측값 후보

- **Article과 Topic.** 기사 참조는 `dataset/source/doc_id/revision_id`와 사용한 Input 세대, 내부 임베딩 키·공간을 가리킨다. Topic 정체성과 상태/소속 분석 세대는 별도다. 소속은 Topic과 정확한 기사 키의 조합으로 유일하다. 판정 정책, Anchor/Centroid 참조 및 상태, 관측시각·점수를 저장한다. 변경 이력은 병합/분리·inactive·재등장·대체 근거와 시간·적용 세대를 참조한다.
- **관계.** 유형·출발/도착 엔티티와 정확한 세대, 방향 여부, 의미 점수·공식 거래값의 단위와 계산/원천 참조를 기록한다. 연결된 노드·간선·경로 및 표시 필드의 유효 권리를 확인한다. 의미적 가까움과 공식 거래는 타입과 범례에서 구분한다.
- **창과 랭킹.** 식별 후보는 `(topic_id, time_basis, bucket_start, bucket_end, bucket_kind, cohort, policy_version)`을 세대에 묶는 방식이다. 조회 범위와 실제 버킷, 분모·Coverage 상태·샘플 수·관측 하한 및 정확한 값/사유를 제공한다. 자료가 없으면 지표별 null을 사용한다. 완전하게 관측된 0, 부분 관측, 데이터/기능 미준비, 조회 오류는 각각 근거를 가진다.
- **HTTP·UI.** 응답의 dataset과 동일 논리/물리 게시 참조, 정책·모델 공간의 허용 식별값, 관측·게시 시각, stale·truncated, 독립 기능 상태를 페이지에 연결한다. 후속 요청은 기대 참조를 전하고 불일치 시 409와 묶음 재조회, 필수 권리·무결성 실패 시 준비 불가를 제공한다. 적격 필드 allowlist와 `no-store` 및 요청 제한을 유지한다. 권리가 유지되는 근거의 범위만 화면에 표시한다.
- **평가 및 관리.** 개발자용 API는 승인한 고정 세대·문서/벡터를 사용한다. 라벨은 스키마·데이터셋·대상 리비전·당시 모델/유사도·정정 이력, 업로드는 권리·공식 출처·원본 해시·연도/공표 버전과 결과/Job 참조를 포함한다. 권리·보존·정정 및 제한된 쓰기 경계를 승인한다. 공개 DTO는 실제 토큰·원본 경로·원문 오류 로그의 노출을 제한한다.

## 병행 이행과 운영 전환

호환 가능한 추가 필드 또는 분리 조회를 우선하고, Topic 적격성·점수 의미가 바뀌는 계층은 독립 버전 경로를 제안한다. 변환기·배치와 읽기 API를 한 Slice 안에서 검증한다. 정확한 변경 전/후 세대와 코드 버전, 원천 계보, 검증 결과를 남긴다. 동일 배포 메타데이터에서 v1·v2 Reader의 정확 참조를 대조한 뒤 기본 profile을 바꾼다. 이전 세대를 선택해도 현재 정책·적격성·무결성 기준이 적용된다. [전환과 복구](../docs/NABI_0.0.3_REVISION.md#데이터-이행과-복구)
