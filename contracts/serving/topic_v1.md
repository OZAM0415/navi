# Topic Serving v1

새 비공개 실제 프로필의 G01 캡처는 운영 소스 범위를 고정한다. S01은 이 범위와 정확한 리비전·모델·세대를 확인해 기존 Silver 제목과 링크를 투영한다. 기존 정책 기반 프로필은 저장된 정책 및 해당 시점의 읽기 계약을 유지한다. [운영 소스 범위](../../docs/adr/0016-source-scoped-private-analysis.md)

S01은 하나의 G01 세대를 기준으로 읽기용 JSONL을 게시한다. 현재 지원하는 Dataset은 `mock`이다. G01은 필수다. I01과 F01은 각각 적격할 때 연결한다. F01은 I01에 의존하지 않는다. Topic 배정, trend-v1, Coverage, 산업 의미 점수 및 FAISS 순위는 상위 산출물이 결정한다.

## 행의 단위

| 데이터셋 | 논리 키 |
| --- | --- |
| topics | topic_id |
| topic_windows | topic_window_id |
| topic_window_sources | topic_window_id, source |
| topic_window_publishers | topic_window_id, publisher_id |
| corpus_windows | window_start |
| corpus_window_sources | window_start, source |
| corpus_window_publishers | window_start, publisher_id |
| documents | dataset, source, doc_id |
| topic_documents | topic_id, dataset, source, doc_id, revision_id |
| topic_events | topic_id, event_generation, event_id |
| topic_industry_status | topic_id |
| topic_industries, topic_industry_nodes | topic_id, industry_code |
| topic_industry_evidence | topic_id, industry_code, source, doc_id, revision_id |
| topic_industry_edges | topic_id, source_sha256, cell |
| topic_industry_paths | topic_id, route_id |

G01과 I01의 컬럼과 값은 각 원본 계약을 따른다. JSON의 숫자, 문자열, 배열, 불리언 및 null 표현을 보존한다. 확인된 0, null, `insufficient_baseline`, Coverage와 `no_match`, 거래 방향·부호·백만원 단위·셀·경로 순서를 보존한다. 보조 테이블 `topic_latest_windows`는 Topic별 마지막 원본 창 행을 그대로 담는다. 창이 없는 Topic은 목록에 남고 최신 창은 null이다.

문서는 전체 고정 Topic Input의 참조에서 만든다. 각 행에 `revision_id`, `embedding_key`, `vector_sha256`을 갖는다. `title`, `canonical_url`은 정확한 Silver 리비전에서 고정 시점의 `persist_metadata`와 `display_evidence` 및 게시 시점의 동일 권리 검증을 통과한 경우에만 기록한다. 반환 직전에도 두 목적을 확인한다. Topic이나 I01 근거에 같은 문서 필드를 복제하지 않는다. 미할당 문서와 집계 창 밖 문서를 포함한다. Topic 연결은 Catalog의 정확한 문서 리비전을 참조한다. Event 연결은 Catalog의 `event_generation`과 해당 Event ID 및 두 Catalog에 연결된 근거 리비전이다. Event 연결이 없으면 빈 목록을 제공한다.

## 게시와 검증

프로필 경로는 `v1/<dataset>/<active|pit|backfill>/<g01_settings_id>/`다. 논리 세대 ID `generation`은 공통 입력 참조, 선택 기능의 정확한 참조와 상태 및 테이블 증거의 결정적 SHA-256이다. 게시 시각과 물리 게시물 ID는 이 해시의 입력에서 제외한다. JSONL과 상위 G01·I01·F01 참조의 의미를 유지한다.

### 물리 게시물 및 포인터 v2

