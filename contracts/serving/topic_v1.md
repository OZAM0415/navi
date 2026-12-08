# Topic Serving v1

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

`v1/<dataset>/<active|pit|backfill>/<g01_settings_id>/generations/<generation>/` 아래에 논리 테이블별 JSONL과 Manifest를 저장한다. 같은 경로 범위의 `current.json`에 현재와 이전 세대 및 입력 Freshness 비교용 기준을 기록한다. 세대 ID는 공통 입력 참조, 선택 기능의 정확한 참조와 상태 및 테이블 증거의 결정적 SHA-256이다. 게시 시각은 세대 ID의 입력에서 제외한다.

공통 입력 바인딩은 G01 Generation, Manifest와 capture 해시, 설정, Catalog, Topic Input, Silver 배치, Coverage, 고정 Rights, Topic Policy, Embedding Space, 분석 모드 및 두 기준 시각을 포함한다. I01은 정확한 Generation, 프로필과 검증된 자산 캡처에 연결한다. F01은 논리 세대 및 실제 물리 게시물, 물리 Manifest가 가리키는 원본 스냅샷과 해당 Parquet 검증 증거에 연결한다. FAISS 파일과 벡터는 원본에 둔다. 동일 논리 인덱스가 재사용되더라도 증거는 그 물리 게시물의 원본이어야 한다. 스냅샷 이동 시 전용 형제 경로 `.topic-search-snapshots/verified-parquet/`의 정확한 증거와 입력을 함께 보존한다. 로컬 작성자와 파일 권한을 신뢰한다.

Spark는 고정 입력에서 기대 행의 키와 내용에 대한 증거를 만들고 Staging의 JSONL을 다시 읽어 비교한다. 유일성 및 참조를 검증한다. 파일 체크섬과 행 수는 이 비교에 추가로 기록한다. 게시 직전 G01, 상위 입력 권리 및 선택 바인딩을 재검증한다. 단일 작성자가 비공개 Staging을 동기화한 후 불변 디렉터리와 포인터를 차례대로 게시한다.

새 세대의 보관 게시 확정 지점은 불변 세대 디렉터리의 원자적 이동이다. 활성화하는 경우 단일 작성자와 상위 입력 잠금 아래 `current.json`의 새 내용을 먼저 비공개 파일에 동기화한다. 세대 디렉터리 이동 직전과 포인터 교체 직전에 권리 유효 시각을 확인한다. `current.json`의 원자적 교체가 활성화의 확정 지점이다.

