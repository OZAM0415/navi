# Topic HTTP API v1

A01-D01~D05에서 승인한 합성 `mock`과 D01에서 명시적으로 설정한 `real` 활성 Topic 프로필의 읽기 계약이다. 일반 FastAPI 앱은 기존 [Event HTTP v1](backend_v1.md)을 유지하며 기본 Topic은 합성 프로필을 사용한다. `/health`는 프로세스, `/ready`와 `/api/v1/status`는 기존 Event 상태를 나타낸다. 실제 Topic의 준비 상태는 `GET /api/v1/topics?limit=1`의 응답으로 확인한다. 요청에서 데이터셋, 보관 프로필 및 파일 경로를 선택할 수 없다.

## 경로와 입력

| Method | Path | 입력 및 `data` |
| --- | --- | --- |
| GET | `/api/v1/topics` | `sort`, `source`, `industry_code`, 페이지. Topic 개요 목록 |
| GET | `/api/v1/topics/documents` | 페이지. 활성 S01 게시물의 전체 적격 기사 |
| GET | `/api/v1/topics/{topic_id}` | 기대 게시물 참조. 개요, Event 연결 상태, 산업 매핑 상태 또는 null |
| GET | `/api/v1/topics/{topic_id}/timeline` | `start`, `end`, `source`, 페이지. UTC 분석 창과 출처·발행기관 분해 |
| GET | `/api/v1/topics/{topic_id}/documents` | `source`, 페이지. 정확한 리비전을 가진 소속 문서 |
| GET | `/api/v1/topics/{topic_id}/events` | 페이지. 정확한 Event Catalog 세대와 ID, 표시 적격 근거 |
| GET | `/api/v1/topics/{topic_id}/industries` | 기대 게시물 참조, `max_hops`, `node_limit`, `edge_limit`, `path_limit`. 산업 매핑과 거래 그래프 |
| POST | `/api/v1/topics/search` | JSON의 `query`, `target`, `top_k`, `sources`, `topic_id` 및 선택적 기대 참조. 순위와 코사인 점수 |

하나의 S01 `open_active(allow_fallback=True)`로 선택한 뷰에서 필요한 코어·선택 조각을 캡처한다. HTTP 데이터는 같은 뷰의 `finalize_response()`가 반환한 조각으로 조인·정렬·필터·페이지를 적용해 만든다. 응답은 v2의 정확한 물리 사본에 고정된다. G01 전환 또는 공통 입력 재검증 실패 시 503을 반환한다. 현재 권리를 각 요청에서 확인하며, 중간 권리 변경은 캡처 범위 안에서 반영한다. 이전 페이지의 권리 판정을 보존하거나 복원하지 않는다.

## 공통 응답과 페이지

성공 응답은 `dataset`(`mock` 또는 `real`), `serving_generation`, `serving_publication`(v1은 null), `topic_gold_generation`, `topic_catalog_generation`, `topic_input_generation`, `silver_snapshot`, `analysis_as_of`, `input_as_of`, `published_at`, `stale`, `features`, `data`로 구성된다. 데이터셋은 서버 설정에 따라 고정된다. 시각은 UTC다. `stale`은 S01 동일 G01 이전 사본을 선택할 때만 true다. 새 활성 G01에 정상 S01이 게시되기 전에는 공통 조회가 503을 반환할 수 있다. 평가한 I01/F01의 상태는 `features.industry`/`features.search`에 담는다. 상태가 `ready`면 검증한 `generation` 및 F01 `publication`을 포함한다. 미평가 기능은 생략한다. 응답은 `Cache-Control: no-store`다.

페이지는 `items, limit, offset, total`을 가진다. `limit`은 1~100(기본 20), `offset`은 0 이상(기본 0)이다. total은 현재 적격 결과에 필터를 적용한 뒤 페이지 제한 전에 센다. 페이지 외 경로에도 선택적으로 기대 참조를 전달할 수 있다. `serving_generation`은 64자리 소문자 16진수, `serving_publication`은 `<serving_generation>-<32자리 소문자 16진수>`다. offset이 0보다 크면 논리 ID가 필수다. 물리 ID만 전달하거나 형식/접두어가 맞지 않으면 422다. 논리 ID만 지정한 요청은 v1을 가리킨다. 적격 뷰의 논리·물리 조합이 기대와 다르면 409다. 같은 논리 세대의 새 물리 사본도 포함한다. 이후 첫 페이지부터 재시작한다.