- v1 Manifest는 `generations/<generation>/`의 기존 형식으로 읽는다. 새 v2 Manifest는 `publications/<publication>/`에 저장하고 기존 `generation`, `identity`, `published_at`에 `publication`을 추가한다. `schema_version`은 정수 `2`다. `publication`은 `<generation>-<32자리 소문자 16진수>`이며 디렉터리 이름과 일치해야 한다. 같은 논리 해시의 복구본은 새 물리 ID를 받는다.
- v1 `current.json`의 `current`와 `previous`는 기존 64자리 해시다. v2 `current.json`은 정수 `schema_version: 2`, `current`, `previous`, `parent`, `analysis_as_of`, `input_as_of`를 가진다. 두 참조의 형식은 `{"generation": "<논리 해시>", "publication": "<물리 ID>"}`다. `publication: null`은 v1 경로를 가리키며, `previous: null`은 이전 참조가 없음을 뜻한다. 같은 논리 해시의 서로 다른 물리 참조를 현재와 이전으로 함께 둘 수 있다.
- 새 Reader는 두 형식을 읽는다. `open_exact(generation)`은 기존 v1 위치만 연다. v2 정확 조회는 `open_exact(generation, publication=publication)`을 사용한다. 양쪽 모두 다른 사본으로 대체하지 않는다. 기존 Reader는 v2 포인터와 v2 물리 디렉터리를 읽을 수 없다. Reader를 먼저 전환하고 같은 프로필에 v2 Writer만 실행한다. 정상 v1 헤드를 그대로 재사용할 때는 포인터를 다시 쓰지 않는다.
- Writer는 같은 논리 세대에서 선언된 모든 테이블을 검증할 수 있는 게시물을 재사용하며 현재 참조가 적격이면 우선한다. 손상된 게시물의 바이트는 보존한다. 재사용할 수 있는 게시물이 없으면 검증된 Stage를 별도 물리 디렉터리에 설치한다. 현재 및 이전 참조는 동일 G01 코어 검사를 거친 기존 우선순위를 적용한다.

공통 입력 바인딩은 G01 Generation, Manifest와 capture 해시, 설정, Catalog, Topic Input, Silver 배치, Coverage, 고정 Rights, Topic Policy, Embedding Space, 분석 모드 및 두 기준 시각을 포함한다. I01은 정확한 Generation, 프로필과 검증된 자산 캡처에 연결한다. F01은 논리 세대 및 실제 물리 게시물, 물리 Manifest가 가리키는 원본 스냅샷과 해당 Parquet 검증 증거에 연결한다. FAISS 파일과 벡터는 원본에 둔다. 동일 논리 인덱스가 재사용되더라도 증거는 그 물리 게시물의 원본이어야 한다. 스냅샷 이동 시 전용 형제 경로 `.topic-search-snapshots/verified-parquet/`의 정확한 증거와 입력을 함께 보존한다. 로컬 작성자와 파일 권한을 신뢰한다.

Spark는 고정 입력에서 기대 행의 키와 내용에 대한 증거를 만들고 Staging의 JSONL을 다시 읽어 비교한다. 유일성 및 참조를 검증한다. 파일 체크섬과 행 수는 이 비교에 추가로 기록한다. 게시 직전 G01, 상위 입력 권리 및 선택 바인딩을 재검증한다. 단일 작성자는 비공개 Staging에서 파일과 디렉터리를 동기화하고, 최종 가드 안에서 정확한 파일 목록·Manifest·체크섬을 다시 확인한다.

새 세대의 보관 게시 확정 지점은 불변 세대 디렉터리의 원자적 이동이다. 활성화하는 경우 단일 작성자와 상위 입력 잠금 아래 `current.json`의 새 내용을 먼저 비공개 파일에 동기화한다. 새 사본을 설치한 뒤 대상 게시 디렉터리, `.staging`, 프로필 루트를 동기화한다. 기존 사본을 재사용할 때는 파일과 사본 디렉터리도 동기화한다. 현재 포인터를 유지하는 재사용에도 같은 동기화를 적용한다. 그 뒤 재사용하거나 활성화할 정확한 사본의 파일 목록·Manifest·체크섬을 확인한다. 세대 디렉터리 이동 직전과 포인터 교체 직전에 권리 유효 시각을 확인한다. `current.json`의 원자적 교체가 활성화의 확정 지점이며 교체 뒤 프로필 루트를 동기화한다.

