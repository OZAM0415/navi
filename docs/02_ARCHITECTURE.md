# 시스템 아키텍처와 운영 환경

기존 AMD64 데이터 서버와 별도 A5000에서 사용할 실제 프로필, Cron 기반 Job, 복구 및 이미지 구성은 후속 운영 검증 문서에 연결한다. [실제 데이터 흐름과 물리 서버](REAL_PIPELINE_OPERATIONS.md#물리-서버와-데이터-흐름)

현재 v0.0.2의 물리 배치와 논리 흐름은 [README 아키텍처](../README.md#아키텍처)를 참고한다. Collector는 수집과 Bronze 게시, Structured Streaming은 정제·격리·중복 제거와 Silver·Pending 게시를 맡는다. 별도 Driver 소비자가 임베딩을 요청한다. Spark Batch는 기존 Topic Catalog와 독립 Candidate를 게시하고, Catalog를 기준으로 Topic Gold 및 하위 분석을 준비한다.

Silver는 검증된 새 리비전을 `pending`으로 등록한다. Driver는 운영자가 선정한 소스의 현재 리비전과 정확한 모델에 맞는 완료 벡터를 재사용한다. 이전 실제 Silver의 대기열 표식은 소비 시 해석한다. Cron과 수동 Job은 동일한 실행 잠금과 완료 증표를 쓰며 Silver, 소스 범위, 모델과 저장된 임베딩 상태를 대조한다. 새 파생물은 별도 경로에 게시한다. [실행 및 복구](REAL_PIPELINE_OPERATIONS.md#실제-문서-대기열과-완료-증표)

운영 MVP는 단일 VMware Ubuntu VM의 파일 저장소와 Spark Standalone을 사용한다. FastAPI는 검증된 Serving JSON과 FAISS를 읽고 Vue가 이를 표시한다. 임베딩 요청은 별도 A5000 추론 API와 사설 경로로 주고받는다. [권리와 데이터 계약](03_DATA_SPEC.md) · [운영 배포 가이드](../infra/README.md)

## v0.0.3 목표 아키텍처

Collector, Spark, 모델 서버, 운영 원장 및 읽기 전용 웹 서비스의 실행 경계를 기반으로 기능을 추가한다. 아래 다이어그램의 통합 Topic, 탐색 결과 투영, 관리 입력은 개발 계획이다. [현행 대비 개정 영향](NABI_0.0.3_REVISION.md#변경-영향) · [계약 초안](../contracts/nabi_0.0.3_evolution.md)

```mermaid
flowchart LR
    Source["승인 뉴스"] --> Collect["Collector · Cron"]
    Collect --> Bronze["Bronze · 수집 원장"]
    Bronze --> Silver["Spark Silver · 최신 리비전 · Pending"]
    Silver --> Pending["Spark · 적격 Pending 소비"]
    Scope["설정된 데이터셋과 소스"] --> Pending
    Pending --> GPU["별도 A5000 · BGE-M3 추론"]
    GPU --> Vectors["검증된 BGE-M3 벡터"]
    Scope --> Input["고정 Topic Input"]
    Vectors --> Input
    Silver --> Input
    Input --> Topic["Spark Topic · 소속 · 관계 · 이력"]
    Topic --> Gold["Gold · 관측 창 · 랭킹"]
    Gold --> Industry["산업 의미 매핑 · 공식 거래"]
    Gold --> Index["검색 스냅샷 · FAISS"]
    Gold --> Serving["검증된 Serving 게시물"]
    Industry -.->|선택 산업 결과| Serving
    Index -.->|선택 검색 결과| Serving
    Scope --> Read["읽기 전용 FastAPI"]
    Serving --> Read
    Read --> Web["Topic 대시보드 · 그래프 · 의미 검색"]
    Bronze --> Projection["근거 조회용 페이지 투영"]
    Silver --> Projection
    Topic --> Projection
    Serving --> Projection
    Ledger["Job Ledger · 정제한 진단"] --> Projection
    Projection --> Read
    Read --> Lab["개발자 Explorer · Similarity Lab"]
    Upload["개발자 제공 파일 · 라벨 요청"] --> Inbox["격리된 관리 입력 경계"]
    Inbox --> Profiles["원본 검증 · 공식 표 · 승인 프로파일"]
    Profiles --> Industry
    Inbox --> Labels["버전이 있는 별도 평가 데이터"]
```

Batch가 입력과 세대를 고정하고 원자적으로 게시한다. I01은 공식 산업 프로파일과 거래표의 유효성을 대조한다. F01은 적격 임베딩과 정확한 G01 참조로 진행하며 I01의 준비 상태와 독립적이다. Serving은 G01 코어에 이용할 수 있는 선택 결과를 연결한다. API는 한 요청의 정확한 소스와 게시 참조를 검증한다. 이전 정책 기반 게시물에는 그 표시 계약을 적용한다. UI에서 분석 실행이 필요한 경우 독립 Job이 처리할 요청만 관리 경계에 기록한다. 운영 원장은 실행 증거를, 분석 조회는 적격 콘텐츠와 계보를 제공한다. 사용자 화면과 운영체제 제어 사이에는 기존 분리 경계를 적용한다. [Vertical Slice와 관리 경계](NABI_0.0.3_PLAN.md) · [비공개 분석 결정](adr/0016-source-scoped-private-analysis.md)

## 게시와 복구

- Collector는 기존 `staging/`에서 닫은 파일을 동일한 파일시스템의 `bronze/v1/`에 원자적으로 게시한다. 출처별 단일 작성자 규칙을 따른다. Spark는 게시된 경로만 읽고, Driver와 Executor에 같은 데이터 경로를 마운트한다.
- Stream과 Batch는 서로 다른 출력 경로를 사용한다. 단일 게시자가 검증된 세대의 manifest를 원자적으로 교체한다. JSON·FAISS·ID 매핑은 동일 세대로 묶고 실패 시 이전 정상 세대를 유지한다.
- 산업 Batch는 추세 Gold가 고정한 사건 카탈로그를 읽고, 관련성·거래 경로·간선·노드를 별도의 확정 세대로 게시한다. 조회 단계는 산업 결과를 참조 추세 `gold_generation` 및 `event_id`로 결합한다. [산업 Gold 계약](../contracts/industry/event_mapping_v1.md)
- Serving Batch는 추세 Gold·산업 Gold·Silver의 읽기용 JSON과 검증된 FAISS 게시 참조를 하나의 세대에 묶는다. Backend는 로딩과 참조 검증을 마친 읽기 전용 스냅샷을 교체하며 각 HTTP 요청은 한 스냅샷을 고정한다. [Backend 실행과 게시](../infra/backend/README.md)
- S01 Topic Serving은 같은 G01을 기준으로 I01과 F01을 선택적으로 연결한다. Spark의 DataFrame을 JSONL 읽기 모델에 투영하고 Backend가 소스 범위와 정확한 세대 참조를 읽기 전용으로 확인한다. [Topic Serving 계약](../contracts/serving/topic_v1.md)
- 쿼리별 체크포인트를 영속화한다. `foreachBatch` 재실행은 배치 ID와 논리 데이터 키로 처리하고, 확정된 산출물 뒤에 완료 상태를 기록한다. 게시 전후 실패, 체크포인트 재개, 중복·누락을 검증한다. 단일 VM과 공유 파일시스템은 공통 장애 지점이다.
- 사건 Streaming 작업은 완료 임베딩 관측을 증분 게시하고 한 세대의 카탈로그를 읽는다. 사건 Batch 단일 작성자는 새 카탈로그를 준비한 후 포인터를 교체한다. [사건 카탈로그 계약](../contracts/events/catalog_v1.md)
- Gold Batch는 확정 Silver 배치와 카탈로그 세대를 고정해 시간창·원천별 점수 근거를 묶는다. 세 Parquet 테이블의 쓰기가 끝나면 하나의 포인터를 교체한다. [Gold 데이터 계약](../contracts/gold/trends_v1.md)
- Backfill·Replay는 live와 입력, 출력, 배치 ID 범위, 체크포인트를 분리하고 검증 후 승인된 결과만 승격한다. 백업·복원은 출처 권리·보존 조건을 적용하고 이후 RTO/RPO까지 측정한다.

## 장비와 배포

| 장비 | 역할과 확인 항목 |
|---|---|
| Windows i5-1340P, RAM 32 GB / VMware | Ubuntu Server 24.04 LTS AMD64 VM 한 대 · 8 vCPU, 20 GiB RAM, 동적 OS 디스크 60 GiB·별도 데이터 디스크 150 GiB. Docker Compose와 로컬 공유 파일시스템을 사용한다. |
| Mac M4, RAM 24 GB | Codex CLI 개발, Git 관리, Docker 로컬 검증 및 배포 아카이브 생성. |
| Ubuntu 24.04.5 LTS AMD64 / RTX A5000 | 독립 AI 추론 · 8 vCPU, RAM 24 GB, GPU 24 GB. RTX A5000에서 고정 BGE-M3 1,024차원 CUDA 추론이 확인됐다. [AI 운영 ADR](adr/0003-ai-deployment-boundary.md) |

- VMware는 UEFI, NVMe 및 Bridged Network로 구성하며 VM 주소는 DHCP에서 확인한다. 데이터 디스크는 ext4·UUID로 `/data`에 마운트한다. Docker 저장소와 NABI 데이터는 별도 디렉터리를 사용한다. VM 호스트는 `Asia/Seoul`, 데이터 처리 시각은 UTC다.
- Windows의 사설 네트워크와 VM의 왕복 경로, 방화벽 및 승인 장비의 접속을 개발자가 확인한다. 개발자가 보고한 VM·A5000 실제 처리의 정확한 배포 참조와 종단간 재시작 근거는 D01 및 운영 수용 단계에서 대조한다. [실제 운영 보고](NABI_0.0.3_REVISION.md#조사-기준)
- 웹은 허용 장비의 LAN/WireGuard에서 HTTP로 제공한다. 인터넷 포트포워딩, 자체 로그인과 HTTPS는 초기 범위에서 제외한다. 동일 Compose 네트워크 서비스는 내부 포트를 우선 사용하며 Spark shuffle과 공유 파일 접근은 VM 내부에 둔다. GPU 요청은 사설 경로에서 배치 크기·타임아웃·전송량을 검증한다.
- VM에서 시간 동기화, 볼륨·디스크, 재시작 정책을 확인한다. 개발·운영 프로필과 서비스별 의존성을 고정한다. Spark 진행 상태·Docker·시스템·GPU·데이터 품질을 우선 확인하며 상세 운영 화면과 Prometheus/Grafana는 후속이다.

## 저장소 경계

Collector는 `collectors/`, Spark는 `jobs/batch/`와 `jobs/streaming/`, 추론 서비스는 `ai/`를 사용한다. 분석·검색은 `analysis/`, 사용자 API와 UI는 `api/`와 `web/`, 운영 구성은 `infra/`에 있다. 계약·테스트·벤치마크는 `contracts/`, `tests/`, `benchmarks/`에 둔다. 실데이터·체크포인트·가중치·VM 파일은 Git 관리 경로 밖에 둔다.
