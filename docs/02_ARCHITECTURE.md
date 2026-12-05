# 시스템 아키텍처와 운영 환경

```mermaid
flowchart TD
  Source[승인된 원천] --> Collector[기존 Collector]
  Collector --> Bronze[Bronze v1 JSONL]
  Bronze --> Stream[Spark Structured Streaming]
  Stream --> Silver[Silver Parquet]
  Silver --> Pending[별도 Spark Pending 소비자]
  Pending <--> GPU[A5000 추론 API]
  Pending --> EventStream[증분 사건 할당]
  EventStream --> EventInbox[사건 관측 기록]
  EventInbox --> EventBatch[Batch 후보 발견·중심 갱신]
  EventBatch --> Catalog[사건 카탈로그 세대]
  Catalog --> EventStream
  Silver --> Batch[Spark Batch]
  Table[한국은행 산업연관표] --> Batch
  Batch --> Gold[Gold Parquet]
  Stream --> Windows[증분 사건 집계]
  Windows --> Snapshot[서빙 JSON 세대]
  Gold --> Snapshot
  Silver --> Index[FAISS와 문서 ID 매핑]
  Snapshot --> API[FastAPI]
  Index --> API
  API --> UI[Vue]
```

- Collector는 원천 권리 검사, 수집, Bronze 게시와 완료 기록을 맡는다. Spark는 정제·격리·중복 제거, 사건 할당, 창 집계, 배치 기준선과 산업 연관을 맡는다.
- 독립 GPU API는 버전이 지정된 배치 임베딩을 제공한다. Spark Driver의 별도 소비자가 권리를 확인한 Pending을 전송한다. 요청 크기와 병렬도를 제한하고, 장애가 나면 별도로 재시도 상태를 기록한다. Collector와 기본 정제는 계속 실행된다.
- Parquet는 정제·임베딩·집계의 기준 원본이다. 서빙 JSON과 FAISS는 재생성 가능한 산출물이다. FastAPI는 세대 단위 조회·검색을 맡고 Vue는 시각화를 맡는다. 웹 요청에서 Spark 잡을 시작하지 않는다.
- P0의 저장과 처리 기반은 단일 Linux VM의 파일 저장소와 Spark Standalone이다. 기존 Kafka/HDFS/YARN/Airflow/PostgreSQL/Neo4j 계획은 이전 설계로 기록한다. DuckDB/SQLite는 파일 조회에 필요성이 확인될 때 검토하며 장기 저장 고도화 후보는 MariaDB다. 전문 벡터 DB는 초기 범위에서 제외한다.

## 게시와 복구

- Collector는 기존 `staging/`에서 닫은 파일을 동일한 파일시스템의 `bronze/v1/`에 원자적으로 게시한다. 출처별 단일 작성자 규칙을 따른다. Spark는 게시된 경로만 읽고, Driver와 Executor에 같은 데이터 경로를 마운트한다.
- Stream과 Batch는 서로 다른 출력 경로를 사용한다. 단일 게시자가 검증된 세대의 manifest를 원자적으로 교체한다. JSON·FAISS·ID 매핑은 동일 세대로 묶고 실패 시 이전 정상 세대를 유지한다.
- 산업 Batch는 추세 Gold가 고정한 사건 카탈로그를 읽고, 관련성·거래 경로·간선·노드를 별도의 확정 세대로 게시한다. 조회 단계는 산업 결과를 참조 추세 `gold_generation` 및 `event_id`로 결합한다. [산업 Gold 계약](../contracts/industry/event_mapping_v1.md)
- Serving Batch는 추세 Gold·산업 Gold·Silver의 읽기용 JSON과 검증된 FAISS 게시 참조를 하나의 세대에 묶는다. Backend는 로딩과 참조 검증을 마친 읽기 전용 스냅샷을 교체하며 각 HTTP 요청은 한 스냅샷을 고정한다. [Backend 실행과 게시](../infra/backend/README.md)
- 쿼리별 체크포인트를 영속화한다. `foreachBatch` 재실행은 배치 ID와 논리 데이터 키로 처리하고, 확정된 산출물 뒤에 완료 상태를 기록한다. 게시 전후 실패, 체크포인트 재개, 중복·누락을 검증한다. 한 호스트와 저장소 장애는 단일 장애점으로 남는다.
- 사건 Streaming 작업은 완료 임베딩 관측을 증분 게시하고 한 세대의 카탈로그를 읽는다. 사건 Batch 단일 작성자는 새 카탈로그를 준비한 후 포인터를 교체한다. [사건 카탈로그 계약](../contracts/events/catalog_v1.md)
- Gold Batch는 확정 Silver 배치와 카탈로그 세대를 고정해 시간창·원천별 점수 근거를 묶는다. 세 Parquet 테이블의 쓰기가 끝나면 하나의 포인터를 교체한다. [Gold 데이터 계약](../contracts/gold/trends_v1.md)
- Backfill·Replay는 live와 입력, 출력, 배치 ID 범위, 체크포인트를 분리하고 검증 후 승인된 결과만 승격한다. 백업·복원은 출처 권리·보존 조건을 적용하고 이후 RTO/RPO까지 측정한다.

