# R01b 기사 기반 Topic 계약

## Catalog와 근거

현재 Topic Input의 적격 리비전 하나에 Topic 하나를 만든다. R01b의 생성 방법은 `singleton`이다. 기사 수, 독립 기원, 출처 수 및 다른 기사와의 코사인 비교는 생성 판단에 쓰이지 않는다. 동일 기사 ID의 여러 리비전 중 현재 Input이 확정한 리비전을 사용한다. 원천·기사 중복 제거는 Input의 책임이다.

- `topic_id`는 `topic-v2-`와 `(dataset, source, doc_id)`의 정규 JSON SHA-256을 결합한다. 같은 기사에서 정당한 리비전 교체가 발생해도 Topic ID는 유지된다.
- `representative`와 `anchor`는 입력의 `source, doc_id, revision_id, embedding_key, vector_sha256`을 가리킨다. Anchor 벡터와 Centroid는 입력의 L2 검증 벡터를 그대로 사용한다.
- `members`에는 `topic_id`와 정확한 문서 참조 및 배정 방법을 별도로 담는다. 이 Slice의 생성기는 한 건씩 배정하며, 관계 형식은 여러 Topic이 같은 기사 리비전을 참조할 수 있다.
- `first_discovered_at`은 처음 생성한 분석 입력의 Silver 기준 시각이다. `updated_at`은 현재 대표 리비전으로 갱신한 분석 입력의 기준 시각이다. 같은 대표 입력으로 재실행하면 두 값이 유지된다. 게시 성공 시각은 별도 `published_at`이다.

## Gold와 Serving 게시

Topic Input 경로가 `<workspace>/input`이면 저장 위치는 `<workspace>/revision/v2/<dataset>/<embedding-space-sha256>/`이다. 한 불변 `publications/<publication>.json`에 Catalog, 해당 Catalog의 집계와 정확한 Silver 기사 투영을 함께 보관한다. Gold 집계는 소속 기사 수와 출처를 제공한다. 점수, 시계열, 검색 및 산업 분석은 후속 계약에서 다룬다.

`generation`은 고정 입력·Catalog·Gold·표시 투영을 포함한 payload 해시다. 물리 게시 ID는 `<generation>-<32자리 16진수>`다. 같은 payload가 활성화돼 있으면 같은 물리 게시물을 재사용한다. 단일 작성자 잠금에서 새 게시물을 동기화한 뒤 `current.json`을 원자적으로 교체한다. 기존 v1 Catalog·Candidate·Gold·S01은 각자의 위치와 계약을 유지한다.

새 소스 범위 프로필은 활성 Input과 정확한 Silver 리비전에서 제목·HTTP(S) 원천 링크를 투영한다. 이전 정책 기반 프로필은 현재 `persist_metadata`·`display_evidence`가 허용하는 제목·URL만 저장하며 응답 직전에도 같은 필드를 검사한다. 이전 프로필의 분석 또는 벡터 사용 권리가 철회되면 조회는 준비 실패로 처리한다. 어느 프로필에서든 대표 제목은 대표 기사의 투영된 제목과 같으며, Input 헤드가 달라지면 최신 리비전에서 배치를 다시 실행할 수 있다. [프로필 호환 결정](../../docs/adr/0016-source-scoped-private-analysis.md)

## API와 웹

| 요청 | 공개 응답 |
| --- | --- |
| `GET /api/v2/topics` | 게시 참조와 기준 시각, 안정적인 출처·기사 ID 순 Topic 목록, `total`, 대표 기사 참조·허용 제목·소속 건수·출처 |
| `GET /api/v2/topics/{topic_id}` | 같은 Topic 요약과 정확한 소속 문서 리비전 및 표시가 허용된 제목과 HTTP(S) 원문 링크 |

두 응답은 기존 Topic envelope을 사용한다. Catalog·Gold·Input과 논리·물리 게시물을 각각 식별하며, 비어 있는 `features`는 후속 기능이 평가되지 않았음을 뜻한다. HTTP에 Anchor/Centroid 벡터와 임베딩 키는 포함하지 않는다. 목록의 `limit`은 1~100, 기본 20이며 `offset > 0`에서는 동일한 논리·물리 참조가 필요하다. 유효한 활성 참조와 다르면 `409 topic_snapshot_changed`, 공통 입력·게시물의 준비 실패는 `503 topic_serving_not_ready`다. 준비된 빈 게시물은 200과 `total: 0`을 반환한다. 성공·오류 응답은 `Cache-Control: no-store`다.

`NABI_WEB_TOPIC_CATALOG_VERSION=2`인 일반 Web에서 `/topics`가 v2 목록을, `/topics/revision/:topicId`가 상세를 연다. `/topics/confirmed`는 기존 확정 Topic을 제공한다. 수집 문서 탐색은 R01a의 S01 문서 페이지를 사용한다. 두 화면의 근거는 동일 Input의 `(source, doc_id, revision_id)`로 대조할 수 있다. [합본 OpenAPI](../api/openapi.topic.v1.json) · [운영 확인 절차](../../infra/ops/README.md#r01b-기사-기반-topic-확인)
