# 시스템 아키텍처와 운영 환경

[README의 전체 흐름](../README.md#다단계-분석-파이프라인)에서 이어진다. 이 문서는 **어디에서 실행하고 무엇을 읽는지** 설명한다. 실제 기동 순서와 재실행은 [운영 가이드](../infra/README.md#v003-자동-배치와-복구)를 따른다.

## v0.0.3 운영 기준

기준은 `b68a0bbc`의 실제 데이터 프로필이다. 다음은 코드와 배포 설정에서 확인한 구성이다. 개별 VM에서 활성화한 옵션과 최신 게시물은 [운영 상태](../contracts/api/operations_status_v1.md)에서 별도로 확인한다.

### 물리 배포

```mermaid
flowchart TD
    Browser["사설망 브라우저"] --> Web
    subgraph VM["데이터 VM"]
        Web["Vue · 동일 출처 프록시"] --> API["FastAPI"]
        Disk[("영속 디스크 · /data")] -->|읽기 전용| API
        Collector["Collector"] --> Disk
        Spark["Spark Standalone<br/>Master · Worker · Driver"] <--> Disk
        Index["FAISS CPU 색인"] <--> Disk
    end
    subgraph Host["별도 GPU 서버"]
        AI["RTX A5000 · BGE-M3"] --- Cache[("모델 볼륨")]
    end
    Spark -->|문서·산업 프로파일| AI
    API -->|검색 질의| AI
```

[데이터 VM의 Docker Compose](../infra/ops/compose.yaml)에서 수집기·Spark Driver·색인기는 각자의 Cron을 실행한다. 공유 저장소의 호스트 데이터 경로는 컨테이너의 `/nabi/data`에 연결된다. Backend는 읽기 전용이다. [GPU 서버](../infra/ops/compose.gpu.yaml)는 사설 HTTP로 벡터를 반환한다. 문서·산업 프로파일은 배치에서, 사용자 질의는 검색 시에 요청한다. 모델 캐시는 GPU 서버에 남고 분석 결과는 데이터 VM에 저장된다.

Mac은 개발·로컬 검증·릴리스 준비를 담당한다. 배포 시 운영자는 승인한 커밋의 번들과 레지스트리 이미지를 같은 Compose 프로젝트에 적용한다. [장비 구성](#장비와-배포) · [빌드·검증·복구](../infra/ops/RELEASE_0.0.3.md)

### 수집에서 Topic Input까지

```mermaid
flowchart TD
    C["Collector · policy-news"] --> B[("Bronze v1 · JSONL")]
    B --> ST["Structured Streaming · AvailableNow"]
    ST --> D[("Silver · 리비전과 계보")]
    ST --> Q[("Silver · 임베딩 대기열")]
    Q --> V["Driver · 검증과 필요 시 GPU 요청"]
    D -->|현재 리비전| V
    V --> E[("완료 임베딩")]
    D --> T["Spark Batch · Topic Input"]
    E --> T
```

- [수집기](../collectors/nabi_collector/runner.py)는 허용 메타데이터를 임시 파일에 쓰고 같은 파일시스템에서 원자적으로 게시한다. [수집 원장](../jobs/operations_collection.py)은 슬롯·호출·응답과 완료를 대조한다. 검증된 빈 응답은 데이터 파일 없이도 구분한다.
- [Silver](../jobs/streaming/bronze_to_silver.py)는 처리할 파일이 있을 때 `AvailableNow`로 기동한다. `foreachBatch`에서 문서·계보·격리·대기열을 하나의 배치로 게시한다. 체크포인트는 입력 진행 위치를, 확정 배치와 증거는 실제 출력을 나타낸다.
- [Pending 소비자](../jobs/embedding_pending.py)는 설정한 출처의 최신 문서 키를 대조한다. [Driver](../ai/consumer.py)는 유효한 완료 파일을 재사용하거나 인증된 API로 제목을 보낸다. 키·모델 리비전·`title-v1`·CUDA·1,024차원·유한값·L2 정규화를 검증하고 저장한다. GPU 장애 중에도 Silver를 게시할 수 있다. [이전 대기열과 복구](REAL_PIPELINE_OPERATIONS.md#실제-문서-대기열과-완료-증표)
- [Topic Input](../jobs/batch/topic_input.py)은 기준 시점의 최신 Silver와 동일 공간의 완료 벡터가 일치하는 적격 문서를 고정한다. 미완료 최신 문서를 과거 리비전으로 대체하지 않는다. 문서 목록의 기준은 이 Input에 연결된 Serving 게시물이다.

### Topic과 Event

| 구분 | Topic | Event MVP |
|---|---|---|
| 분석 단위 | 여러 시점·장소에 걸쳐 이어지는 주제 | 시간 범위·장소·주체가 맞는 구체적 사건 |
| 입력 | `real` 정책뉴스의 적격 리비전과 완료 벡터. 합성 프로필은 분리 | 합성 Fixture 또는 `mock` Silver 및 같은 공간의 벡터와 문맥 근거 |
| 탐지 | [Catalog v1·독립 후보·단발 R01b](TOPIC_CLUSTERING_DESIGN.md#v003-분류-경로) | [증분 관측과 사건 Batch](EVENT_DETECTION.md#event-mvp-데이터-흐름) |
| 게시·조회 | [Topic Gold](TOPIC_GOLD.md#관측량과-점수) → [Topic Serving](TOPIC_SERVING.md#게시-세대와-조회) → `/topics` | 자체 Gold와 Event Serving → 실제 모드의 `/event-dashboard` |
| 검증 범위 | 실제 모드의 자동 배치는 v1이다. [운영 기사 표시](DEVELOPMENT_STATUS.md#2026-12-11-kst--r01a-수집-기사-탐색)와 합성 종단간 검증을 구분한다 | 기존 탐지·트렌드 CLI는 합성 전용이다. 실제 사건 게시와 품질은 미검증이다 |

두 경로는 문서와 리비전 키, 임베딩 공간 검사, 코사인 함수와 점수 계산을 공유한다. 모델·데이터셋이 다른 벡터와 게시물은 섞지 않는다. [Topic Batch](../jobs/batch/topic_catalog.py)의 선택 입력 `--event-catalog`가 같은 공간의 불변 Event 세대를 가리킬 때만 [`event_links`](../analysis/topic_batch.py#L100-L115)가 공통 `doc_id`와 `revision_id`로 관계를 만든다. [일반 자동 배치](../jobs/operations_pipeline.py#L553-L562)는 이 옵션을 전달하지 않는다. Event 없이 Topic을 생성하고 조회할 수 있다.

[산업 매핑과 거래 그래프](TOPIC_INDUSTRY.md#의미-매핑과-공식-거래)와 [검색 스냅샷과 FAISS](TOPIC_SEARCH.md#처리-흐름)는 각각 같은 Topic Gold를 기준으로 한다. 기능별 입력이 충족된 경로만 Serving에 연결한다.

## v0.0.4 Data Foundation 목표 아키텍처

[ADR 0017](adr/0017-document-contract.md)에서 채택한 목표다. 현재 운영은 v0.0.3을 유지한다. 다중 소스 Collector가 기존 봉투를 사용하되 GAL은 현재 정책뉴스 입력 루트와 겹치지 않는 경로에 적격 행만 게시하는 안이다.

```mermaid
flowchart TD
    P["정책뉴스 · 제목과 선택 부제목"] --> PB[("기존 Bronze v1")]
    PB --> Old["기존 Silver v1 보존"]
    PB --> PS["Silver v2 · 정책뉴스"]
    G["GAL · 한국어와 필수 필드 검사"] -.-> GB[("별도 Bronze v1")]
    GB -.-> GS["Silver v2 · GAL"]
    PS --> H["공통 문서 계약과 소스별 계보"]
    GS -.-> H
    H --> A["기존 분석과 호환성 검증"]
    A --> UI["API와 Vue"]
    BOK["검증된 산업연관표"] --> R["DF06 · 독립 거래 조회"]
    R --> UI
```

두 v2 스트림은 소스별 입력·체크포인트·완료 증거를 분리한다. 기존 v1은 복귀를 위해 보존한다. 점선의 GAL은 이용 범위 확인 전 비활성이다. 허용 소스의 정확한 리비전과 기존 모델 공간을 대조하고, 필요한 벡터만 검증·저장한 후 새 파생 세대와 이전 결과를 비교한다. DF06은 Event·Topic·산업 프로파일·GPU 없이 공식 거래표를 조회하는 계획이다. [v0.0.5 품질 실험](NABI_0.0.4_PLAN.md#v005--analysis-quality)은 별도다.

[문서 계약](../contracts/silver/document_v2.md) · [현행 제약과 이행](DF02_DOCUMENT_CONTRACT.md) · [단계별 계획](NABI_0.0.4_PLAN.md)

## v0.0.3 목표 아키텍처

아래는 v0.0.3 **기획 당시** 검토한 확장 범위다. 릴리스 구현은 [운영 기준](#v003-운영-기준)에서 확인한다. [현행 대비 개정 영향](NABI_0.0.3_REVISION.md#변경-영향) · [계약 초안](../contracts/nabi_0.0.3_evolution.md)

| 당시 목표 | 입력과 제공 경계 |
|---|---|
| 통합 Topic·랭킹 | 소속·관계·변경 이력을 기준으로 시간창과 랭킹을 설명한다. 현재 단발 R01b가 자동 Catalog를 교체하지 않는다 |
| Pipeline Explorer·Similarity Lab | Bronze·Silver·Topic·Serving과 Job 원장에서 허용된 근거와 진단만 페이지별로 조회한다. R01a는 그중 수집 문서 목록을 제공한다 |
| 관리 입력 | 개발자 파일과 라벨 요청은 별도 쓰기 경계에서 검증하고 독립 Job으로 처리하는 제안이다. 공식 표·프로파일과 버전별 평가 데이터를 구분한다. 조회 API에 운영 제어 권한을 부여하지 않는다 |

[Vertical Slice와 관리 경계](NABI_0.0.3_PLAN.md) · [비공개 분석 결정](adr/0016-source-scoped-private-analysis.md)

## 게시와 복구

- Collector는 기존 `staging/`에서 닫은 파일을 동일한 파일시스템의 `bronze/v1/`에 원자적으로 게시한다. 출처별 단일 작성자 규칙을 따른다. Spark는 게시된 경로만 읽고, Driver와 Executor에 같은 데이터 경로를 마운트한다.
- Stream과 Batch는 서로 다른 출력 경로를 사용한다. 단일 게시자가 검증된 세대의 manifest를 원자적으로 교체한다. JSON·FAISS·ID 매핑은 동일 세대로 묶고 실패 시 이전 정상 세대를 유지한다.
- Event 산업 Batch는 추세 Gold가 고정한 사건 카탈로그를 읽고, 관련성·거래 경로·간선·노드를 별도의 확정 세대로 게시한다. 조회 단계는 산업 결과를 참조 추세 `gold_generation` 및 `event_id`로 결합한다. [산업 Gold 계약](../contracts/industry/event_mapping_v1.md)
- Event Serving Batch는 추세 Gold·산업 Gold·Silver의 읽기용 JSON과 검증된 FAISS 게시 참조를 하나의 세대에 묶는다. Backend는 로딩과 참조 검증을 마친 읽기 전용 스냅샷을 교체하며 각 HTTP 요청은 한 스냅샷을 고정한다. [Backend 실행과 게시](../infra/backend/README.md)
- S01 Topic Serving은 같은 G01을 기준으로 I01과 F01을 선택적으로 연결한다. Spark의 DataFrame을 JSONL 읽기 모델에 투영하고 Backend가 소스 범위와 정확한 세대 참조를 읽기 전용으로 확인한다. [Topic Serving 계약](../contracts/serving/topic_v1.md)
- 쿼리별 체크포인트를 영속화한다. `foreachBatch` 재실행은 배치 ID와 논리 데이터 키로 처리하고, 확정된 산출물 뒤에 완료 상태를 기록한다. 게시 전후 실패, 체크포인트 재개, 중복·누락을 검증한다. 단일 VM과 공유 파일시스템은 공통 장애 지점이다.
- 사건 Streaming 작업은 완료 임베딩 관측을 증분 게시하고 한 세대의 카탈로그를 읽는다. 사건 Batch 단일 작성자는 새 카탈로그를 준비한 후 포인터를 교체한다. [사건 카탈로그 계약](../contracts/events/catalog_v1.md)
- Event Gold Batch는 확정 Silver 배치와 카탈로그 세대를 고정해 시간창·원천별 점수 근거를 묶는다. 세 Parquet 테이블의 쓰기가 끝나면 하나의 포인터를 교체한다. [Gold 데이터 계약](../contracts/gold/trends_v1.md)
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
