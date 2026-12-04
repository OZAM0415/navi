# 데이터 수집 및 모델

## 수집 계획 (실제 접근 조건 확인 필요)
| 출처 | 대상 | 초기 주기 | 방식 |
|---|---|---|---|
| GDELT GKG / Events | 글로벌 뉴스 메타데이터, 주제, URL | 15분 | 공개 파일 및 아카이브 |
| YouTube Data API v3 | 영상 메타데이터, 조회수 스냅샷, 댓글 | 1시간 | 공식 API, 발견된 주제 중심 |
| Reddit 또는 허용된 웹 커뮤니티 | 게시글 및 댓글 | 1시간 | 공식 API/RSS 우선 |
| 한국은행 ECOS / OECD 산업연관표 | 산업 간 거래 관계 | 공표 시 | 파일/API |
| 공식 환경·산업 통계 | 영향 검증 근거 | 공표 시 | 파일/API |

GDELT는 기사 전체 본문 제공을 전제로 하지 않는다. YouTube 검색은 쿼터를 고려하고 댓글은 대표 표본이 아님을 표시한다. 웹 크롤링은 약관·robots.txt·권한을 확인하고 우회하지 않는다. 원문 저장 범위와 보존 기간은 출처별 정책에 맞춘다.

## 공통 문서 스키마
| 필드 | 타입 | 설명 |
|---|---|---|
| document_id | string | source + source_id의 안정적 식별자 |
| source / source_id | string | 플랫폼 및 원천 ID |
| kind | enum | news, video, post, comment |
| parent_id | nullable string | 댓글의 상위 문서 |
| title / text | nullable string | 허용된 텍스트 |
| url | nullable string | 근거 링크 |
| published_at / collected_at | timestamp UTC | 발생 및 수집 시각 |
| language | string | 언어 코드 또는 und |
| country | nullable string | 근거가 있는 지역만 기록 |
| country_basis | nullable string | 사건 위치/출처 위치 등 구분 |
| content_hash | string | 정규화된 내용 해시 |
| schema_version | integer | 스키마 버전 |

engagement_snapshot: document_id, observed_at, views, likes, comment_count. 조회수 누적값을 반복 합산하지 않고 스냅샷 차이를 계산한다. 개인정보 식별자는 필요하지 않으면 저장하지 않는다.

## Kafka topics
raw.news.v1, raw.youtube.v1, raw.community.v1, trend.detected.v1, analysis.requested.v1, ingest.dlq.v1. 메시지 키는 document_id 또는 trend_id. payload 스키마와 호환성 테스트를 저장소에 포함한다.

## Lake 모델
- Bronze: source, ingest_date 기준 파티션, 원천 payload와 수집 메타데이터.
- Silver: documents, engagement_snapshots, document_topics, sentiment_results. 날짜 기준 파티션, 작은 파일은 배치 압축.
- Gold: topic_window_metrics, topic_baselines, trend_events, analysis_runs.

## 그래프 모델
노드: Trend, Phenomenon, Industry, Product, Evidence. 산업 ID는 분류 체계 및 버전과 연결한다.
관계: CAUSES, INCREASES_DEMAND, DECREASES_DEMAND, SUPPLIES, EXPOSED_TO, SUPPORTED_BY.
각 영향 관계는 relation_id, source_id, target_id, direction, mechanism, status(observed/hypothesis/rejected), evidence_ids, created_at, model_version을 가진다. 산업연관표의 거래 관계를 인과관계로 자동 변환하지 않는다. 근거가 없으면 hypothesis 상태로 표시한다.

## 품질 규칙
필수 ID·시간 검증, 원천별 중복 제거, 재전송 및 유사 기사 군집화, 결측값과 0 구분, 언어 미확인 처리, 지연 데이터 측정. 오류 레코드는 원인 코드와 함께 격리한다.
