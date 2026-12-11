# API와 화면

## FastAPI

사용자 API 경로 접두어는 `/api/v1/`다. 프로세스 생존과 데이터 준비는 `/health`와 `/ready`에서 각각 확인한다. 클라이언트는 [실행에서 확인한 OpenAPI](../contracts/api/openapi.v1.json) 및 [HTTP 계약](../contracts/api/backend_v1.md)을 따른다.

| Method / Path | 책임 | 단계 |
|---|---|---|
| GET `/health` | 프로세스 생존 | P0 |
| GET `/ready` | Event 조회 데이터 준비 상태와 활성 세대 | P0 |
| GET `/api/v1/status` | Event 활성 세대, 데이터 없음·이전 세대, 산업·검색 가용성 | P0 |
| GET `/api/v1/operations/status` | 실제 운영의 서비스 응답·게시 증거·Job 원장 상태 | 0.0.2 |
| GET `/api/v1/events` | 사건 목록, 기간과 기본 필터·정렬·페이지네이션 | P0 |
| GET `/api/v1/events/{event_id}` | 사건, 점수 구성, 관련 문서·품질 | P0 |
| GET `/api/v1/events/{event_id}/timeline` | 관측 창, 기준선, 건수 및 점수 | P0 |
| GET `/api/v1/events/{event_id}/industries` | 산업 매핑 관련성과 근거, 공식 거래 노드·간선·경로 및 한도 | P0 |
| GET `/api/v1/events/{event_id}/documents` | 현재 리비전과 출처·계보 근거 | P0 |
| GET `/api/v1/trends` | 최신 창 점수·신뢰도·가중치로 정렬한 사건 목록 | P0 |
| GET `/api/v1/industries` | 현행 산업 Gold의 공식 코드와 명칭 | P0 |
| GET `/api/v1/sources` | 수집 확인, 기준선·권리 상태 | P0 |
| POST `/api/v1/search` | 문서·사건 Top-K, 원천·사건·산업 필터 및 코사인 점수 | P0 |
| POST `/api/v1/ask` | 근거 기반 질의와 출처·불확실성 | P1 후보 |

FastAPI는 승인된 Gold/서빙 JSON과 FAISS를 읽는다. 요청마다 `generation_id`를 고정하고 `as_of`·품질·stale 정보를 전달한다. 게시 세대가 불완전하면 이전 정상 세대로 복구하고 그 상태를 표시한다. 빈 결과, 잘못된 요청, 없는 ID, 데이터나 추론이 불가한 상태를 구분한다. 요청 길이·페이지 크기·top_k에 상한을 두고, 파일 경로는 사용자 입력으로 열지 않는다. 운영 조작은 승인된 CLI에서 수행한다. 같은 origin에서 Vue와 API를 제공하는 사설 HTTP 구성을 우선 검토한다.

사건 목록·상세·시계열·트렌드·산업 그래프는 고정 Gold와 `event_id`를 공통으로 사용한다. `/api/v1/search`는 Serving manifest가 지정한 FAISS 게시본을 사용하며 `analysis.search_query.search_text`가 내부 AI API와 근거 조회를 연결한다. 임베딩 서비스 장애나 검색 준비 실패는 검색 경로에서 503으로 보고한다. API 클라이언트는 `dataset`, `stale`, 각 `generation`, `analysis_status`, `truncated`를 화면 상태와 연결한다. [검색 세대 계약](../contracts/search/faiss_v1.md) · [실제 HTTP 응답 예시](../contracts/api/examples)

## Topic HTTP A01

같은 FastAPI 앱의 `/api/v1/topics`는 서버가 선택한 프로필의 목록·상세·시계열·문서·Event 연결·산업 그래프·텍스트 의미 검색을 제공한다. v0.0.2 일반 실제 모드의 홈은 `/topics`다. 확정 Topic과 `/topics/candidates`는 별개 게시물을 사용하고 상태 화면은 양 Serving을 각각 표시한다. Topic을 포함한 OpenAPI와 HTTP 예제는 기존 Event 계약에 추가해 별도 파일로 관리한다. [Topic API 계약](../contracts/api/topic_v1.md) · [합본 OpenAPI](../contracts/api/openapi.topic.v1.json) · [HTTP 예제](../contracts/api/topic_examples/http.json)

