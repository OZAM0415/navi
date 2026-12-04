# 시스템 아키텍처

## 기술 선택 (초안)
Python, Kafka, Spark Structured Streaming, Spark Batch, HDFS (Hadoop Distributed File System), Parquet, YARN (Yet Another Resource Negotiator), Airflow, Neo4j, PostgreSQL, FastAPI, Vue 3, Vue Flow, Prometheus/Grafana. 로컬 개발은 Spark local 및 단일 Kafka로 시작하고 분산 환경으로 확장한다. LLM (Large Language Model) 공급자는 미정이다.

```mermaid
flowchart TD
 A[뉴스 / 유튜브 / 커뮤니티] --> B[Python Collectors]
 B --> C[Kafka raw topics]
 C --> D[Spark Structured Streaming]
 D --> E[HDFS Bronze]
 D --> F[HDFS Silver]
 F --> G[Window aggregation]
 H[Airflow historical ingestion] --> E
 E --> I[Spark Batch]
 I --> F
 I --> J[Historical baselines]
 J --> G
 G --> K[Trend events / Gold]
 K --> L[Async analysis worker]
 M[Industry reference data] --> N[Neo4j]
 N --> L
 L --> N
 L --> O[PostgreSQL serving tables]
 K --> O
 N --> P[FastAPI]
 O --> P
 P --> Q[Vue 3 / Vue Flow]
```

## 처리 원칙
- Bronze 저장과 Silver 정제는 독립 스트리밍 쿼리로 구성 가능하며 각 쿼리에 별도 checkpoint를 둔다. Bronze는 재처리의 기준이다.
- 배치와 스트리밍은 동일한 정제 함수와 스키마를 공유한다. 과거 재처리와 신규 적재의 경합은 날짜 범위 및 단일 작성자 정책으로 제어한다.
- 외부 LLM 호출은 Spark UDF (User Defined Function) 안에서 수행하지 않는다. 트렌드 후보만 비동기 작업 큐로 전달한다.
- Kafka 전달은 중복 가능성을 전제로 하고 저장소별 고유 키 및 upsert로 멱등성을 확보한다. 전체 시스템 exactly-once를 보장한다고 주장하지 않는다.
- 스트리밍 기준선은 배치 산출물 버전을 고정하고 주기적으로 갱신한다. 늦게 도착한 데이터는 배치로 보정한다.

## 저장소 역할
HDFS: 원천·정제·집계 이력. PostgreSQL: 트렌드 및 API 조회용 데이터. Neo4j: 산업 관계 및 근거. Kafka: 전달 및 제한 기간 재생. Airflow: 배치 스케줄 및 의존성.

## 운영
수집 실패 재시도(지수 백오프), 호출 제한 준수, DLQ (Dead Letter Queue), checkpoint 복구, 데이터 지연·실패율 알림. 로컬과 클러스터 설정 분리. Spark UI로 stage/task/shuffle 및 처리량 비교.
