# 불나방 (NABI)

**뉴스에서 함께 등장하는 주제를 찾고, 시간에 따른 변화와 관련 산업을 탐색하는 개인 연구·학습 프로젝트입니다.**

어떤 기사들이 같은 주제를 다루는지, 그 주제가 어느 산업과 가까운지, 해당 산업은 어디에 제품을 공급하는지 살펴봅니다. 기사 제목의 의미는 BGE-M3로 비교하고, 산업 간 거래는 한국은행 실측표의 원본 셀까지 추적합니다.

[아키텍처](#아키텍처) · [주요 기능](#주요-기능) · [화면](#화면) · [기술 스택](#기술-스택) · [실행](#시작하기) · [검증](#검증) · [기술 문서 목차](docs/README.md)

## 아키텍처

### 다단계 분석 파이프라인

**운영 기준 v0.0.3**에서 정책뉴스 한 건이 화면에 도달하는 경로입니다. 사각형은 처리·조회 단계, 원통은 저장된 데이터, 점선은 선택 기능입니다. 화살표는 데이터가 쓰이는 방향을 나타냅니다.

```mermaid
flowchart TD
    C["Collector · 정책뉴스 수집"] --> B[("Bronze · JSONL")]
    B --> ST["Spark · 증분 정제<br/>Structured Streaming"]
    ST --> S[("Silver · Parquet")]
    S --> E["BGE-M3 · GPU 임베딩"]
    E --> T["Spark Batch<br/>Topic 탐지와 집계"]
    T --> G[("Topic Gold · Parquet")]
    G -.-> F["FAISS 의미 검색"]
    G --> R[("Topic Serving · JSONL")]
    G -.-> I["산업 매핑과 거래 경로"]
    BOK[("한국은행 산업연관표")] -.-> I
    F -.-> R
    I -.-> R
    R --> A["FastAPI · 조회"]
    A --> W["Vue · 탐색"]
```

Collector가 허용된 메타데이터를 게시하면 Spark가 새 파일을 정제하고 기사별 개정 이력을 보존합니다. Driver는 최신 제목의 유효한 벡터를 재사용하고, 필요한 벡터만 별도 RTX A5000 서버에 요청해 검증·저장합니다.

Topic Input은 Silver의 최신 기사와 완료 벡터를 연결합니다. 기본 배치는 Catalog v1으로 소속을 정하고 시간창별 관측량을 집계합니다. Serving은 이 결과와 문서 근거를 묶어 제공합니다. **산업 매핑과 검색은 서로 독립적**이며 준비된 기능만 연결됩니다.

### 물리 배포 (Physical Deployment Architecture)

Ubuntu AMD64 VM 한 대에서 Collector, Spark Standalone, FAISS 색인, FastAPI와 Vue를 실행합니다. VM은 영속 디스크를 공유하고 Backend는 게시 데이터를 읽기 전용으로 엽니다. 별도 GPU 서버가 사설망에서 임베딩을 담당합니다. 브라우저는 Vue와 같은 주소로 API를 호출합니다.

[물리 배치와 입력 의존성](docs/02_ARCHITECTURE.md#v003-운영-기준) · [Cron 실행 순서와 복구](infra/README.md#v003-자동-배치와-복구) · [게시물 선택](docs/TOPIC_SERVING.md#게시-세대와-조회)

## 주요 기능

| 확인하고 싶은 내용 | 실제 모드에서 보는 곳 |
|---|---|
| 어떤 기사가 분석에 들어갔나 | `/pipeline/documents`에서 출처·제목·원천 링크와 정확한 리비전을 확인합니다. 확정 Topic이 0개여도 게시된 적격 문서를 탐색할 수 있습니다. |
| 어떤 주제가 형성됐나 | `/topics`에서 확정 Topic의 소속 기사와 시간별 관측량을 봅니다. `/topics/candidates`는 비슷한 기사 그룹을 독립적으로 보여줍니다. |
| 관련 산업과 거래 방향은 무엇인가 | Topic 상세에서 산업 관련성의 근거 기사와 한국은행의 공급→사용 거래 경로를 구분해 봅니다. 산업 결과가 필요합니다. |
| 같은 의미를 담은 다른 기사가 있나 | 검색이 활성화된 `/topics/search`에서 Topic과 문서를 찾습니다. 특정 Topic 안에서 문서 범위를 좁힐 수 있습니다. |
| 데이터가 비었나, 아직 준비되지 않았나 | `/status`에서 수집·처리 기록과 Topic·Event의 게시 상태를 각각 확인합니다. |

**Topic**은 장소와 주체가 달라도 이어지는 사회적 이슈나 산업 동향입니다. **Event**는 시간·장소·주체가 맞는 구체적 사건입니다. 실제 모드의 기본 홈은 `/topics`입니다. 기존 `/event-dashboard`는 독립적인 Event 게시물이 필요하며, 사건 탐지 CLI는 합성 입력만 지원합니다. [두 분석의 연결 조건](docs/02_ARCHITECTURE.md#topic과-event)

## 화면

아래 화면은 **합성 데이터로 재현한 예시**입니다. Topic 목록에서 상세 화면으로 들어가면 관련 문서와 산업 관계를 확인할 수 있습니다. 거래액은 한국은행 공식 통계입니다. [Topic 화면과 검증](docs/TOPIC_DASHBOARD.md#화면-캡처) · [Frontend 가이드](web/README.md)

![합성 Topic 목록과 게시물 정보](docs/images/topic-list-desktop.png)

<details>
<summary>Topic 상세와 산업 거래 근거</summary>

![Topic 상세의 산업 관계 전체 화면과 공식 거래 근거](docs/images/topic-industries-fullscreen.png)

</details>

<details>
<summary>기존 Event MVP · 대시보드, 사건 상세, 산업 그래프, 문서 검색</summary>

DEMO DATA 화면은 합성 사건·문서와 Mock 검색을 사용합니다.

![트렌드 시계열과 사건 순위를 표시한 종합 대시보드](docs/images/dashboard.png)

![사건 관측 시계열, 점수 근거 및 관련 산업을 표시한 사건 상세](docs/images/event-detail.png)

![중심 산업의 직접 공급·사용 연결과 거래 근거를 표시한 방사형 그래프](docs/images/industry-graph.png)

![문서 의미 검색의 결과, 유사도와 원천 근거](docs/images/semantic-search.png)

</details>

## 기술 스택

| 기술 | 선택 이유 |
|---|---|
| Python · Spark | 수집 어댑터를 독립 실행하고 Spark DataFrame으로 파일 증분 처리와 시간창 집계를 나눕니다. |
| JSONL · Parquet | 수집 단위의 계보를 남기고, 분석에 필요한 열을 읽고, 조회용 결과를 별도로 게시합니다. |
| BGE-M3 · FAISS CPU | 같은 임베딩 공간에서 한국어 제목과 질의를 비교합니다. 정규화 벡터의 내적으로 정확 검색합니다. |
| FastAPI · Vue 3 | 게시물을 읽는 API와 화면을 연결합니다. ECharts로 시계열을, Vue Flow로 산업 관계를 표현합니다. |
| Docker Compose · Supercronic | 수집·데이터 처리·색인 작업을 각 서비스 안에서 독립적인 주기로 실행합니다. |

<details>
<summary>컴포넌트별 기술 버전과 검증 도구</summary>

| 영역 | 기술과 선택 이유 |
|---|---|
| Programming Languages | Collector Python **3.14.7**, Spark·AI·검색·Backend Python **3.12.16**, Frontend TypeScript **5.9.3**. 실행 환경을 컴포넌트별로 고정합니다. |
| Data Collection | Python CLI와 출처별 어댑터. 수집 ID 및 완료 기록을 재사용합니다. |
| Data Processing | Apache Spark/PySpark **4.1.4**, OpenJDK **17**. 동일한 DataFrame 기반으로 파일 증분 정제와 배치 집계를 수행합니다. |
| Data Storage | Bronze JSONL, Silver·Gold Parquet, Topic Serving JSONL, Event Serving JSON. 파일을 게시·검증·재처리하며 앱 전용 데이터베이스 없이 읽기 스냅샷을 제공합니다. |
| Machine Learning / AI | `BAAI/bge-m3`, PyTorch **2.11.0+cu128**, CUDA Runtime **12.8**, Transformers **5.12.1**. 독립 GPU 서비스가 한국어를 포함한 다국어 임베딩을 생성합니다. |
| Vector Search | FAISS CPU **1.14.3**, NumPy **2.5.2**. 정규화 벡터에 `IndexFlatIP`를 적용해 정확 검색을 수행합니다. |
| Backend | FastAPI **0.165.1**, Uvicorn **0.52.4**. 버전이 지정된 REST API와 OpenAPI를 제공하고 읽기·검색 장애를 분리합니다. |
| Frontend | Vue **3.5.47**, Vue Router **4.6.5**, Vite **8.4.1**, Node.js **22.20.0**(이미지), Apache ECharts **6.1.0**, Vue Flow **1.48.2**, Fetch API. 시계열, 그래프 탐색, 사설 동일 Origin 조회를 제공합니다. |
| Infrastructure | VMware, Docker Engine·Compose 플러그인, Spark Standalone, 로컬 공유 파일시스템, 별도 RTX A5000. AI 호스트 실측 Docker **29.9.2** / Compose **5.6.1**, 데이터 VM 설치 버전은 현장에서 확인합니다. |
| Testing | pytest **9.2.0**(Spark 개발 환경), Python `unittest`, Node 테스트 러너, Postman CLI, Chrome CDP. 회귀에서 HTTP 및 브라우저 종단간까지 검증합니다. |
| Version Control | 기존 main 작업 디렉터리, Conventional Commits, 승인 커밋 기반 검증·배포 아카이브. |

</details>

## 시작하기

용도에 맞는 경로를 선택합니다. 아래 로컬 데모는 기존 Event 화면을 확인하는 예제입니다. 실제 Topic 프로필은 [v0.0.3 운영 가이드](infra/ops/RELEASE_0.0.3.md)에서 설정합니다.

<details>
<summary>Docker로 합성 Event와 Mock 검색 실행하기</summary>

저장소를 Git으로 복제한 뒤 루트 디렉터리에서 아래 명령을 실행합니다. Bash와 Docker Engine 또는 Docker Desktop, Compose 플러그인이 필요합니다. 아래 데모는 이미지를 빌드할 때 공개 이미지·패키지 레지스트리를 사용합니다. 수집 API 키, 실제 수집 데이터, GPU, 모델 가중치 없이 격리된 합성 데이터를 조회할 수 있습니다. 같은 셸에서 각 블록을 실행합니다. 실행 설정의 전체 변수는 [Backend 템플릿](infra/backend/.env.example)과 [Frontend 템플릿](infra/web/.env.example)에서 확인할 수 있습니다.

```bash
mkdir -p .data
export NABI_DEMO_ROOT="$(mktemp -d "$PWD/.data/readme-demo.XXXXXX")"
export NABI_API_UID="$(id -u)" NABI_API_GID=1000
export NABI_DATA_GID="$(id -g)"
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

</details>

<details>
<summary>공식 산업표와 합성 뉴스로 Spark 종단간 검증하기</summary>

**Spark 종단간 검증.** 승인된 2020년 전국 산업표 XLSX가 로컬에 있다면 앞의 Docker 데모에서 준비한 이미지에 Spark·FAISS 이미지를 추가하고 Streaming·Pending 소비·Batch·게시·웹 조회를 합성 입력으로 재현합니다. 스크립트가 격리 데이터 경로와 Compose 프로젝트를 생성합니다. Chrome 확인과 종료 명령은 운영 가이드의 로컬 검증 절에 있습니다. [합성 종단간 실행](infra/README.md#mac-종단간-재현) · [Spark 테스트](infra/spark/README.md) · [Vue 테스트](web/README.md)

```bash
export NABI_DATA_UID="$(id -u)" NABI_DATA_GID="$(id -g)"
docker compose -f infra/spark/compose.yaml build spark-master
docker build -t nabi-search:1.14.3 infra/search
export NABI_MVP_WORKBOOK=/path/to/approved-bok-national-2020.xlsx
bash infra/spark/verify_mvp.sh
```

</details>

### 운영 배포

운영 이미지는 Linux AMD64용입니다. 기존 볼륨, 작성자 UID/GID, 체크포인트와 게시 경로를 유지합니다. 수집과 문서 추론, 검색은 운영 설정과 준비 상태에 따라 활성화됩니다. [배포·롤백](infra/ops/RELEASE_0.0.3.md) · [대기열 복구](infra/ops/README.md#실제-문서-임베딩-대기열-복구) · [GPU 설정](infra/ai/README.md)

## 데이터와 분석

- **문서와 분석 근거** — 같은 기사에 변경이 생기면 문서 ID 아래 새 리비전을 기록합니다. 기본 Catalog v1은 독립 기원 근거를 요구합니다. 후보 그룹이 확정 Topic으로 자동 승격되지는 않습니다. 기사 한 건으로 만드는 R01b는 같은 Input을 사용하는 [별도 단발 배치](infra/ops/README.md#r01b-기사-기반-topic-확인)입니다.
- **시간과 점수** — 실제 정책뉴스는 수집 시각을 기준으로 관측량을 집계합니다. 집계가 성공해도 비교 근거가 부족하면 종합 점수는 비어 있을 수 있습니다. [시간창과 점수 해석](docs/TOPIC_GOLD.md#관측량과-점수)
- **산업 근거** — 기사와 산업 설명의 의미적 관련성, 해당 기간의 언급량, 2020년 공식 거래액은 각각 다른 지표입니다. 이 값으로 수혜·피해 또는 인과를 단정하지 않습니다.

### 데이터 출처와 이용 조건

운영자가 이용 조건을 확인한 소스를 비공개 분석에 사용합니다. 현재 실제 뉴스 소스는 `policy-news`입니다. 제목·링크와 허용 메타데이터를 사용하며 기사 본문은 저장하지 않습니다. 산업 분석에는 한국은행 2020년 전국 생산자가격 통합대분류 실측표를 사용합니다.

[출처·허용 범위](docs/SOURCE_REGISTRY.md) · [정책뉴스 표본과 과거 조회 예산](docs/D01_SOURCE_READINESS.md) · [제공기관 문의](docs/POLICY_NEWS_INQUIRY.md) · [산업연관표 계약](contracts/industry/bok_2020_v1.md)

## 저장소 구조

<details>
<summary>모노레포 디렉터리별 책임</summary>

```text
collectors/   원천 어댑터, 수집 CLI와 Bronze 게시
jobs/         Spark Streaming·Batch와 대기 임베딩·서빙 게시 잡
ai/           독립 BGE-M3 추론 API와 Mock 모델
analysis/     Topic·사건 탐지, 트렌드, 산업 관계 및 FAISS 분석
api/          사용자 REST API와 Serving 스냅샷
web/          Vue 대시보드, 정적 서버 및 브라우저 검사
infra/        Compose, Dockerfile, 실행·배포 가이드
contracts/    저장 계층, 추론·검색·Backend API 계약
docs/         설계, ADR, 출처 등록부 및 검증 장부
tests/        컴포넌트 회귀와 합성 통합 시나리오
benchmarks/   FAISS 등 재현용 성능 측정
```

</details>

## 검증

저장소 루트에서 Node.js 22.12 이상 22.x와 설치된 Web 의존성을 사용합니다. Python은 컴포넌트별 실행 환경을 사용합니다. [Web 설정](web/README.md) · [Collector 테스트](collectors/README.md) · [Spark 테스트](infra/spark/README.md)

```bash
npm --prefix web test
npm --prefix web run typecheck
(cd collectors && .venv/bin/python -m pytest -q -rs tests)
```

[0.0.3 검토 기록](docs/DEVELOPMENT_STATUS.md#2026-12-12-kst--003-최종-검토와-배포-인계)에는 Python 702개와 Vue 47개 통과, 합성 기사 3건으로 확정 Topic 1개와 별도 단일 기사 Topic 3개를 만든 결과가 있습니다. [실제 운영 화면](docs/DEVELOPMENT_STATUS.md#2026-12-11-kst--r01a-수집-기사-탐색)에서는 개발자가 기사 목록을 확인했습니다. 운영 전체 페이지와 Silver 리비전 대조는 남아 있습니다.

<details>
<summary>이전 단계별 검증 결과와 성능 측정 환경</summary>

불나방의 로컬 데모는 수집부터 대시보드까지 합성 입력으로 실행할 수 있습니다. A5000 추론에는 실제 BGE-M3 CUDA 모델을 사용했으며, 아래 응답 시간과 처리량은 각각 표에 적힌 입력·환경에서 측정한 값입니다.

| 검증 | 재현 환경 및 결과 |
|---|---|
| S01 최종 수용 | `63610ca`가 기존 합성 수용 기준을 충족했습니다. Python **408개**, Vue **9개**, 집중 회귀 **165개**가 통과했고 Mac·Linux ARM64의 Active·PIT·Backfill에서 게시·복구·재사용을 재검증했습니다. [최종 수용 근거](docs/TOPIC_SERVING.md#63610ca-최종-수용-검증) |
| 기존 Event MVP HTTP·브라우저 | 이전 검증에서 Postman **5개**, Chrome **63개** 검사 통과. |
| 합성 종단간 | 새 문서와 리비전이 들어올 때 문서 수, 계보, 사건 ID를 비교합니다. 같은 입력의 반복 게시와 서비스 재시작에서 Serving 세대 재사용을 확인하는 시나리오가 포함됩니다. |
| A5000 실제 CUDA 추론 | RTX A5000, 실제 BGE-M3 CUDA 모델, 합성 입력, 루프백 요청으로 배치를 **3회** 측정했습니다. **85.05 documents/s**, 요청 지연 중앙값 **16.99 ms**, VRAM **1,375 / 24,564 MiB**입니다. |
| FAISS 정확 검색 | Mac ARM64, 1스레드, 합성 10만 벡터(1,024차원 `float32`), Top-10, 40질의에서 p50 **5.397 ms**, p95 **6.410 ms**. |
| F01 정확 검색 | Mac ARM64, 1스레드, 합성 문서 10만 건, Top-10에서 문서 검색 p50 **5.066 ms**, p95 **5.719 ms**. 현재 권리·상위 파일 검증은 별도로 계측했습니다. [F01 벤치마크](docs/TOPIC_SEARCH.md#성능-측정) |
| Backend HTTP | Linux ARM64 Docker 합성 데이터, 각 40회 순차 요청. 일반 조회 p50/p95 **1.316/2.406 ms**, Mock AI 포함 검색 **2.672/3.888 ms**. |

[테스트와 P0 장부](docs/DEVELOPMENT_STATUS.md) · [GPU 검증](infra/ai/README.md#실제-amd64-gpu-검증) · [FAISS 재현](infra/search/README.md#측정)

[A01 HTTP 수용](docs/DEVELOPMENT_STATUS.md#a01-최종-수용-판정) · [A02 화면 수용](docs/DEVELOPMENT_STATUS.md#a02-최종-독립-수용-판정)

</details>

## 한계와 로드맵

| 구분 | 상태 |
|---|---|
| **v0.0.3 · 운영 기준** | 정책뉴스와 Topic 중심입니다. 개발자 보고에서 단일 제공처 입력의 확정 Topic이 0개였던 사례가 있습니다. 실제 분석 품질, 선택 기능과 VM 재시작 후 복구를 별도로 확인합니다. [운영 기록과 한계](docs/NABI_0.0.3_REVISION.md#운영-문제와-코드-근거) |
| **v0.0.4 · Data Foundation** | GAL 하루 프로파일링을 완료했습니다. 정책뉴스 부제목, 다중 소스 Collector, GAL 한국어 필터, Silver v2와 독립 체크포인트, 산업연관표 독립 조회는 [개발 계획](docs/NABI_0.0.4_PLAN.md)입니다. GAL 운영 수집은 비활성입니다. |
| **v0.0.5 · Analysis Quality** | [제목과 부가 텍스트의 결합 임베딩 및 분석 품질 평가](docs/NABI_0.0.4_PLAN.md#v005--analysis-quality)를 검토할 예정입니다. |

## 문서

[기술 문서 목차](docs/README.md)에서 시작할 수 있습니다. 일상 작업은 기존 `main` 디렉터리에서 진행하며, 검토·커밋·원격 반영·배포를 구분합니다. [개발 지침](AGENTS.md#로컬-작업과-git)

| 더 알아보기 | 관련 문서 |
|---|---|
| 구성과 운영 | [시스템 설계](docs/02_ARCHITECTURE.md) · [운영 작업](infra/README.md#v003-자동-배치와-복구) · [의사결정](docs/DECISIONS.md) |
| 탐지와 추세 | [Topic 할당과 발견](docs/TOPIC_CLUSTERING_DESIGN.md) · [Event 탐지](docs/EVENT_DETECTION.md) · [Topic Gold](docs/TOPIC_GOLD.md) |
| 선택 기능과 게시 | [산업 매핑](docs/TOPIC_INDUSTRY.md) · [FAISS](docs/TOPIC_SEARCH.md) · [Serving](docs/TOPIC_SERVING.md) |
| API와 화면 | [Topic HTTP](docs/TOPIC_API.md) · [Event OpenAPI](contracts/api/openapi.v1.json) · [운영 상태](contracts/api/operations_status_v1.md) · [화면 검증](docs/TOPIC_DASHBOARD.md) |
| 개발 근거 | [검증 장부](docs/DEVELOPMENT_STATUS.md) · [제품 범위와 P0](docs/01_PRD.md) · [로드맵](docs/06_ROADMAP.md) · [v0.0.3 설계 이력](docs/NABI_0.0.3_PLAN.md) |

**라이선스.** 프로젝트 자체 라이선스는 아직 명시되지 않았습니다. BGE-M3는 상류 모델의 MIT 라이선스를 따르며, 외부 라이브러리와 원천 데이터에는 각 배포처의 라이선스와 이용 조건이 적용됩니다. [AI 모델 정보](infra/ai/README.md) · [데이터 이용 조건](docs/SOURCE_REGISTRY.md)
