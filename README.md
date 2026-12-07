# 불나방 (NABI)

**Industry Intelligence Platform**

불나방은 문서에서 사회적 이슈와 산업 동향을 발견하고, 관심의 변화와 관련 산업의 공급·사용 관계를 탐색하는 다단계 분석 프로젝트입니다. 현재 제공 화면은 Event MVP를 사용합니다. 별도 Topic 분석은 소속 문서, 트렌드, 산업 매핑까지 합성 데이터로 검증합니다.

산업 이슈는 출처마다 다른 말로 보도됩니다. 불나방은 제목의 의미와 관측 시각·장소·주체의 근거를 함께 살펴 관련 문서를 사건으로 묶습니다. 산업 동향을 조사할 때는 대시보드에서 사건을 찾고, 상세 화면에서 관심 변화와 근거 문서를 확인한 다음, 산업 그래프에서 거래 경로를 따라갈 수 있습니다.

[주요 기능](#주요-기능) · [화면](#화면) · [시작하기](#시작하기) · [아키텍처](#아키텍처) · [기술 스택](#기술-스택) · [데이터와 분석](#데이터와-분석) · [검증](#검증) · [문서](#문서)

## 주요 기능

| 기능 | 불나방에서 할 수 있는 일 |
|---|---|
| 사건 탐색 | 관측 중인 사건을 찾아 언제부터 얼마나 자주 언급됐는지 살펴보고, 분류에 사용한 문서를 열어봅니다. |
| 트렌드 분석 | 시계열에서 관심이 급증하거나 이어지는 구간을 확인합니다. 개별 점수와 가중치, 과거 기준선, 분석에 필요한 데이터가 부족한 이유를 함께 볼 수 있습니다. |
| 산업 관계 그래프 | 관련 산업을 중심으로 공급·사용 방향과 직접 또는 2홉 거래 경로를 탐색합니다. 간선을 선택하면 거래액과 기준연도, 산업연관표의 원본 셀을 볼 수 있습니다. |
| 의미 검색 | 관심 있는 주제를 문장으로 입력해 의미가 가까운 사건이나 문서를 찾습니다. 결과에는 코사인 유사도와 원천 근거가 표시됩니다. |
| 출처와 데이터 상태 | 자료가 어디에서 왔는지, 분석에 사용한 데이터가 언제 게시됐는지, 이용 범위 확인이나 수집 보완이 필요한 출처가 무엇인지 확인합니다. |

## 화면

대시보드에서 관심이 커지는 사건을 살펴보고, 사건 상세에서 시계열과 근거 문서를 확인할 수 있습니다. 아래는 불나방을 실행한 화면입니다. **DEMO DATA** 표시는 합성 사건·문서와 Mock 검색을 뜻합니다. 산업 그래프의 거래 관계는 한국은행 공식 산업연관표에서 가져옵니다. [Frontend 설계·검증](web/README.md)

![트렌드 시계열과 사건 순위를 표시한 종합 대시보드](docs/images/dashboard.png)

<details>
<summary>사건 상세 분석</summary>

![사건 관측 시계열, 점수 근거 및 관련 산업을 표시한 사건 상세](docs/images/event-detail.png)

</details>

<details>
<summary>방사형 산업 관계 그래프</summary>

![중심 산업의 직접 공급·사용 연결과 거래 근거를 표시한 방사형 그래프](docs/images/industry-graph.png)

</details>

<details>
<summary>의미 검색</summary>

![문서 의미 검색의 결과, 유사도와 원천 근거](docs/images/semantic-search.png)

</details>

## 시작하기

저장소를 Git으로 복제한 뒤 루트 디렉터리에서 아래 명령을 실행합니다. Bash와 Docker Engine 또는 Docker Desktop, Compose 플러그인이 필요합니다. 아래 데모는 이미지를 빌드할 때 공개 이미지·패키지 레지스트리를 사용합니다. 수집 API 키, 실제 수집 데이터, GPU, 모델 가중치 없이 격리된 합성 데이터를 조회할 수 있습니다. 같은 셸에서 각 블록을 실행합니다. 실행 설정의 전체 변수는 [Backend 템플릿](infra/backend/.env.example)과 [Frontend 템플릿](infra/web/.env.example)에서 확인할 수 있습니다.

```bash
mkdir -p .data
export NABI_DEMO_ROOT="$(mktemp -d "$PWD/.data/readme-demo.XXXXXX")"
export NABI_API_UID="$(id -u)" NABI_API_GID="$(id -g)"
export NABI_SERVING_DATA="$NABI_DEMO_ROOT/serving" NABI_SEARCH_DATA="$NABI_DEMO_ROOT/index"
export NABI_API_AI_ORIGIN=http://mock-ai:8000 NABI_WEB_ALLOW_DEMO=true
export NABI_API_BIND_IP=127.0.0.1 NABI_WEB_BIND_IP=127.0.0.1
export NABI_API_PORT=18692 NABI_WEB_PORT=18693

docker build -t nabi-ai-dev:0.1.0 -f infra/ai/Dockerfile.dev .
export NABI_AI_TOKEN="$(docker run --rm --network none nabi-ai-dev:0.1.0 python -c 'import secrets; print(secrets.token_hex(24))')"
nabi_demo=(docker compose -p nabi-readme-demo -f infra/backend/compose.yaml -f infra/backend/compose.verify.yaml -f infra/web/compose.yaml)
"${nabi_demo[@]}" build backend frontend
docker run --rm --network none --user "$NABI_API_UID:$NABI_API_GID" --read-only --tmpfs /tmp \
  --mount "type=bind,source=$PWD/api/tests,target=/workspace/api/tests,readonly" \
  --mount "type=bind,source=$NABI_DEMO_ROOT,target=/demo" \
  nabi-backend:0.1.0 python -B -c 'from pathlib import Path; from api.tests.fixture import stage; print(stage(Path("/demo")))'
"${nabi_demo[@]}" up -d --no-build --wait --wait-timeout 60
```

브라우저에서 [로컬 Vue 데모](http://127.0.0.1:18693)를 엽니다. 상태 응답은 각각 `ok`, `data_state=ready`이며 사건 목록과 합성 의미 검색을 확인할 수 있습니다. 포트를 바꾸는 경우 조회 주소에도 같은 포트를 적용합니다.

```bash
curl -fsS http://127.0.0.1:18693/healthz
curl -fsS http://127.0.0.1:18693/ready
curl -fsS 'http://127.0.0.1:18693/api/v1/events?limit=1'
curl -fsS -H 'Content-Type: application/json' \
  -d '{"query":"합성 사건","target":"documents","top_k":2}' http://127.0.0.1:18693/api/v1/search
"${nabi_demo[@]}" stop
unset NABI_AI_TOKEN
```

로컬 Node.js 22 환경에서 Vue 회귀 테스트를 실행합니다.

```bash
npm --prefix web test
```

**Spark 종단간 검증.** 승인된 2020년 전국 산업표 XLSX가 로컬에 있다면 위의 세 이미지에 Spark·FAISS 이미지를 추가하고 Streaming·Pending 소비·Batch·게시·웹 조회를 합성 입력으로 재현합니다. 스크립트가 격리 데이터 경로와 Compose 프로젝트를 생성합니다. Chrome 확인과 종료 명령은 운영 가이드의 로컬 검증 절에 있습니다. [합성 종단간 실행](infra/README.md#mac-종단간-재현) · [Spark 테스트](infra/spark/README.md) · [Vue 테스트](web/README.md)

```bash
export NABI_DATA_UID="$(id -u)" NABI_DATA_GID="$(id -g)"
docker compose -f infra/spark/compose.yaml build spark-master
docker build -t nabi-search:1.14.3 infra/search
export NABI_MVP_WORKBOOK=/path/to/approved-bok-national-2020.xlsx
bash infra/spark/verify_mvp.sh
```

### 운영 배포

데이터 처리 서버는 Windows 호스트 위의 단일 Ubuntu AMD64 VM(8 vCPU, 20 GiB)입니다. 별도 ext4 디스크의 `/data`에 Docker 저장소와 NABI 영속 데이터를 구분해 관리합니다. Collector와 Streaming·Batch 잡은 운영자가 순서와 체크포인트를 지정해 실행합니다. Spark와 Backend가 별도 A5000 서버의 추론 API를 사용하며, 접근은 승인된 사설 인터페이스와 출발지에 한정합니다. AI 서버의 모델 캐시는 Named Volume을 사용합니다. 실제 주소와 토큰은 비공개 환경 파일에서 관리합니다. [VM 배포·복구·수용 판정](infra/README.md#데이터-처리-vm-준비) · [AI 서버 설정](infra/ai/README.md)

## 아키텍처

### 물리 배포 (Physical Deployment Architecture)

```mermaid
flowchart LR
    Mac["Mac M4<br/>개발 · Git · 로컬 Docker 검증"]
    Browser["승인된 사설망의 브라우저"]
    subgraph Windows["Windows 물리 호스트 · VMware"]
        subgraph VM["단일 Ubuntu Server 24.04 LTS AMD64 VM"]
            Collector["Collector<br/>독립 Python · 수동 CLI"]
            subgraph Compose["Docker Compose"]
                Spark["Spark Master · Worker · Driver<br/>Streaming · Pending 소비 · Batch"]
                API["FastAPI<br/>Serving 조회 · FAISS 검색"]
                Web["Vue 정적 UI · 동일 Origin 프록시"]
            end
            Indexer["FAISS CPU 인덱스 게시 잡"]
            Storage[("영속 ext4 /data<br/>Docker 저장소 · NABI 데이터")]
        end
    end
    subgraph GPUHost["별도 Ubuntu AMD64 · RTX A5000"]
        GPU["BGE-M3 추론 컨테이너"]
        Volume[("영속 Named Volume<br/>모델 가중치")]
    end
    Mac -.->|승인 커밋 아카이브| VM
    Collector --> Storage
    Spark <--> Storage
    Indexer <--> Storage
    Storage --> API
    Browser -->|사설 접속| Web
    Web -->|HTTP 프록시| API
    Spark -.->|사설 HTTP 배치 임베딩| GPU
    API -.->|사설 HTTP 질의 임베딩| GPU
    GPU <--> Volume
```

운영 배치는 데이터 처리 VM 한 대와 전용 GPU 서버로 구성됩니다. VM의 Compose 서비스와 수동 CLI는 같은 영속 디스크를 사용합니다. 추론 요청은 사설망을 통해 A5000 서버로 전달하는 구성입니다. [VM 운영 가이드](infra/README.md) · [AI 배포 가이드](infra/ai/README.md)

### 다단계 분석 파이프라인

```mermaid
flowchart TD
    Sources["외부 데이터 출처"] --> Collector --> Bronze["Bronze · 원천 관측과 계보"]
    Bronze --> Stream["Spark Structured Streaming"]
    Stream --> Silver["Silver · 문서 ID, 리비전, 중복 제거"]
    Stream --> PendingAI["임베딩 대기"] --> Embed["권리 확인 · BGE-M3 / 합성 Mock"]
    Silver --> Input["Topic Input · 권리와 최신 리비전"]
    Embed --> Input
    Input --> Assign["Anchor + Centroid + Cosine 할당"]
    Catalog["Topic Catalog"] --> Assign
    Assign --> Existing["기존 Topic 소속"]
    Assign --> Pending["미할당 Pending"]
    Pending --> Discovery["Complete-link 신규 Topic 발견"]
    Existing --> Publish["Batch 카탈로그 게시"]
    Discovery --> Publish --> Catalog
    Catalog --> Gold["Topic Gold · Spark Batch와 trend-v1"]
    Silver --> Gold
    Gold --> I01["산업 후보 + 근거 문서 확인"]
    Catalog --> I01
    BOK["한국은행 공식 산업연관표"] --> I01
    I01 --> IndustryGold["Topic Industry Gold · 공식 1~2홉"]
    Gold -.-> F01["F01 Topic FAISS · 예정"]
    Catalog -.-> F01
    Input -.-> F01
    IndustryGold -.-> S01["S01 Topic Serving · 예정"]
    Gold -.-> S01
    F01 -.-> S01
    S01 -.-> A01["Topic API · Vue 전환 예정"]
    Embed --> Event["기존 Event 탐지·카탈로그"]
    Silver --> EventGold["Event 추세·산업 Gold"]
    Event --> EventGold
    EventGold --> EventServing["Event Serving"]
    EventGold --> EventSearch["Event FAISS IndexFlatIP"]
    EventSearch --> EventServing
    EventServing --> API["FastAPI · Vue Event MVP"]
```

Complete-link는 기존 Topic에 충분히 관련되지 않아 Pending에 남은 문서의 신규 주제를 발견합니다. 기존 소속과 새 후보는 Batch에서 함께 카탈로그로 게시합니다. 산업 분석과 후속 Topic 의미 검색은 같은 Catalog·Gold 세대를 참조하는 별도 파생 경로입니다. 기존 Event API·화면·검색은 현재 제공용으로 유지합니다.

| 기술·알고리즘 | 해결하는 문제 |
|---|---|
| BGE-M3 | 한국어를 포함한 제목을 같은 의미 벡터 공간에 표현합니다. 합성 검증은 Mock 및 Fixture 벡터를 사용합니다. |
| Cosine Similarity | 단위 벡터의 내적으로 의미 방향의 근접도를 계산합니다. |
| Anchor | Topic의 의미 기준점을 고정해 증분 할당의 변화 폭을 줄입니다. |
| Centroid | 적격 소속 문서 벡터의 평균 방향을 대표합니다. |
| Complete-link | Pending 문서에서 새 Topic 후보를 구성하며 군집을 잇는 약한 단일 연결의 영향을 줄입니다. |
| Spark와 trend-v1 | Spark가 분산 정제·조인·시간창 집계를 실행합니다. trend-v1은 언급량과 변화, 다양성, 지속성, 최근성을 계산합니다. |
| Centroid와 개별 문서 근거 | Topic의 산업 후보를 좁히고 각 후보의 적격 리비전에서 의미 관련성을 확인합니다. |
| 방향·가중 그래프와 1~2홉 | 공식 표의 공급→사용 간선을 따라 직접·간접 거래 경로와 원천 셀을 찾습니다. |
| FAISS IndexFlatIP | 정규화된 벡터의 내적으로 정확 의미 검색을 수행합니다. |

Topic Catalog와 Gold, Topic Industry Gold는 합성 파이프라인에서 검증합니다. 산업 관계는 실제 2020년 공식 거래표를 사용하며, 실제 Topic의 산업 매핑 품질과 운영 검증은 남아 있습니다. 의미 유사도, 트렌드 점수, 공식 거래액은 각자의 근거를 표시합니다. [Topic 탐지](docs/TOPIC_DETECTION.md) · [Topic Gold](docs/TOPIC_GOLD.md) · [Topic 산업 매핑과 실측](docs/TOPIC_INDUSTRY.md) · [상세 시스템 설계](docs/02_ARCHITECTURE.md)

## 기술 스택

| 영역 | 기술과 선택 이유 |
|---|---|
| Programming Languages | Collector Python **3.14.7**, Spark·AI·검색·Backend Python **3.12.16**, Frontend TypeScript **5.9.3**. 실행 환경을 컴포넌트별로 고정합니다. |
| Data Collection | Python CLI와 출처별 어댑터. 수집 ID 및 완료 기록을 재사용합니다. |
| Data Processing | Apache Spark/PySpark **4.1.4**, OpenJDK **17**. 동일한 DataFrame 기반으로 파일 증분 정제와 배치 집계를 수행합니다. |
| Data Storage | Bronze JSONL, Silver·Gold Parquet, Serving JSON. 파일을 게시·검증·재처리하며 앱 전용 데이터베이스 없이 읽기 스냅샷을 제공합니다. |
| Machine Learning / AI | `BAAI/bge-m3`, PyTorch **2.11.0+cu128**, CUDA Runtime **12.8**, Transformers **5.12.1**. 독립 GPU 서비스가 한국어를 포함한 다국어 임베딩을 생성합니다. |
| Vector Search | FAISS CPU **1.14.3**, NumPy **2.5.2**. 정규화 벡터에 `IndexFlatIP`를 적용해 정확 검색을 수행합니다. |
| Backend | FastAPI **0.165.1**, Uvicorn **0.52.4**. 버전이 지정된 REST API와 OpenAPI를 제공하고 읽기·검색 장애를 분리합니다. |
| Frontend | Vue **3.5.47**, Vue Router **4.6.5**, Vite **8.4.1**, Node.js **22.20.0**(이미지), Apache ECharts **6.1.0**, Vue Flow **1.48.2**, Fetch API. 시계열, 그래프 탐색, 사설 동일 Origin 조회를 제공합니다. |
| Infrastructure | VMware, Docker Engine·Compose 플러그인, Spark Standalone, 로컬 공유 파일시스템, 별도 RTX A5000. AI 호스트 실측 Docker **29.9.2** / Compose **5.6.1**, 데이터 VM 설치 버전은 현장에서 확인합니다. |
| Testing | pytest **9.2.0**(Spark 개발 환경), Python `unittest`, Node 테스트 러너, Postman CLI, Chrome CDP. 회귀에서 HTTP 및 브라우저 종단간까지 검증합니다. |
| Version Control | Git 작업 브랜치, Conventional Commits, 승인 커밋 기반 검증·배포 아카이브. |

## 데이터와 분석

- **Medallion Architecture.** Bronze는 이용 조건이 허용한 원천 자료와 수집 ID를 보존합니다. Silver는 스키마를 검증하고 출처와 원천 ID에서 안정적인 `doc_id`를 생성합니다. 내용이 바뀌면 새 `revision_id`에 기록하며 원천·처리 이력을 추적합니다. Gold는 분석 시간창, 카탈로그 세대와 점수 근거를 보존합니다.
- **증분, 중복 제거, 복구.** 체크포인트가 파일 처리 위치를 기억합니다. 배치 ID와 문서·리비전 키로 중복 게시를 막고, 실패 배치를 재실행할 수 있습니다. Gold, FAISS, Serving은 산출물과 참조를 검증한 뒤 세대 포인터를 원자적으로 교체합니다. HTTP 요청은 한 번 선택한 Serving 스냅샷을 사용합니다.
- **임베딩과 사건 생명주기.** BGE-M3는 한국어를 포함한 다국어 문서 비교에 사용합니다. 모델 리비전과 `title-v1` 전처리를 고정하며 1,024차원 Dense Embedding을 L2 정규화합니다. 사건 할당은 코사인 유사도와 관측 시간창·장소·주체 근거를 확인합니다. 불충분한 문서는 미분류 상태로 보존합니다. Batch가 신규 사건과 중심 벡터를 게시하고 관측에 따라 상태를 갱신합니다. FAISS는 동일한 모델·전처리 공간의 정규화 벡터를 내적으로 정확 검색합니다. 코사인 유사도는 벡터 공간의 의미적 근접도를 나타냅니다.
- **산업 매핑.** 사건과 산업 설명의 의미적 관련성을 평가하고, 한국은행 2020년 전국 실측표의 33개 산업에 연결합니다. 거래는 공급 행에서 사용 열로 향하며 단위는 백만원입니다. 1~2홉 경로, 거래 부호, 원본 셀을 보존합니다. 산업 관련성·트렌드·거래액은 각기 다른 지표입니다. 피해·수혜의 인과 추론과 경제 예측은 MVP 범위 밖입니다.

| 트렌드 요소 | 기본 가중치 | 계산 관점 |
|---|---:|---|
| 절대 언급량 | 40% | 시간창의 고유 문서 규모 |
| 증가 추세 | 25% | 과거 기준선 대비 증감과 저표본 보정 |
| 출처 다양성 | 15% | 관측 가능한 출처 수와 참여 범위 |
| 지속성 | 10% | 여러 시간창에 걸친 관측 여부 |
| 최신성 | 10% | 분석 기준 시각과 최근 관측의 간격 |

트렌드 점수에는 증가율과 함께 규모·다양성·지속성·최신성이 반영됩니다. 예를 들어 적은 문서가 짧은 시간에 몰린 사건은 증가율이 높을 수 있지만, 다른 요소에서도 같은 평가를 받는 것은 아닙니다. 과거 기준선이 부족하면 화면에 데이터 부족(`insufficient_baseline`)을 표시하고 점수는 `null`로 제공합니다. 분석 신뢰도와 발생·게시·수집·처리 시각도 구분합니다. [Silver 계약](contracts/silver/bronze_to_silver_v1.md) · [사건 카탈로그](contracts/events/catalog_v1.md) · [트렌드 계약](contracts/gold/trends_v1.md) · [검색 계약](contracts/search/faiss_v1.md)

### 데이터 출처와 이용 조건

| 출처 | 확보 및 사용 상태 | 이용 조건과 한계 |
|---|---|---|
| 문화체육관광부 정책브리핑 정책뉴스 | REST API로 수집한 승인 표본 11건과 과거 조회의 고유 메타데이터 125건을 보관합니다. 조회 범위와 응답 건수를 확인하는 동안 추가 호출을 중단한 상태입니다. | 확인한 공공누리 제1유형 메타데이터 범위와 출처 표기를 적용합니다. 원문 저장·재배포 확대와 실제 임베딩·분류·검색은 이용 범위 확인이 필요합니다. `ApproveDate`의 의미와 시간대, 수집 완전성에 대한 확인이 필요합니다. 현재 실제 임베딩은 이용 범위 확인 대기(`blocked_source_rights`), 과거 분석은 기준선 부족(`insufficient_baseline`)으로 표시합니다. |
| 한국은행 산업연관표 (KOSIS) | 전국 2020년 실측 생산자가격 통합대분류 XLSX의 33×33 거래 블록을 사용합니다. | 출처와 기준연도, 거래 수치·의미를 보존합니다. 2020년 구조로 현재의 인과 효과를 추정하는 기능은 범위 밖입니다. |
| 확대 후보 | 공식 통계·공개 뉴스 소스와 2024년 연장 산업연관표를 검토할 계획입니다. | 출처마다 수집·저장·표시·재배포·임베딩 범위를 검토한 뒤 도입합니다. |

[출처 등록부](docs/SOURCE_REGISTRY.md) · [제공기관 문의 항목](docs/POLICY_NEWS_INQUIRY.md)

## 저장소 구조

```text
collectors/   원천 어댑터, 수집 CLI와 Bronze 게시
jobs/         Spark Streaming·Batch와 대기 임베딩·서빙 게시 잡
ai/           독립 BGE-M3 추론 API와 Mock 모델
analysis/     사건 탐지, 트렌드, 산업 관계 및 FAISS 분석
api/          사용자 REST API와 Serving 스냅샷
web/          Vue 대시보드, 정적 서버 및 브라우저 검사
infra/        Compose, Dockerfile, 실행·배포 가이드
contracts/    저장 계층, 추론·검색·Backend API 계약
docs/         설계, ADR, 출처 등록부 및 검증 장부
tests/        컴포넌트 회귀와 합성 통합 시나리오
benchmarks/   FAISS 등 재현용 성능 측정
```

## 검증

불나방의 로컬 데모는 수집부터 대시보드까지 합성 입력으로 실행할 수 있습니다. A5000 추론에는 실제 BGE-M3 CUDA 모델을 사용했으며, 아래 응답 시간과 처리량은 각각 표에 적힌 입력·환경에서 측정한 값입니다.

| 검증 | 재현 환경 및 결과 |
|---|---|
| 회귀·브라우저 | Python **135개**, Vue **9개**, Postman **5개**, Chrome **63개** 검사 통과. |
| 합성 종단간 | 새 문서와 리비전이 들어올 때 문서 수, 계보, 사건 ID를 비교합니다. 같은 입력의 반복 게시와 서비스 재시작에서 Serving 세대 재사용을 확인하는 시나리오가 포함됩니다. |
| A5000 실제 CUDA 추론 | RTX A5000, 실제 BGE-M3 CUDA 모델, 합성 입력, 루프백 요청으로 배치를 **3회** 측정했습니다. **85.05 documents/s**, 요청 지연 중앙값 **16.99 ms**, VRAM **1,375 / 24,564 MiB**입니다. |
| FAISS 정확 검색 | Mac ARM64, 1스레드, 합성 10만 벡터(1,024차원 `float32`), Top-10, 40질의에서 p50 **5.397 ms**, p95 **6.410 ms**. |
| Backend HTTP | Linux ARM64 Docker 합성 데이터, 각 40회 순차 요청. 일반 조회 p50/p95 **1.316/2.406 ms**, Mock AI 포함 검색 **2.672/3.888 ms**. |

[테스트와 P0 장부](docs/DEVELOPMENT_STATUS.md) · [GPU 검증](infra/ai/README.md#실제-amd64-gpu-검증) · [FAISS 재현](infra/search/README.md#측정)

## 한계와 로드맵

현재 불나방은 로컬에서 합성 데이터로 살펴볼 수 있는 MVP입니다. 수집 표본과 실제 GPU 추론을 각각 확보했으며, 수집 문서의 사건 분석에는 출처별 이용 범위 확인과 과거 기준선 확보가 필요합니다. 데이터 처리 VM은 단일 장애 지점이며, 운영 VM과 AI 서버를 연결한 종단간 처리 및 재시작 검증이 남아 있습니다.

운영 배포와 복구 검증을 우선합니다. 이후 데이터 출처 확대, 사건 분류와 트렌드 점수 평가, 운영 모니터링, 필요 시 Spark Worker 확장, 검색 품질 비교를 검토합니다. Reranker와 RAG 기반 근거 분석은 후속 계획입니다. [개발 로드맵](docs/06_ROADMAP.md)

## 문서

| 문서 | 확인할 내용 |
|---|---|
| [시스템 설계](docs/02_ARCHITECTURE.md) · [D01~D32](docs/DECISIONS.md) · [ADR](docs/adr) | 아키텍처, 의사결정과 운영 경계 |
| [개발 장부](docs/DEVELOPMENT_STATUS.md) · [제품 범위 및 P0 기준](docs/01_PRD.md) | 검증 증거, 남은 수용 조건 |
| [Collector](collectors/README.md) · [Spark](infra/spark/README.md) · [데이터 명세](docs/03_DATA_SPEC.md) | 수집, Bronze·Silver, Batch와 체크포인트 |
| [AI 서버 가이드](infra/ai/README.md) · [데이터 VM 가이드](infra/README.md) | 이미지, 사설 연결, 배포 및 복구 |
| [Backend 계약](contracts/api/backend_v1.md) · [OpenAPI](contracts/api/openapi.v1.json) · [Frontend](web/README.md) | API, 화면 상태, 브라우저 재현 |
| [종단간 검증](infra/spark/verify_mvp.sh) · [출처 등록부](docs/SOURCE_REGISTRY.md) | 합성 테스트 시나리오와 이용 조건 |

**라이선스.** 프로젝트 자체 라이선스는 아직 명시되지 않았습니다. BGE-M3는 상류 모델의 MIT 라이선스를 따르며, 외부 라이브러리와 원천 데이터에는 각 배포처의 라이선스와 이용 조건이 적용됩니다. [AI 모델 정보](infra/ai/README.md) · [데이터 이용 조건](docs/SOURCE_REGISTRY.md)