목록은 기본 최근 순으로 최신 창의 `last_mention_at` 내림차순, `trend`는 최신 창의 `trend_score` 내림차순, `documents`는 `catalog_document_count` 내림차순이다. 두 창 값의 null은 마지막이며 모든 동점은 Topic ID 오름차순이다. source는 고정 소속 문서가 해당 출처에 하나 이상 있는지를 뜻한다. industry_code는 I01에서 실제 매핑된 코드다. 이 필터를 사용한 요청은 I01이 필수다.

시계열 창은 `window_start`와 창 ID 순으로 반환한다. 타임존을 가진 start/end는 `window_start` 기준 UTC `[start,end)` 범위이며 start가 end 이상이면 422다. source는 창의 출처 분해 행만 제한한다. 창 전체 값과 발행기관 분해는 유지한다. 분석값 null, 관측 0, 미확인 발행기관의 null은 보존한다. 창이 없는 Topic도 목록에 있으며 최신 창은 null이다.

문서는 `(dataset, source, doc_id, revision_id)`로 소속과 조인한 뒤 `(source,doc_id,revision_id)`로 정렬한다. 표시 허용 범위의 `title`과 `canonical_url`을 제공하며 제한된 필드는 null이다. Topic 대표 제목과 문서 날짜는 제공하지 않는다. Event 연결은 `(event_generation,event_id)`로 정렬한다. 근거는 표시 적격인 `source, doc_id, revision_id`를 포함한다. 연결에 근거가 하나도 남지 않아도 연결은 유지된다.

## 수집 기사 목록 (R01a)

`GET /api/v1/topics/documents`는 활성 S01 `documents`를 `(source, doc_id, revision_id)` 오름차순으로 제공한다. Topic에 미할당된 문서와 분석 창 밖 문서도 포함한다. 동일한 논리·물리 게시물에서는 전체 `total`과 페이지 순서가 고정된다. `source`, `doc_id`, `revision_id`는 S01 문서 조회 키다. `title`과 `canonical_url`은 해당 리비전의 현재 저장·표시 권리를 필드별로 확인한다. 제한된 필드는 null이다. 링크는 사용자명이나 비밀번호가 없는 HTTP(S) 주소만 제공한다. 기사별 날짜는 게시물에 없다. 공통 응답의 분석 기준·입력 기준·게시 시각 및 `stale`로 게시물 최신성을 확인할 수 있다.

적격 문서를 담은 게시물은 Topic이 0개여도 조회된다. 적격 문서가 0개인 게시물은 200과 `items: []`, `total: 0`을 반환한다. 활성 게시물을 사용할 수 없으면 `503 topic_serving_not_ready`를 반환한다. 게시물이 교체되면 공통 409 규칙을 적용한다. 산업·검색 인덱스의 준비 여부와 독립적으로 조회할 수 있다. [S01 문서와 권리 계약](../serving/topic_v1.md)

## 산업 그래프

I01이 준비됐지만 해당 Topic이 `inactive`, `no_match`, `insufficient_evidence`이면 해당 상태와 빈 그래프를 담아 200으로 응답한다. `mapped`이면 매핑 점수, 순위, 권리 검증을 통과한 근거와 공식 거래 그래프를 반환한다. 한도 기본/최대는 노드 40/100, 간선 150/500, 경로 100/500이다. 홉 범위는 1~2이며 기본은 2다. 그래프의 간선 ID는 원본 표의 해시와 셀을 결합하며 공급→사용 방향, 부호 있는 백만원, 경로 내 순서를 보존한다. total은 홉 필터 적용 후 제한 전 개수다. 반환 간선은 반환 노드만 참조한다. 반환 경로는 보존된 간선만 순서대로 참조한다. 한도로 하나라도 빠지면 `truncated: true`다. 거래 관계와 산업 의미 관련성을 별개의 지표로 제공한다.

## 텍스트 의미 검색