## 장비와 배포

| 장비 | 역할과 확인 항목 |
|---|---|
| Windows i5 32GB / VMware Workstation | Linux VM의 Docker Compose에서 Spark Master·Worker·Driver, Collector, API·UI, 파일 저장소를 운영한다. vCPU·RAM·디스크와 가상 네트워크 방식은 현장 검증 후 정한다. |
| Mac M4 24GB | 전체 소스 개발, Git, 로컬 Mock·CPU 검증 및 운영 배포 파일 작성. |
| Mac M1 32GB | 후속 선택 Worker 및 장애 실험. |
| Ubuntu 24.04 LTS / RTX A5000 | 개발자가 승인된 소스를 배포·빌드하고, Driver·CUDA·PyTorch·VRAM·실제 추론을 확인한다. [AI 운영 ADR](adr/0003-ai-deployment-boundary.md) |

- Windows의 기존 WireGuard와 VM의 왕복 경로, CIDR 및 `AllowedIPs`, 방화벽과 반환 경로를 확인한다. 학원 네트워크 정책과 접근 권한을 확인한 뒤 Bridged/NAT를 판단한다. VM 직접 WireGuard 연결은 별도 승인 후 검토한다. Windows·VMware·방화벽·WireGuard의 운영 설정 변경은 개발자 승인 대상이다.
- 웹은 허용 장비의 LAN/WireGuard에서 HTTP로 제공한다. 인터넷 포트포워딩, 자체 로그인과 HTTPS는 초기 범위에서 제외한다. 동일 Compose 네트워크 서비스는 내부 포트를 우선 사용하며 Spark shuffle과 공유 파일 접근은 VM 내부에 둔다. GPU 요청은 사설 경로에서 배치 크기·타임아웃·전송량을 검증한다.
- VM에서 시간 동기화, 볼륨·디스크, 재시작 정책을 확인한다. 개발·운영 프로필과 서비스별 의존성을 고정한다. Spark 진행 상태·Docker·시스템·GPU·데이터 품질을 우선 확인하며 상세 운영 화면과 Prometheus/Grafana는 후속이다.

## 저장소 경계

`collectors/`와 내부 개발 환경을 유지한다. 신규 작업은 `jobs/batch/`, `jobs/streaming/`, `analysis/`, `api/`, `web/`, `infra/`를 사용한다. 독립 추론 서비스의 경로 후보는 `ai/`이며 계약·테스트·벤치마크는 `contracts/`, `tests/`, `benchmarks/`에 둘 수 있다. 실제 데이터·체크포인트·가중치·VM 파일은 Git 관리 경로 밖에 둔다.