A02 화면은 첫 요청의 Serving 논리·물리 ID를 후속 페이지와 기능 요청, 같은 탭의 연결 상세 첫 조회에 전달한다. 409에서는 화면에 남아 있던 묶음을 폐기하고 첫 페이지부터 읽는다. 현재 권리, 선택 기능 상태 및 잘림은 HTTP 응답을 사용하며 null, 0, 빈 목록을 구분한다. Event 링크의 `event_generation`은 Event 응답의 Catalog 세대와 대조한다. [A01 전달](TOPIC_API.md) · [A02 화면 계약](../contracts/ui/topic_dashboard_v1.md) · [실행과 검증](TOPIC_DASHBOARD.md)

## Vue 3

Vue 3 Composition API와 TypeScript를 사용한다. Vue Router를 통해 6개 탐색 영역과 사건 상세·404를 제공한다. ECharts는 게시된 시간창의 수치와 결측을 그대로 표현하고, Vue Flow는 산업 코드와 원천 거래 간선을 표시한다. [설치·코드·검증 재현](../web/README.md)

- **목록**은 사건, 절대 문서 수, 증가, 점수, 상태, 출처, 최신 시각과 품질을 표시한다. 기본 기간 필터와 의미 검색 결과에서 상세로 이동한다.
- **상세**는 실제 시계열, 현재와 기준선, 점수 구성, 대표 문서, 출처·표본 한계를 표시한다. 시각은 UTC 원본과 KST 표시의 의미를 맞춘다.
- **산업 그래프**는 1~2홉 방향·산업 코드·표 기준 연도·단위와 근거를 제공한다. 거래 관계·관측·추론·가설을 라벨로 구분한다.
- **화면 상태**는 로딩·빈 결과·오류·오래된 데이터를 구분한다. 초기 갱신 30초를 목표로 중복 요청, 페이지 이동에 따른 취소, 타임아웃을 다룬다. Mock은 별도 개발 설정과 화면 표지를 사용한다.

일반 브라우저 요청은 Vite 개발 프록시 또는 운영 정적 서버의 동일 Origin으로 전달된다. `web/src/api.ts`는 기존 OpenAPI의 응답 스키마를 검증한다. 화면별 데이터 묶음은 Serving 세대를 고정하고 세대 불일치 시 폐기한 뒤 재조회한다. 운영 빌드는 합성 스냅샷을 기본 차단한다. [브라우저 검증 코드](../web/scripts/browser-smoke.mjs)

고급 필터, 사건 비교·이력, 북마크, 가중치 설정, RAG와 상세 운영·품질 화면은 P1이다. 사용자 계정, 회원가입, 외부 공개는 초기 범위 밖이다.

## v0.0.3 화면 개발 방향

R01a는 기존 S01의 실제 기사 행에서 현재 표시 가능한 전체 적격 목록을 페이지로 보여 준다. 기사 ID·리비전·허용 제목과 URL·출처·게시 세대를 먼저 검증한다. R01b에서는 같은 입력의 단일 기사 Topic과 상세 근거를 연결한다. 랭킹·관계·산업·검색마다 API와 화면을 함께 수용한다. 시계열은 1시간 조회를 지원하며 실제 버킷 해상도와 관측 공백을 표시한다. 기존 Vue의 조회 세대 고정, 409 재시작과 요청 취소, ECharts·Vue Flow와 상태 표현을 재사용한다. 일반 메뉴는 Topic을 중심으로 정리하고 Event는 별도 과거 분석 경로로 제안한다. 운영 상태는 Job 증거를, Pipeline Explorer와 Similarity Lab은 데이터·알고리즘의 근거를 표시한다. [화면과 개발 순서](NABI_0.0.3_PLAN.md) · [페이지·참조 계약 초안](../contracts/nabi_0.0.3_evolution.md)