기본 `target`은 `documents`, 다른 값은 `topics`다. 공백 제거 후 질의 1~2,000자, 본문 32 KiB, 정수 top_k 1~50(기본 10), sources 최대 10개, 내부 임베딩 512토큰 및 기본 5초 제한을 적용한다. 문서 검색은 sources와 topic_id의 교집합을 F01 후보 선택 단계에 적용한다. sources가 비었거나 생략되면 전체 출처를 대상으로 한다. Topic 검색은 `sources`와 `topic_id` 자체를 생략해야 한다. 빈 배열이나 null로 전달해도 422다. 모든 검색에서 `industry_code`는 422다.

고정 뷰와 일치하는 임베딩 공간의 설정을 검증하고 기존 내부 임베딩 클라이언트로 한 번 호출한다. 문서 리비전과 F01의 float32 코사인 점수·동점 규칙, 필터 이후 최대 top_k와 순서를 보존한다. Event와 Topic 검색은 한 프로세스의 기존 4개 실행 슬롯을 공유한다. 기대 게시물 참조를 확인한 뒤 슬롯을 요청한다. 검색 장애·포화 상태에서도 일반 조회 경로를 제공한다. A01 검증은 Mock AI를 사용한다.

임베딩 응답의 신원·자료형·차원·정규화를 먼저 확인한다. Topic 검색은 F01의 float32 입력에서도 기존 L2 절대 오차 `1e-5`를 확인한다. 두 검증 중 하나라도 실패하면 `503 embedding_unavailable`이다. 공통 입력 최종 검증에 실패하면 `503 topic_serving_not_ready`를 우선한다. 정상 벡터는 기존 F01 순위 계산에 수신 값 그대로 전달한다.

실제 질의 처리는 개발자가 승인한 사설 GPU Origin 및 별도 질의 토큰을 Backend에 설정한 경우에만 가능하다. 승인된 BGE-M3 CUDA 공간으로 사용자가 제출한 질의 한 건을 전송한다. 요청 식별자는 임의로 생성하며 원천 문서 ID, 제목·산업 설명, 벡터를 보존하는 저장소를 사용하지 않는다. 실제 출처 문서·산업 프로파일의 임베딩 권한과 질의 권한은 독립적이다. 전용 루프백 미리보기와 실데이터 조회 전용 구성은 `503 embedding_unavailable`을 반환한다. 공통 또는 F01 검증이 앞서 실패하면 해당 503을 반환한다.

## 오류와 부분 제공

| HTTP | 코드와 처리 |
| --- | --- |
| 200 | 정상 결과 또는 준비된 기능의 빈 결과. 상세의 산업이 부적격하면 `industry: null`과 평가 상태를 제공한다. |
| 404 | `topic_not_found`. 최종 검증을 통과한 코어에 경로의 Topic이 없다. |
| 409 | `topic_snapshot_changed`. 유효한 활성 뷰와 기대 참조 불일치. |
| 413 | `search_body_too_large`. 본문 제한 초과. |
| 422 | `invalid_request`, `invalid_time_range`, `invalid_search_query`. 요청 또는 토큰 제한 위반. |
| 500 | `internal_error` 또는 `response_validation_failed`. 예기치 않은 Backend 실패. |
| 503 | `topic_serving_not_ready`(공통), `industry_not_ready`(필수 I01), `search_index_not_ready`(필수 F01), `embedding_unavailable`, `search_busy`. |

오류는 Event와 동일한 `{"error":{"code":"..."}}`를 사용한다. 응답 DTO는 공개 필드만 포함한다. 내부 경로, 인증값, 원시 Manifest, 임베딩 키·벡터·벡터 해시, 권리 판정 참조는 노출하지 않는다. Event 연결로 이동하는 클라이언트는 Event 응답의 Catalog 세대가 연결의 `event_generation`과 일치하는지 확인한다.

A02는 화면 묶음에 정확한 Serving 조합을 넘기고 409에서 묶음 전체를 폐기한다. 필터나 정렬을 바꾸면 offset을 0으로 초기화한다. 200 빈 결과, null 수치, 관측 0, 기능 불가, stale 및 그래프 잘림을 각각 표시한다. `event_links_status`는 Event 연결 존재 여부이고 근거 표시 여부와 독립적이다.

## Backend 프로필 설정

