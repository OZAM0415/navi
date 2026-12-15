# 공통 뉴스 문서 계약 · DF02

**DF02 Completed · v0.0.4 개발 기준 승인** | 기준 `v0.0.3` | [ADR 0017](../../docs/adr/0017-document-contract.md) · [소스별 확정 정책](../../docs/SOURCE_REGISTRY.md#v004-수집-범위) · [영향과 검증](../../docs/DF02_DOCUMENT_CONTRACT.md)

2026-12-15에 승인한 공통 문서 설계다. Bronze 봉투 재사용, Silver v2와 독립 체크포인트, 소스별 수집 조건과 부제목 결측·결합, URL 기반 GAL 식별과 정규화 버전 관리, 기존 제목 임베딩 유지가 확정됐다. 물리 경로·해시 버전 저장 방식·URL 정규화 세칙·최신 선택 우선순위는 [후속 단계](../../docs/DF02_DOCUMENT_CONTRACT.md#구현-전-검토-체크리스트)에서 확정한다. 현행 [Bronze v1](../../collectors/docs/initial-plan.md#bronze-v1), [Silver v1](bronze_to_silver_v1.md), [임베딩 v1](../ai/embedding_v1.md)은 계속 유효하다. 여기서 v2는 신규 Silver 버전이며 R01b Catalog 버전과 독립적이다.

## Bronze와 Silver의 경계

| 단계 | 저장 단위와 책임 | 오류 시 동작 |
|---|---|---|
| Collector → Bronze | 허용한 수집 실행별 UTF-8 JSONL. 기존 `BronzeRecord` 봉투와 `schema_version=1`, JSON 객체를 직렬화한 문자열 `payload`를 유지한다. 경로는 해당 수집 루트의 `bronze/v1/source=<source>/ingest_date=<UTC 수집일>/<collection_id>.jsonl` | 승인·응답 완전성, 파일 해시, 완료 증거를 검증한다. 영속화 전 제외한 원문은 격리에도 쓰지 않는다 |
| Spark → Silver | 봉투·경로·타입·소스·필드 검증 후 문서 리비전은 `documents`, 모든 유효 관측은 `lineage`, 오류 참조는 `quarantine`, 신규 리비전은 `embedding_pending`에 기록한다. Parquet 네 표·지표·증거를 한 배치로 게시한다 | 실패 행에는 안전한 사유와 계보만 둔다. 파일·바인딩·증거 손상 시 배치 채택을 중단한다 |
| 후속 분석 | 최신 리비전과 처리 허용 범위를 확정한 뒤 정확한 벡터와 조인한다. 집계와 화면은 선택한 세대의 적격 필드만 읽는다 | 완료 벡터가 없거나 범위 밖이면 과거 리비전으로 대체하지 않는다 |

**봉투**에서 필수 값은 정수 `schema_version`, 문자열 `source`, `record_type`, `source_record_id`, `collection_id`, offset 있는 `collected_at`, 문자열 `payload`다. `SourceRecord`에서 선택인 원천 ID도 이번 두 뉴스 소스에서는 필수다. `target_region`, `language`, `event_region`, `event_time`, `published_at`은 근거가 없으면 null이다. 수집 ID는 기존 식별자 형식을 지키고 재시도에도 유지한다. 외부 JSON과 내부 payload에서 중복 키·비정상 숫자·잘못된 타입을 거부한다.

- **정책뉴스(P)**는 기존 `NewsItemId, Title, OriginalUrl, ApproveDate, MinisterCode, KoglType, provider`와 DF03에서 추가한 `SubTitle1~3`을 사용한다. [원천 변경 정보](../../docs/SOURCE_REGISTRY.md#policy-news)는 공식 의미와 저장 허용 범위가 모두 확인될 때까지 기존처럼 제외한다. 과거 payload는 수정하지 않는다. 기존 제목의 해시 정제는 그대로 둔다.
- **GAL(G)**은 별도 수집 루트에서 입구 필터를 통과한 `title, desc, url, lang`과 가능한 `domain, outletName, date`만 취한다. UTC 파일명 시각과 URL 규칙 버전은 수집 메타데이터로 payload에 함께 넣는다. Collector와 Silver가 같은 버전으로 원천 ID와 적격성을 대조한다. 혼합 언어 원본을 Bronze로 쓰지 않는다.
- 두 소스의 기사 본문, `DataContents`, 이미지 및 링크 대상 페이지는 계약에서 제외한다. 추가 본문 열은 없다.

## 필드 사전

표는 **Silver 논리 뷰** 기준이다. `필수`는 값의 필요 조건, `NULL`은 값이 없을 때 허용 여부다. 선택 필드는 물리 중복 저장 없이 계산할 수 있다. 새 필드를 읽을 때 과거 배치를 새 스키마로 오인하지 않는다. `B`는 Collector가 근거를 제공하고 `S`는 Spark가 확정한다. `D`는 문서 키, `C`는 기존 내용 해시, `X`는 확장 내용 해시, `R`은 리비전 키의 직접 입력이다. X에는 C의 12개 필드도 같은 이름과 순서로 들어간다. ‘제외’는 어느 해시에도 직접 넣지 않는다는 뜻이다.

| 필드 | 타입 | 필수 | NULL | 의미 · 원천 | 정제·검증 | 해시 | 소유 | Silver v1 호환 |
|---|---|---|---|---|---|---|---|---|
| `schema_version` | int | 예 | 불가 | 해당 계층의 스키마 | Bronze 1, Silver 2. 미지원 버전 거부 | 제외 | B/S | Silver 1 유지, `bronze_schema_version` 별도 |
| `processing_version` | string | 예 | 불가 | 변환 규칙 세트 | 정제·해시·URL 규칙과 스트림 바인딩 대조 | 제외 | S | `bronze-to-silver-v1` 보존 |
| `source` | string | 예 | 불가 | 수집기 등록명 | `policy-news` 또는 `gdelt-gal`, 경로·dataset 일치 | D | B→S | P 그대로, G 신규 |
| `source_record_id` | string | 예 | 불가 | P `NewsItemId`, G URL 파생 키 | P trim, 선행 0 보존, G 재계산 | D | B→S | P 기존 값 |
| `record_type` | string | 예 | 불가 | 두 소스 모두 `news` | 다른 종류는 해당 어댑터에서 거부 | C | B→S | 기존 열 |
| `doc_id` | string | 예 | 불가 | 소스 내부 문서의 전역 키 | 아래 D 계산, 소문자 64자리 hex | R | S | P 기존 식 |
| `revision_id` | string | 예 | 불가 | 문서 내 특정 내용 버전 | 아래 R 계산, 소문자 64자리 hex | R 결과 | S | 과거 값 동등성 검사 |
| `content_hash` | string | 예 | 불가 | 정제된 내용의 지문 | C 또는 X, 소문자 64자리 hex | R | S | P 무부제는 C |
| `title` | string | 예 | 불가 | P `Title`, G `title` | P 기존 trim, G 텍스트 정제, 공백 거부 | C | B→S | 기존 열 |
| `subtitle` | string | 선택 | 가능 | P `SubTitle1~3` | 순서 유지, 빈 슬롯 제외, 전부 없거나 G면 null | X | S | 과거 null |
| `description` | string | G | P만 | G `desc` | 정제 후 빈 값 거부, 길이 하한 없음 | X | B→S | P null |
| `canonical_url` | string | 예 | 불가 | P `OriginalUrl`, G `url` | 소스별 URL 규칙 검증 | C, G는 D에도 간접 반영 | B→S | P 기존 규칙 |
| `provider` | string | 예 | 불가 | 피드 제공자 | 등록표로 P 대한민국 정책브리핑, G GDELT 도출 | 제외 | B→S | P payload 재사용 |
| `publisher` | string | P | G 가능 | P 기존 제공처, G `outletName` | P 고정값 검증, G trim, 도메인 반복은 독립 기관 근거로 쓰지 않음 | C | S | P 같은 값 |
| `publisher_domain` | string | 예 | 불가 | 검증한 URL 호스트 | 소문자 호스트 도출, G `domain`과 대조 | 제외 | S | URL에서 계산 |
| `language` | string | G | P 가능 | 봉투, G `lang` | G 원천 문자열 정확히 `ko`, 봉투와 일치. P 미상 유지 | C | B→S | P에 ko 소급 금지 |
| `target_region` | string | 선택 | 가능 | 수집 대상 지역 | P `KR`, G 명시 근거 없으면 null | C | B→S | 기존 열 |
| `event_region` | string | 선택 | 가능 | 명시된 사건 지역 | 비어 있으면 null, 언어나 매체에서 유추 금지 | C | B→S | 기존 열 |
| `published_at` | timestamp UTC | 선택 | 가능 | 확정된 게시 시각 | 시간대와 의미 모두 확인 | C | B→S | 과거 null 보존 |
| `source_time_raw` | string | 선택 | 가능 | P `ApproveDate`, G `date` | 원천 문자열 보존, 빈 값 null | P는 기존 C의 별칭, G 제외 | B→S | P `approve_date_raw` 투영 |
| `source_observed_at` | timestamp UTC | 선택 | 가능 | 원천이 명시한 관측 시각 | 관측 의미·offset 확정 때만 변환 | 제외 | S | 과거 null |
| `source_file_time` | timestamp UTC | G | P만 | GAL 파일명 | UTC 달력·분 경계와 수집 슬롯 대조 | 제외 | B→S | P null |
| `collected_at` | timestamp UTC | 예 | 불가 | NABI 수집 시각 | offset 필수, UTC 날짜 파티션 대조 | 제외 | B→S | 기존 열 |
| `processed_at` | timestamp UTC | 예 | 불가 | Spark 처리 시각 | 배치 기준 UTC, 재게시로 변경 금지 | 제외 | S | 기존 열 |
| `license_code` | string | P | G 가능 | P `KoglType`, G 확인된 조건 | P `1`만 `KOGL-1`, G 미확인 코드 추정 금지 | C | B→S | P 같은 값 |
| `quality_flags` | `array<string>` | 예 | 불가 | 품질 판정 코드 | 버전별 알려진 코드만, 정렬·중복 제거, 검사 후 해당 없음은 `[]` | 제외 | S | 과거 미평가와 빈 배열 구분 |

기존 `approve_date_raw`, `ministry_code`(`MinisterCode`), `event_time` 및 `event_time_basis`를 보존한다. `collection_id`, `is_mock`, `batch_id`, `bronze_file`, `bronze_sha256`, `is_duplicate` 등은 기존 계보·배치에 맞게 유지한다. `source_file_time`, 관측 시각, G 원천 시각과 관측별 표식은 `lineage`에서 선택한 행에 연결해야 재수집으로 문서가 늘거나 기존 관측이 소실되지 않는다. 과거 표식 미평가는 v1 읽기에서 구분하고 v2 재생 시 규칙을 적용한다.

## 정제와 품질

- P 부제목은 DF03에서 세 키를 모두 기록한다. DF05는 슬롯 번호(1→2→3) 순으로 비지 않은 평문을 LF 하나로 연결한다. XML 해제 후 `["<b>가</b>", null, "나 &amp; 다"]`는 Bronze에서 `["가", null, "나 & 다"]`에 해당하고 Silver v2 기대값은 `"가\n나 & 다"`다.
- **정제 책임** — DF03 Collector가 XML 구조를 먼저 해석하고 각 부제목의 HTML 태그·비표시 내용을 제거한다. 엔티티는 HTML 단계에서 한 번만 해석하고 블록 경계·연속 공백을 한 칸으로 정리해 trim한다. 허용된 평문을 슬롯별로 Bronze에 담는다. DF05 Silver는 슬롯 타입을 확인하고 LF 결합과 NULL 투영만 담당한다. 평문에 HTML 해석을 반복하지 않는다. 재생 시 원래 정제 규칙을 수집 증거로 구분한다. 기존 제목에는 새 부제목 규칙을 적용하지 않는다.

**DF05 인계 규칙** — `policy-news`의 내부 JSON 객체에서 키 존재 여부를 먼저 검사한다. `get()`의 반환값만 보면 아래 첫 두 경우가 합쳐진다.

| 슬롯 키와 값 | 관측 의미 | DF05 처리 기준 |
|---|---|---|
| 세 키 모두 없음 | 구 수집기 미수집 | 예전 C 재현 가능. 알려진 부제목의 제거 증거로 쓰지 않는다 |
| 세 키 모두 있고 전부 null | 신규 관측에서 부제목 없음 | C 사용. 더 최신인 완전한 관측으로 판별될 때만 제거 후보 |
| 세 키 모두 있고 하나 이상 유효한 평문, 나머지는 null | 부제목 관측 | 슬롯 순서를 지켜 LF로 결합하고 X 사용 |
| 키가 1~2개뿐이거나 값의 타입·정제 상태·수집 근거 불명 | 불완전 | 제거 또는 새 최신 리비전으로 확정하지 않는다 |

JSON 키 순서나 다른 필드의 변경은 이 판별에 쓰지 않는다. 수집 실패 시에는 해당 응답을 게시하지 않는다. 관측 선후와 Backfill의 최종 판정은 DF05에서 다룬다.
- Collector의 G 필터와 Silver 재검증에는 동일한 버전의 HTML·공백 정제 규칙을 사용한다. 허용된 입력 문자열에서 각각 정제해 이중 디코딩을 피한다. 누락·공백·정제 후 빈 설명, 비한국어, 제목 결함, URL 결함은 Collector에서 제외한다. 이후 손상된 Bronze에서 발견된 위반은 이유 코드로 격리한다.
- 제안 코드는 `short_description`, `title_equals_description`, `non_article_candidate`, `language_mismatch_suspected`, `similar_document_suspected`다. 앞의 네 가지는 정제 문구·URL 등 관측에서, 유사 문서 의심은 비교 근거가 생길 때만 별도 파생 결과로 붙인다. 이들 표식만으로 기사 탈락·문서 병합·기존 리비전 재작성은 하지 않는다. 판정 규칙과 표본 검증은 별도 관리한다.

## URL과 문서 식별

**현행** [디코더](../../jobs/streaming/bronze_decode.py)의 `policy_news_metadata`는 `http` 또는 `https`, `www.korea.kr` 또는 `korea.kr`, 금지 인증 쿼리 부재를 검사한다. fragment만 제거한 `geturl()`을 사용한다. P의 키는 URL과 무관하게 원천 ID로 만든다.

**제안** G는 원천 기사 ID가 없으므로 `gal-url-v1`과 정규 URL을 묶는다. 절대 HTTP(S)·파싱 가능한 host/port를 요구하고 사용자 정보, 인증 쿼리, 제어문자, 손상된 escape를 거부한다. scheme과 host를 소문자로, 기본 포트와 fragment를 제거한다. 경로 대소문자·끝 슬래시·쿼리 순서·반복 키·인코딩을 보존한다. 리디렉션 확인이나 추적 파라미터 일괄 삭제는 하지 않는다.

- `source_record_id = "gal-url-v1-" + SHA256(UTF8(canonical_url))`을 제안한다. 규칙 버전과 허용된 원래 URL의 지문을 관측에 보존한다. 정규 URL이 서로 다른데 동일 키가 나오면 격리한다. 여러 원래 URL이 같은 정규 URL로 모이면 변환 근거를 대조하고 fragment 라우팅 등 의미 충돌 의심 시 자동 합치지 않고 보류한다.
- 같은 URL의 재등장은 같은 문서의 관측이다. 다른 정규 URL 또는 다른 소스의 유사 기사는 독립 ID를 유지한다. 규칙을 바꿀 때는 별도 버전으로 양쪽 키와 다대일·일대다 충돌을 비교한 뒤 전환을 결정한다. v1 키를 덮어쓰지 않는다.

## 해시와 개정

[`hash_struct`와 `identify_documents`](../../jobs/streaming/bronze_to_silver.py#L25-L65)의 `H(a,b,…)`는 **이름과 순서가 있는** Spark `struct`를 `to_json`으로 직렬화한 UTF-8 바이트의 SHA-256 소문자 hex다. `ignoreNullFields=false`, `timeZone=UTC`, `timestampFormat=yyyy-MM-dd'T'HH:mm:ss.SSSSSSXXX`다. 공백을 넣거나 키를 정렬하거나 값 배열로 바꾸지 않는다. `bronze_sha256`은 별도로 Spark가 읽은 한 줄의 해시다.

```text
D = H(source, source_record_id)
CONTENT_FIELDS = (record_type, title, canonical_url, publisher, license_code,
                  approve_date_raw, ministry_code, language, target_region,
                  event_region, event_time, published_at)
C = H(*CONTENT_FIELDS)
R = H(doc_id, content_hash)
```

1. 현행과 동일하게 `doc_id=D`다. 기존 12개 필드 안의 null은 반드시 직렬화한다.
2. **기존 해시 유지** — P에서 부제목이 없을 때 `content_hash=C`로 기존 투영을 그대로 호출한다. 새 null 열을 끝에 붙이는 것만으로도 JSON 바이트가 달라진다. 기존 `approve_date_raw`를 `source_time_raw`라는 새 이름으로 해시하지 않는다.
3. P에 부제목이 있거나 G인 경우에만 `content_hash=X=H(*CONTENT_FIELDS, subtitle, description)`을 사용한다. 이 분기에서는 상대 소스의 미사용 열도 null로 포함한다. G의 P 전용 필드는 null이다. 규칙과 분기 조건은 `processing_version`에 고정한다.
4. 두 경우 모두 `revision_id=R`이다. 부제목 또는 설명문만 바뀌어도 리비전이 달라진다. 부제목이 다시 없어져 과거 내용과 같아지면 과거 R을 재사용하고 새 관측을 남긴다. 파일명·수집/처리 시각·품질 재판정만으로 새 리비전을 만들지 않는다.

**해시 계약 버전** — `schema_version`은 저장 형식, `processing_version`은 변환 규칙 묶음이다. v2 배치 증거에 해시 계약과 분기 규칙을 고정하고 각 리비전에서 적용한 `content_hash_version`을 재현할 수 있게 한다. 예를 들어 C는 `content-v1`, X는 `content-v2`다. P의 부제목 유무에 따라 한 배치에서도 두 버전이 나올 수 있다. 기존 v1은 C로 해석한다. 버전 표식 자체는 D·C·X·R의 입력에 추가하지 않는다. 알려지지 않은 규칙이나 재계산 불일치는 채택하지 않는다. 물리 열로 둘지 고정 규칙에서 도출할지는 DF05에서 확정한다.

완전한 신규 관측에서 부제목이 사라지면 다시 C를 쓴다. 기존 C가 있으면 계보만 추가하고 없으면 새 리비전이다. 과거 수집기가 슬롯을 수집하지 않은 관측은 부제목의 삭제 증거가 아니다. [DF03의 슬롯 규칙](../../docs/NABI_0.0.4_PLAN.md#변경-순서와-책임)으로 완전성을 판별할 수 없다면 제거로 처리하지 않는다. `ModifyId`·`ModifyDate`·`ContentsStatus`, 수집 진단, 품질 표식만 달라지면 기존 R을 유지한다. 변경 및 표시 제한 근거는 개정과 별도로 평가한다.

### 합성 호환 예시

아래는 정책뉴스의 합성 Bronze 한 행을 펼친 JSON과 예상 Silver **필드 일부**다. 주소는 형식 검사용 가상 경로다. `payload`의 문자열 타입과 새 열이 없는 입력에 주목한다.

```json
{
  "source": "policy-news", "record_type": "news", "source_record_id": "demo-01",
  "collection_id": "demo-20261214", "target_region": "KR", "language": null,
  "event_region": null, "event_time": null, "published_at": null,
  "collected_at": "2026-12-14T01:00:00Z",
  "payload": "{\"NewsItemId\":\"demo-01\",\"Title\":\"가상 소식\",\"OriginalUrl\":\"https://www.korea.kr/example/demo-01\",\"ApproveDate\":null,\"MinisterCode\":null,\"KoglType\":\"1\",\"provider\":\"대한민국 정책브리핑\"}",
  "schema_version": 1
}
```

```json
{
  "doc_id": "06a9a5ed34dc964e3d420d8547b4e34591c4b3530c8a08f94d7a55f0e3fca3d3",
  "content_hash": "547ef38bde20afcdc6ec8bdb41a0df1896dbc4f995596dcdb5fa2fba281e4ccb",
  "revision_id": "fd0e8d8e05068436ce10972f488462de1541316ead44fd912f44241a4509c261",
  "title": "가상 소식", "subtitle": null, "description": null,
  "canonical_url": "https://www.korea.kr/example/demo-01",
  "publisher": "대한민국 정책브리핑", "license_code": "KOGL-1"
}
```

같은 예시에서 기존 12개 값은 고정하고 부제목만 바꾼 **해시 검산값**이다. `\n`은 LF 한 문자다. 모두 같은 D를 사용한다.

| 관측 | Silver 부제목 | 분기 | 예상 revision_id |
|---|---|---|---|
| 최초 | null | C | `fd0e8d8e05068436ce10972f488462de1541316ead44fd912f44241a4509c261` |
| 추가 | `가\n나 & 다` | X | `799ff6c85645fef546086f0a7b2c8312cb11db06176ef848fe62ed1e98fdcad5` |
| 변경 | `가\n나 & 라` | X | `537b4fed98e4bc005606d448e933593a27edae94751569fe53bbc359ddfe1549` |
| 제거 | null | C | `fd0e8d8e05068436ce10972f488462de1541316ead44fd912f44241a4509c261` |

[DF05 합성 입력과 기대값](../../tests/fixtures/policy_news_subtitles.json)은 위 예시의 고정 필드에 `slots`를 덧붙인다. `projection`은 그 행의 해시 검산 분기, `current`는 나열된 관측 순서에서 기대하는 최신 분기다. C에서 X1을 추가하고 X2로 변경한 뒤 제거하면 C, 기존 부제목을 복원하면 X1을 재사용한다. 과거 미수집을 재생하거나 부분 키가 도착해도 X1을 지킨다. [회귀 시험](../../tests/test_policy_news_silver.py)은 예시 계산과 실제 v1 처리를 검증한다. v2 최신 선택은 미구현이다.

다음은 합성 GAL 입력 객체다. 입구 조건을 통과하고 짧은 설명문 표식 후보가 된다. UTC 파일명 `20261214010100.gal.json.gz`에서 `source_file_time`을 얻는다. 이 예시의 `date`가 정확히 무엇을 뜻하는지는 미확인이다.

```json
{"lang":"ko","title":"가상 지역 소식","desc":"가상 일정이 바뀌었습니다.","url":"https://NEWS.example:443/item/7#top","domain":"news.example","outletName":"가상 매체","date":"2026-12-14T00:58:00Z"}
```

정규 URL 후보는 `https://news.example/item/7`이다. 실제 실행 결과는 DF03~DF07에서 대조한다.

## 관측 순서와 시각

[`classify_revisions`와 `read_current_documents`](../../jobs/streaming/bronze_to_silver.py#L68-L99)는 같은 리비전의 배치 안 최초 관측을 `collected_at, bronze_file, bronze_sha256` 오름차순으로 고르고 과거 배치에 있으면 중복으로 기록한다. 현재 문서는 계보를 기준으로 `doc_id`별 `collected_at, batch_id, bronze_file, bronze_sha256` 내림차순 첫 리비전과 결합한다. `documents.collected_at`은 그 리비전의 저장 행에 속하며 `last_observed_at`과 다를 수 있다.

v2에서는 동일 리비전의 재관측은 계보에 추가한다. 늦게 도착한 과거 입력으로 현재 리비전을 덮어쓰지 않는다. 세부 우선순위와 충돌 처리는 DF05에서 검증한다.

| 상황 | 적용 기준과 검토안 |
|---|---|
| A → B → A | 문서 1개, 고유 리비전 2개, 관측 3개. 최신이 A이면 A의 정확한 벡터를 선택 |
| 보존 Bronze 재생 | 원래 수집 시각·슬롯·행 참조를 유지한다. `processed_at` 기준 확정 배치와 `collected_at` 기준 관측 상한을 적용한다. 재생 실행 시각과 새 batch 번호로 원천 변경을 추정하지 않는다 |
| P 정방향 관측과 과거 재수집 | 원장·수집 ID·요청 구간으로 정방향과 backfill을 구분한다. 정방향끼리는 수집 순서를 유지한다. 과거 구간을 나중에 재요청해도 그 시각만으로 현재 리비전을 교체하지 않는다 |
| G 늦은 파일 | 현재 내용 후보는 UTC `source_file_time` 순으로 선택하는 안이다. 과거 슬롯은 계보에만 추가한다. 같은 슬롯의 상충 내용은 파일 충돌 검토 전 보류한다. `date`나 다운로드 시각으로 순서를 뒤집지 않는다 |
| 시간축 | `ApproveDate`와 GAL `date`의 의미가 불분명하면 `published_at`, `source_observed_at`, `event_time`을 추정하지 않는다. 파일·수집·처리·분석 기준·게시 시각은 각각 기록한다. 현행 real Gold의 `collected_at` 관측 집계를 소급 발행량으로 표현하지 않는다 |

**과거 재수집 보완안** — 신규 관측에는 수집 실행과 연결된 처리 종류(정방향·원본 재생·과거 재수집) 및 대상 구간을 남긴다. 실제 재수집 시각은 사실대로 기록한다. 기존 v1을 이행할 때는 고정한 원래 계보와 당시 최신 리비전을 기준선으로 비교한다. 기존 이력만 있는 문서도 근거 없이 제외하지 않는다.

- 실제 backfill은 별도 입력 루트에서 검증한다. v1 재귀 스캔에 넣으면 v1이 늦은 수집 시각을 최신으로 선택할 수 있다. 과거 재수집에서 동일 R의 재관측은 계보에만 반영하며 현재 관측 시각·최근성도 인위적으로 갱신하지 않는다.
- 기존 최신값과 다른 과거 내용은 이력에 보존하고 신뢰할 만한 선후 근거 없이 현재 선택으로 승격하지 않는다. 최초로 발견된 과거 문서는 과거 관측으로 구분하며 현재 분석 포함 여부는 별도 검토한다. 현재 후보가 된 경우에만 Pending 소비와 후속 분석에 반영한다.
- 수집 종류가 불명확하거나 동일 시각에 상충하는 개정이 있으면 기존 선택을 보존하고 차이를 보고한다. 재생 시 달라질 수 있는 batch 번호로 v2의 우선순위를 정하지 않는다. DF07에서 현재 선택·시점별 조회를 대조하고 설명할 수 없는 차이가 있으면 전환을 보류한다.
- [정책뉴스 변경 정보](../../docs/SOURCE_REGISTRY.md#policy-news)는 공식 의미를 확인하기 전까지 순서, 삭제, 게시 또는 관측 시각의 근거로 사용하지 않는다. 부제목 제거는 완전한 정방향 관측에서 판단한다.

## 벡터 재사용과 버전

[`embedding_key`](../../ai/contract.py#L67-L69)는 `[dataset,doc_id,revision_id,model_id,model_revision,PREPROCESSING]`을 Python `json.dumps`의 `separators=(",",":")`로 직렬화한 SHA-256이다. Spark 문서 해시와 직렬화가 다르다. 키와 별개로 출처·실행 모드·차원·상태·유한값·L2 정규화를 검사한다. 현재 실공간은 `BAAI/bge-m3`, `5617a9f61b028005a4858fdac845db406aefb181`, `title-v1`, CUDA, 1,024차원이다.

- 같은 문서·리비전·모델 공간·입력, 유효한 완료 파일이면 재사용한다. 관측 추가와 품질 표식만으로 재추론하지 않는다. 다른 문서에 같은 제목이 있어도 키를 복사하지 않는다.
- **v0.0.4는 캐시 키와 저장 형식을 유지한다.** 부제목·설명문만 달라지면 R과 키는 바뀌지만 `title-v1`의 실제 제목 입력은 같을 수 있다. 새 키의 유효한 완료 파일이 없으면 해당 리비전만 정상 처리한다. 다른 R의 파일을 새 키에 복사하거나 바꿔 연결하지 않는다. 과거 R로 돌아오면 그 R의 정확한 완료 결과를 재검증한다.
- **후속 계산 재사용 검토** — `embedding_input_hash`는 실제 모델에 전달한 정제·결합 후 입력 바이트의 지문, `embedding_profile_id`는 모델과 리비전·전처리·토큰화와 길이 처리·실행 모드·차원·정규화 규칙의 식별자 후보다. 양쪽이 모두 일치하더라도 dataset·출처 범위, 문서 계보와 벡터 무결성을 검증하고 새 리비전의 독립적인 완료 근거가 필요하다. 기존 상태에 이 증거가 없으면 재사용을 추정하지 않는다. 중복 계산 절감량을 측정한 뒤 도입을 판단한다.
- **v0.0.5 실험** — 제목 단독을 기준으로 P의 제목+부제목과 G의 제목+설명문을 별도 입력 프로필·파생 세대로 비교한다. 다른 전처리의 벡터를 한 Catalog·FAISS에 섞지 않는다. G의 `title-v1` 처리도 별도 소스 지원과 이용 조건 확인 전에는 실행하지 않는다.
