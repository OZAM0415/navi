# Collector MVP 설계

대한민국 뉴스와 영상의 수집 경로를 합성 데이터로 먼저 검증한다. Collector는 최소 입력 검증, 수집 메타데이터 생성, 로컬 Bronze 게시, 수집 완료 기록을 담당한다. 같은 호스트에서 Spark Batch와 Structured Streaming이 Bronze를 읽고 이후 정제·분석을 수행한다. 이 문서는 [기존 팀 데이터 명세](../../docs/03_DATA_SPEC.md)와 별도로 Collector의 승인된 로컬 MVP 인터페이스를 기록한다.

## Bronze v1

Spark 입력 루트는 `<data-dir>/bronze/v1/`이다. 파일은 `source=<source>/ingest_date=<YYYY-MM-DD>/<collection_id>.jsonl`로 게시한다. `ingest_date`는 수집 시각의 UTC 날짜다. 파일은 UTF-8이며 줄마다 JSON 객체 하나를 포함한다.

| 필드 | 형식과 의미 |
|---|---|
| `schema_version`, `source`, `record_type` | 정수 `1`, 출처 식별자, 레코드 종류 |
| `source_record_id`, `collection_id` | 원천 ID 또는 `null`, 같은 논리 수집을 재실행할 때 사용하는 ID |
| `target_region`, `language`, `event_region` | 각각 수집 대상 지역, 콘텐츠 언어, 근거가 있는 실제 사건 지역. 알 수 없는 값은 `null` |
| `event_time`, `published_at`, `collected_at` | ISO 8601 UTC 시각. 사건 발생과 콘텐츠 게시 시각은 미확인일 때 `null` |
| `payload` | JSON 객체를 직렬화한 문자열. Spark는 봉투를 읽은 뒤 필요한 출처의 payload를 파싱 |

Bronze의 파일 중복 기준은 출처와 `collection_id`다. 문서·스냅샷의 분석 목적 중복 제거는 후속 처리에서 한다. Spark는 [통합 테스트의 봉투 스키마](../tests/test_spark_bronze.py)를 사용하며, Batch와 Streaming은 별도 결과 경로를 사용한다. 스트리밍 체크포인트는 Bronze 밖에 둔다.

[인계 통합 ADR](../../docs/adr/0002-handoff-integration.md)은 이 경로와 v1 봉투를 유지한다. Spark가 명시적 스키마로 기존 데이터를 읽고 [내부 모델](../../docs/03_DATA_SPEC.md)로 매핑한다. 신규 내부 필드의 세부 계약은 별도로 검토한다.

## 게시와 재실행

출처별 단일 실행이 `<data-dir>/staging/`에 파일을 쓰고, 같은 파일시스템에서 검증된 완성 파일을 rename으로 게시한다. 완료 기록은 게시가 성공한 뒤 `<data-dir>/state/v1/`에 남긴다. 파일 게시 직후에 중단된 경우 재실행이 기존 파일을 찾아 완료 기록을 복구한다. 완료 ID를 다시 실행하면 기존 파일을 사용한다. 새로운 논리 수집에는 새 ID를 지정한다.

## 구현 순서

설정, 로컬 게시, Mock 수동 수집을 기반으로 [정책브리핑 정책뉴스 어댑터](../README.md#정책브리핑-정책뉴스-수집)를 추가했다. 첫 실연동은 하루치 정책뉴스의 공공누리 제1유형 메타데이터로 한정한다. 추가 출처는 이용 범위 확인과 별도 승인 이후에 연동한다. Spark 읽기 검증은 기존 Spark·Java 환경에서 진행한다.