`NABI_API_TOPIC_PROFILE`은 기본 프로필의 합성 `v1/mock/active` G01 JSON 설정 파일을 가리킨다. 필수 절대 경로는 `serving_root`, `topic_gold_profile`, `silver`, `collections`, `input`, `catalog`, `rights`, `space`, `policy`다. 선택 연결에는 `industry_profile`과 `industry_captures` 또는 `search_root`와 비어 있지 않은 `search_snapshots` 목록을 함께 지정한다. Snapshot 목록은 F01의 정확한 원본 Spark 교환본을 가리킨다. 설정을 열 수 없으면 Topic 경로에서 503을 반환한다.

운영 검증용 `NABI_API_TOPIC_REAL_ROOT`는 동일한 스키마의 `topic-profile.json`을 전용 실제 데이터 루트에서 읽는다. 작성자는 S01 게시 성공 뒤 이 JSON을 원자적으로 교체한다. Backend는 요청 시작 시 파일을 읽어 내용이 달라진 경우에만 프로필을 다시 구성한다. 각 요청은 선택한 S01 뷰를 그대로 사용한다. 파일 누락·검증 실패 시 503을 반환한다. 기존 Event 설정은 독립적으로 유지한다. `NABI_API_REAL_QUERY_AI_ORIGIN` 및 `NABI_AI_REAL_QUERY_TOKEN`은 실제 질의 승인 이후 함께 설정한다. GPU 서비스의 질의 전용 토큰과 일치해야 한다.

`python -B -m api.real_preview`는 `NABI_REAL_PREVIEW_ROOT` 아래의 `topic-profile.json`을 읽고 `127.0.0.1:18696`에서 Topic과 `/health`를 제공한다. 실제 프로필 경로는 전용 루트 내의 절대 경로이며 심볼릭 링크를 통과할 수 없다. 기존 수집 원장의 기준 경로인 `collections`는 전용 루트 자체도 허용한다. `silver`는 실제 `v1/real` 파티션을, `topic_gold_profile`은 `v1/real/active`의 G01 프로필을 가리킨다. 임베딩 공간은 문서용 BGE-M3의 고정 CUDA 공간이고 정책뉴스 출처 범위를 사용한다. 유효한 활성 게시물이 없으면 `503 topic_serving_not_ready`다.

## OpenAPI와 합성 예제

[합본 OpenAPI](openapi.topic.v1.json)는 [실제 운영 상태 경로](operations_status_v1.md)와 [R01b v2 목록·상세](../topics/catalog_v2.md#api와-웹)를 포함한 일반 앱의 경로를 담는다. 기존 Event 전용 [OpenAPI](openapi.v1.json)는 Vue의 입력이다. [저장된 합성 HTTP 요청과 응답](topic_examples/http.json)은 로컬 루프백의 실제 v1 결과다. R01a의 예제 키는 `article_list`다. 예제의 정확한 ID는 그 실행에서 선택한 합성 게시물에 해당한다. [재현 명령과 성능](../../docs/TOPIC_API.md)

## Topic Candidate 조회

`GET /api/v1/topics/candidates`는 별도 Candidate 게시물을 읽는다. `limit`의 기본값은 20(1~100)이고 `offset` 기본값은 0이다. `offset > 0`이면 정확한 `candidate_generation`(64자리 소문자 SHA-256)이 필요하다. 세대가 달라지면 `409 topic_candidate_snapshot_changed`, 후보 게시물을 검증할 수 없으면 `503 topic_candidates_unavailable`이다. 승인된 후보가 없는 게시물은 200과 빈 `items`를 반환한다. 다른 Topic API와 동일하게 `Cache-Control: no-store`가 적용된다.

응답은 `dataset`, `candidate_generation`, `topic_input_generation`, `similarity_threshold`, `data`를 담는다. `data`는 `items`, `limit`, `offset`, `total`이며 각 그룹은 `candidate_id`, `document_count`, `min_similarity`, `max_similarity`, `documents`를 갖는다. 기사 행의 `document_id`와 `document_revision`은 근거 식별자 표시 권리가 없으면 둘 다 null이다. `title`과 HTTP(S) `url`은 각각의 현재 표시·저장 권리를 적용하며 누락된 값은 null이다. 모두 표시 불가한 기사 행은 제외한다. 그룹의 유사도와 문서 수는 고정되고 현재 권리에 따라 기사의 표시 범위가 바뀔 수 있다. Confirmed Topic 경로의 페이지 참조는 기존 S01 계약을 사용한다.

[Candidate 저장과 현재 권리](../topics/candidates_v1.md)