포인터 교체 전에 검증이나 동기화가 실패하면 기존 포인터 내용을 유지한다. 이미 공개된 불변 세대는 남을 수 있다. 재시도에서는 사본을 다시 동기화하고 검증하며, 보관·정확 조회에서는 현재 권리와 파일을 검증한다. 포인터 교체 후 동기화 오류는 호출자에게 전달하며, 다음 실행에서 이미 활성화된 사본을 검증하고 다시 동기화할 수 있다. 확정 후 권리·무결성 변화는 Reader가 현재 상태와 부분 제공 계약에 따라 판정한다. 단일 작성자 잠금과 비공개 Staging은 규약을 따르는 작성자를 직렬화한다. 잠금 밖에서 일어나는 파일 변경은 Reader 검증의 대상이다. [재현](../../docs/TOPIC_SERVING.md#게시-재시도-동기화와-최종-가드)

## 읽기 및 복구

기능 상태는 `ready`, `not_ready`, `corrupt`, `stale_parent`, `unavailable`이다. `ready`의 빈 결과와 기능 장애를 구분한다. 공통 권리·리비전·G01 확인 실패 시 전체를 차단한다. 선택 기능의 독립 검증 실패는 해당 기능에만 적용한다. 권리 만료는 권리 파일 해시가 같은 경우에도 확인한다. 권리 검증은 처음과 반환 직전에 수행하며 검색 계산 중 권리 잠금을 보유하지 않는다.

고정한 [Topic Input v1](../input/topic_input_v1.md)의 JSONL 행이 객체 형식이나 필수 키 검사를 통과하지 못하면 공통 입력 검증에 실패한다. 같은 G01이 가리키는 세대를 검증하므로 해당 입력을 사용하는 신규 활성·정확·보관 조회는 뷰를 열 수 없다. 이미 고정된 뷰는 기존 논리 세대·물리 게시물 참조를 담은 `unavailable`을 반환한다.

Spark 게시 단계는 F01의 정확한 연결과 논리 모집단 증거를 검증한다. Backend는 검색 기능을 처음 `ready`로 제공할 때 해당 원본 교환본에서 Topic Centroid와 문서 벡터를 읽고, F01과 같은 L2 정규화·float32 변환 결과를 실제 FAISS 좌표와 대조한다. 각 좌표가 공유하는 모든 논리 키가 그 좌표와 일치해야 한다. 검증 결과는 정확한 물리 게시물 Manifest, 원본 스냅샷 및 증거에 묶어 메모리에 보관한다. 현재 권리·파일·참조 검증은 계속 수행한다. 벡터 불일치는 검색의 `corrupt` 상태로 처리하고 코어와 산업 기능은 독립적으로 검증한다.

Active 조회는 **현재 활성 G01**의 포인터가 지정한 정확 참조만 연다. 명시적으로 fallback을 허용한 경우 같은 G01의 `previous`를 검사한다. 코어가 적격이고 선택 기능만 손상된 게시물은 부분 제공한다. PIT·Backfill 보관 조회는 각각의 프로필과 지정 G01 안에서 v1·v2 물리 후보를 조사한다. 분석 시각, 입력 시각, 게시 시각, 논리 ID 및 물리 ID 내림차순으로 검사한다. 기존 v1 물리 ID 정렬값은 빈 문자열이다. 보관 및 정확 조회는 포인터와 독립이며 쓰기 동작이 없다. PIT는 입력 가용성을 의미한다.

## A01 전달

내부 읽기 뷰는 Serving 논리 세대와 정확한 물리 게시물, Dataset, 모드, 두 기준 시각, 선택 및 복구 상태, 정확한 상위 세대와 기능별 제한 상태를 제공한다. v2 응답은 `serving_generation`과 `serving_publication`을 함께 반환한다. 요청은 처음 선택한 물리 디렉터리와 Manifest를 고정하고 반환 직전 현재 적격성을 다시 확인한다. 요청 도중 활성 G01이 바뀌면 실패한다. 같은 논리 세대가 복구되더라도 기존 요청은 원래 물리 게시물의 검증 결과를 사용한다. 시계열·그래프·검색 인덱스는 지연 적재한다. 검색 결과는 F01의 순위와 점수를 유지하고 표시 허용 필드만 붙인다.

I01의 근거 문서 식별자와 Topic–Event의 중첩 근거는 최초 읽기에서도 정확한 문서·리비전의 현재 표시 권리를 확인한다. `read("topic_events")`는 `source`, `doc_id`, `revision_id`의 표시가 모두 허용된 근거만 반환한다. 모든 근거가 제한돼도 이미 연결된 Event의 행과 `linked` 상태를 유지하고 `evidence`는 빈 목록을 반환한다. I01의 내부 임베딩 및 판정 참조는 비공개로 둔다.

A01에서 HTTP, 세대 기반 페이지네이션 및 텍스트 임베딩을 연결한다. [G01](../gold/topic_trends_v1.md), [I01](../industry/topic_mapping_v1.md), [F01](../search/topic_faiss_v1.md), [Rights v1](../input/source_rights_v1.md).

### 최종 응답 검증 경계

A01의 조합 응답은 고정 뷰 하나에서 읽고, 최종 반환 전에 실제 사용한 기능과 응답에 남길 문서·리비전·필드를 다시 검사해야 한다. 표시 권리만 변경되면 해당 필드와 근거 식별자부터 제한한다. 공통 권리나 상위 세대가 달라지면 응답을 폐기한다.

1. 요청을 시작할 때 `TopicServingView` 하나를 연다. 같은 뷰의 `overview_part()`, `read_part()`, `search_part()`로 필요한 결과를 캡처한다. `overview_part()`는 공통 코어 결과를 캡처한다. 표시 권리의 대상이 되는 필드와 근거는 각 읽기의 반환 시점에 허용된 범위로 캡처한다.
2. 실제 응답에 사용하는 조각만 이름과 함께 `view.finalize_response(parts)`에 전달한다. 별도로 연 뷰의 조각은 세대 ID가 같아도 거부한다. 이 검증은 새 Serving을 열거나 fallback을 선택하지 않는다.
3. 반환값의 `status`가 `ready`이면 `parts`에 남은 조각으로만 최종 응답을 조합한다. `features`는 포함을 요청한 선택 기능의 최종 상태를 담는다. 선택 기능이 부적격하면 해당 기능의 조각을 모두 제외한다. 적격 기능의 빈 결과는 빈 목록으로 남긴다. `feature_references`는 이 검증에서 `ready`인 기능의 정확한 세대, F01 물리 ID, I01 표 출처를 보존한다. HTTP는 그중 공개 계약의 필드만 사용한다. 공통 검증에 실패하면 `unavailable`과 고정 Serving 논리 세대를 반환하고, v2에서는 고정 물리 게시물도 함께 반환한다.

최종 권리 가드 안에서 한 시각을 기준으로 캡처된 정확한 문서·리비전을 판정한다. 문서와 문서 검색의 제목·URL은 `persist_metadata`와 `display_evidence`를 필드별로 확인하고 제한된 값을 `null`로 보낸다. I01 근거 행과 S01 Topic–Event의 중첩 근거는 `source`, `doc_id`, `revision_id`를 함께 표시할 수 있을 때만 남긴다. 문서 조회 키, Topic–Event 연결과 검색 점수·순위는 유지한다. 최종 응답의 표시 범위는 실제 캡처에 포함된 적격 결과로 한정한다. 캡처 후 표시 권리가 허용되면 이후 요청의 새 읽기에서 해당 결과를 다시 판정한다. 공통 가드가 실행되는 동안 권리 유효 시각 경계를 넘으면 기존 규칙대로 응답 전체가 `unavailable`이다. `validate_current()`는 공통 또는 개별 기능의 상태 확인에 사용한다. [실행 예](../../docs/TOPIC_SERVING.md#a01-응답-검증-실습)
