# ADR 0005 — Topic Gold v1

- 상태 — 개발자 승인, G01-D01~D06
- 날짜 — 2026-12-07 KST
- 기준 — `2901b86`, [ADR 0004](0004-topic-centered-analysis.md)

기존 Event Gold는 Event 단일 소속과 합성 Coverage 입력을 사용한다. Topic 집계는 동일 문서의 다대다 소속을 지원하고 발행 기관과 수집 출처를 구분해야 한다.

1. 독립 Gold 계약의 일곱 테이블에 Topic 사실, 전체 집합, 출처 및 발행 기관 분모를 게시한다.
2. Topic Input v1을 유지하고 고정 Silver의 정확한 리비전에서 시각과 기관 메타데이터를 가져온다.
3. 실제 가용성을 캡처한 PIT와 이후 자료의 Backfill을 구분한다. 수집과 분석 완전성을 각각 판단한다.
4. `trend-v1`의 파티션 키만 공통화한다. 발행 기관 지표는 별도다.
5. 기존 로컬 Rights v1로 현재 이용 적격성을 검증한다. 과거 분석 근거와 현재 이용 권리를 별도로 확인한다.
6. Topic 전용 불변 Parquet 세대와 체크섬, 원자적 포인터, 단일 작성자 잠금을 사용한다. 합성 수용은 순차 게시 경로를 검증한다.

[Topic Gold 계약](../../contracts/gold/topic_trends_v1.md)에서 필드·상태·복구 경계를 정의한다. 기존 Event 계약, ID와 P0를 유지한다.
