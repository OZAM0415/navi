# Backend 조회 계약 v1

## 공통 응답과 오류

`GET /health`는 프로세스 상태를 200으로 반환한다. `GET /ready`와 `GET /api/v1/status`는 데이터 준비 상태와 활성 세대, 산업·검색 가용성, 로딩 실패 여부를 제공한다. `/ready`는 정상 스냅샷이 하나도 없으면 503이다. 정상 스냅샷의 사건이 0개면 `data_state: empty`이며 조회는 빈 컬렉션을 반환한다. 이전 정상 데이터를 제공할 때는 `data_state: previous`와 `loading_failed`를 표시한다.

데이터 응답은 `dataset`, `serving_generation`, `gold_generation`, `catalog_generation`, `silver_snapshot`, `industry_generation`, `search_generation`, `analysis_as_of`, `scoring_version`과 `data`를 포함한다. `dataset`이 `mock`이면 화면에서 합성 검증 데이터임을 표시한다. 응답은 단일 스냅샷을 사용하며 `X-NABI-Serving-Generation`이 해당 세대를 명시한다. 이전 세대 사용 여부는 `stale`에 표시한다. 오류는 `{ "error": { "code": "event_not_found" } }` 형식의 404, 입력 형식이나 범위 위반의 422, 검색 본문이 32 KiB를 초과한 413, 데이터·산업·AI 기능이 준비되지 않은 503을 사용한다. 오류 응답에는 질의 문장, 내부 주소와 키를 포함하지 않는다.

## 조회

| 경로 | 데이터 및 필터 |
|---|---|
| `GET /api/v1/events` | 사건 목록, 대표 명칭과 문서 ID, 관측 시각, 현재 문서 수, 출처, 최신 시간창의 점수. `status`, `source`, `industry_code`, `sort` 필터 |
| `GET /api/v1/events/{event_id}` | 동일 사건 요약 및 가중치, 최신 시간창의 분석 상태 |
| `GET /api/v1/events/{event_id}/timeline` | 시간창·고유 언급 수·출처·기준선·5개 구성 점수·종합 점수·신뢰도. `start` 포함, `end` 제외이며 UTC offset 필요 |
| `GET /api/v1/events/{event_id}/documents` | 최신 문서 리비전의 허용 메타데이터와 원천·수집·해시 근거. `source` 필터 |
| `GET /api/v1/trends` | 사건 요약과 같은 모델, 종합 점수 내림차순이 기본. 사건 목록과 같은 필터를 적용 |
| `GET /api/v1/events/{event_id}/industries` | 관련성·근거·공식 거래 노드·간선·경로. `max_hops` 1~2, `node_limit` 1~100, `edge_limit`과 `path_limit` 1~500. 적용 필터·한도·전체 개수 및 `truncated` 표시 |
| `GET /api/v1/industries` | 현행 산업 Gold 네트워크에 나타난 공식 상품분류 코드·이름, 자료 작성기관·연도 |
| `GET /api/v1/sources` | 원천별 승인된 수집 상태, 이용 범위, 분석 가능 여부. 정책뉴스의 메타데이터 수집과 임베딩 권리 상태를 함께 표시 |

페이지가 있는 응답은 `data`에 `items`, `limit`, `offset`, `total`을 둔다. `limit`은 1~100 기본 20, `offset`은 0 이상이다. 사건 정렬은 `recent`, `trend`, `documents`를 지원하며 동률은 사건 ID 오름차순, 점수 `null`은 끝에 둔다. 시간창은 시작 시각 오름차순이다. 원천 필터는 고정 세대의 최신 소속 문서 기준이다. 산업 필터는 해당 산업으로 의미 매핑된 사건을 선택한다. 산업 Gold를 게시하지 않은 세대에서는 산업 조회와 산업 필터를 503으로 응답한다. `insufficient_baseline` 등의 상태와 Gold의 `null`은 그대로 유지한다.

Vue Flow에서 전체 관계의 `nodes[].id`는 공식 산업 코드, `edges[].source`는 공급 상품, `edges[].target`은 사용 부문이다. 금액은 원래 부호의 `amount_million_krw`이며, 경로는 원본 시트·셀 근거를 유지한다. `mappings[].relevance_score`, 추세 점수, 공식 거래량은 별도 응답 영역이다. 사건의 경제 영향 가설은 현재 응답 계약에 포함하지 않는다.

## 의미 검색

`POST /api/v1/search`는 JSON `{ "query": "합성 정책", "target": "documents", "top_k": 10 }`을 받는다. `target`은 `documents` 또는 `events`, `top_k`는 1~50이다. 선택 필터는 `sources` 배열(최대 10개), `event_id`, `industry_code`다. 질의는 공백 제거 후 1~2,000자이며 모델의 토큰 제한을 넘으면 422다. 출처와 사건·산업 필터는 Top-K 후보를 먼저 제한한다. 산업 필터는 사건 매핑에 연결된 문서·사건만 검색한다.

동일 Gold를 참조하는 FAISS 스냅샷을 고정하고 독립 AI 내부 API에서 질의 벡터를 받는다. 동일 모델 revision 및 전처리 계약이 검증되면 `matches`에 근거 문서와 사건 ID, `cosine_similarity`를 반환한다. 유사도는 벡터 간 내적에 근거한 검색 점수다. 관련 자료가 없으면 200과 빈 배열이다. 임베딩 연결 실패나 모델 불일치 시 503을 검색 경로에만 적용한다. 일반 조회는 기존 Serving 스냅샷으로 계속 처리한다.

실행 중 `/openapi.json`이 정확한 요청·응답 타입을 내보낸다. 루프백 Mock 구성에서 기록한 HTTP 예시는 개발·재현 문서에서 사용할 수 있다.
