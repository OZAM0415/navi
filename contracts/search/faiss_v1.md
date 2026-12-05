# FAISS 검색 세대 v1

## 입력과 권리

Spark `jobs.batch.search_snapshot`은 정상 추세 Gold의 `silver_snapshot`, `catalog_generation`, `analysis_as_of`를 고정한다. Gold와 같은 방식으로 Silver의 관측 이력을 읽어 문서별 최신 리비전을 먼저 선택한다. 해당 리비전의 Silver Pending에서 `pending` 상태를 확인하고, 하나라도 `blocked_source_rights` 근거가 있으면 제외한다. 확인된 리비전에서 `embedded`이고 동일 데이터셋·모델 ID/revision·전처리 버전·모드·1,024차원인 임베딩만 조인한다. 최신 리비전이 차단됐거나 임베딩이 없으면 이전 리비전으로 대체하지 않는다. 현재 NABI에서 준비된 검색 입력은 합성 데이터다. [Silver 계약](../silver/bronze_to_silver_v1.md) · [AI 임베딩 계약](../ai/embedding_v1.md)

문서 인덱스의 키는 `doc_id`이며 승인된 문서가 해당 카탈로그에 할당돼 있으면 `event_id`를 붙인다. 사건 인덱스의 키는 `event_id`이며, 추세 Gold에 존재하고 현재 멤버가 있는 사건의 대표 문서가 동일 리비전으로 검색 대상일 때 대표 문서 벡터를 사용한다. 두 매핑은 `doc_id`, `revision_id`, `source`, `source_record_id`, `collection_id`, `bronze_sha256`, 선택적 `canonical_url` 및 `event_id`를 돌려준다.

`snapshot.json`은 입력 공간과 참조 세대 및 교환 파일의 SHA-256을 담는다. `parquet/documents`, `parquet/events`가 검색 벡터의 재구축 입력이며 Spark가 같은 행을 `exchange/<kind>/`의 JSONL로 출력한다. 검색 빌더는 두 계층의 `_SUCCESS` 및 교환 파일 체크섬을 확인한다. Parquet에서 교환 파일을 재생성할 때 Spark로 새 스냅샷을 게시한다. Silver·Gold·Pending 계약을 그대로 사용한다.

## 벡터와 검색

`IndexFlatIP`의 연속 float32 벡터와 안정적으로 정렬한 키의 매핑을 사용한다. 1,024차원, 유한값, 비영벡터 및 단위 길이 오차 `1e-5`를 확인하고 float32 반올림 오차를 보정한다. 같은 키와 리비전·근거·벡터가 반복되면 한 번만 넣으며 충돌하면 게시를 중단한다. 서로 다른 문서의 정규화 벡터 바이트가 같을 때도 인덱스에서 한 좌표를 공유하며, 문서마다 별도 근거 매핑을 보존한다.

정규화 질의와 저장 벡터의 내적은 코사인이다. `IndexFlatIP`의 조밀한 행 ID에 JSONL의 같은 줄 번호가 대응하고, 각 줄은 하나의 벡터를 사용하는 근거 목록이다. 원천·사건 필터는 벡터 ID 후보와 반환 가능한 근거를 먼저 좁힌다. 정확한 후보 집합에서 Top-K를 계산한 뒤 동률 경계에서는 그 점수의 모든 후보를 복원해 키 사전순으로 정렬한다. 빈 인덱스는 빈 결과를 돌려주고 K가 후보 수를 넘으면 유효 후보만 반환한다.

## 게시, 재시작과 서빙

| 산출물 | 용도 |
|---|---|
| `documents.faiss`, `events.faiss` | 문서·사건의 CPU `IndexFlatIP` |
| `documents.jsonl`, `events.jsonl` | FAISS 행 ID별 출처와 문서·사건 근거 |
| `manifest.json` | 스키마와 인덱스 세대, Silver·Gold·카탈로그 참조, 데이터셋·모델 ID/revision·전처리·모드·차원, float32와 인덱스 유형, 벡터·근거 개수, ID 매핑 및 파일 SHA-256, 생성 시각 |
| `current.json` | 정상 게시물과 직전 정상 게시물의 로컬 경로 |

동일한 참조 및 벡터·근거를 정규화한 내용으로 세대 ID를 만든다. 단일 작성자가 준비 디렉터리에 네 파일을 쓴 뒤 체크섬과 FAISS 재로딩을 검증하고 포인터를 교체한다. 중단 시 이전 포인터에서 계속 읽을 수 있다. 손상된 게시물은 검증에서 제외하며, 같은 원본으로 재구축하면 동일 논리 세대가 새 파일 위치에서 게시된다. 서빙 로더는 요청에 고정한 참조와 공간에 해당하는 정상 세대만 연다. 파일은 신뢰하는 게시자 전용 로컬 디렉터리에서만 읽고, 직렬화된 FAISS를 열기 전에 네 파일의 체크섬을 확인한다.

향후 Backend는 Gold를 선택한 뒤 워커별로 `load_current`를 호출해 한 세대를 메모리에 올린다. `search_text`는 내부 AI API 계약으로 임베딩을 요청하고, 같은 공간의 벡터로 문서 또는 사건을 검색한다. 임베딩 서비스 실패는 `SemanticUnavailable`로 전달해 의미 검색에만 503을 매핑할 수 있다. 요청은 Spark와 인덱스 재게시를 실행하지 않는다. [API 연동 준비](../../docs/05_API_UI.md)