포인터 교체 전에 권리 경계를 넘으면 기존 포인터 내용을 유지한다. 그 전에 적격 상태에서 이미 공개된 불변 세대는 남을 수 있으며, 보관·정확 조회와 재사용에는 각각의 현재 검증을 거친다. 확정 후 권리 만료는 게시 결과를 뒤집지 않으며 이후 조회의 현재 적격성에 반영한다. 파일 교체나 동기화의 I/O 오류는 기존 호출자에게 전달한다. [재현](../../docs/TOPIC_SERVING.md#게시-확정-경계-실습)

## 읽기 및 복구

기능 상태는 `ready`, `not_ready`, `corrupt`, `stale_parent`, `unavailable`이다. `ready`의 빈 결과와 기능 장애를 구분한다. 공통 권리·리비전·G01 확인 실패 시 전체를 차단한다. 선택 기능의 독립 검증 실패는 해당 기능에만 적용한다. 권리 만료는 권리 파일 해시가 같은 경우에도 확인한다. 권리 검증은 처음과 반환 직전에 수행하며 검색 계산 중 권리 잠금을 보유하지 않는다.

Spark 게시 단계는 F01의 정확한 연결과 논리 모집단 증거를 검증한다. Backend는 검색 기능을 처음 `ready`로 제공할 때 해당 원본 교환본에서 Topic Centroid와 문서 벡터를 읽고, F01과 같은 L2 정규화·float32 변환 결과를 실제 FAISS 좌표와 대조한다. 각 좌표가 공유하는 모든 논리 키가 그 좌표와 일치해야 한다. 검증 결과는 정확한 물리 게시물 Manifest, 원본 스냅샷 및 증거에 묶어 메모리에 보관한다. 현재 권리·파일·참조 검증은 계속 수행한다. 벡터 불일치는 검색의 `corrupt` 상태로 처리하고 코어와 산업 기능은 독립적으로 검증한다.

활성 조회는 언제나 **현재 활성 G01**의 Serving만 선택한다. 명시적으로 fallback을 허용한 경우 동일 활성 G01의 적격 이전 Serving을 선택할 수 있다. 정확한 세대 조회는 포인터와 무관하며 대체 결과를 반환하지 않는다. 보관 조회는 G01과 범위를 고정하고 적격 후보를 입력 시각, 게시 시각 및 세대 ID의 결정적인 내림차순으로 확인한다. 보관 및 정확 조회는 포인터를 변경하지 않는다. PIT는 입력 가용성을 의미하며 과거 Serving이 이미 게시됐다는 의미로 사용하지 않는다.

## A01 전달

내부 읽기 뷰는 Serving 세대, Dataset, 모드, 두 기준 시각, 선택 및 복구 상태, 정확한 상위 세대와 기능별 제한 상태를 제공한다. 활성 요청은 시작에서 뷰를 고정하고 반환 직전 현재 적격성을 다시 확인한다. 요청 도중 G01이 바뀌면 실패한다. 같은 G01의 다른 Serving 게시가 끼어들어도 기존 요청은 같은 뷰를 유지한다. 시계열·그래프·검색 인덱스는 지연 적재한다. 검색 결과는 F01의 순위와 점수를 유지하고 표시 허용 필드만 붙인다.

I01의 근거 문서 식별자는 현재 표시 허용을 확인하고 내부 임베딩 및 판정 참조는 비공개로 둔다.

A01에서 HTTP, 세대 기반 페이지네이션 및 텍스트 임베딩을 연결한다. [G01](../gold/topic_trends_v1.md), [I01](../industry/topic_mapping_v1.md), [F01](../search/topic_faiss_v1.md), [Rights v1](../input/source_rights_v1.md).

### 최종 응답 검증 경계

A01의 조합 응답은 고정 뷰 하나에서 읽고, 최종 반환 전에 실제 사용한 기능과 응답에 남길 문서·리비전·필드를 다시 검사해야 한다. 표시 권리만 변경되면 해당 필드와 근거 식별자부터 제한한다. 공통 권리나 상위 세대가 달라지면 응답을 폐기한다.

1. 요청을 시작할 때 `TopicServingView` 하나를 연다. 같은 뷰의 `overview_part()`, `read_part()`, `search_part()`로 필요한 결과를 캡처한다. `overview_part()`는 공통 코어 결과를 캡처한다.
2. 실제 응답에 사용하는 조각만 이름과 함께 `view.finalize_response(parts)`에 전달한다. 별도로 연 뷰의 조각은 세대 ID가 같아도 거부한다. 이 검증은 새 Serving을 열거나 fallback을 선택하지 않는다.
3. 반환값의 `status`가 `ready`이면 `parts`에 남은 조각으로만 최종 응답을 조합한다. `features`는 포함을 요청한 선택 기능의 최종 상태를 담는다. 선택 기능이 부적격하면 해당 기능의 조각을 모두 제외한다. 적격 기능의 빈 결과는 빈 목록으로 남긴다. 공통 검증에 실패하면 `unavailable`과 고정 Serving 세대만 반환한다.

최종 권리 가드 안에서 한 시각을 기준으로 캡처된 정확한 문서·리비전을 판정한다. 문서와 문서 검색의 제목·URL은 `persist_metadata`와 `display_evidence`를 필드별로 확인하고 제한된 값을 `null`로 보낸다. I01 근거 행과 S01 Topic–Event의 중첩 근거는 `source`, `doc_id`, `revision_id`를 함께 표시할 수 있을 때만 남긴다. 문서 조회 키, Topic–Event 연결과 검색 점수·순위는 유지한다. 이전 읽기에서 이미 제거된 값과 근거는 되살리지 않는다. 공통 가드가 실행되는 동안 권리 유효 시각 경계를 넘으면 기존 규칙대로 응답 전체가 `unavailable`이다. `validate_current()`는 공통 또는 개별 기능의 상태 확인에 사용한다. [실행 예](../../docs/TOPIC_SERVING.md#a01-응답-검증-실습)
