# 불나방 (NABI)

**NABI v0.0.3 — Topic-centered Trend Intelligence**

불나방은 뉴스에서 사회적 이슈와 산업 동향을 발견하고, 의미적 관계와 관측량의 변화, 관련 산업 및 공식 공급·사용 거래를 탐색하는 개인 연구·학습 서비스입니다.

운영자가 이용 조건을 확인한 소스를 선정하고 비공개로 뉴스의 제목·링크와 분석 결과를 탐색합니다. 일반 실제 분석은 설정된 소스 범위에서 최신 리비전, 임베딩 모델과 산출물을 검증합니다. 기존 실제 Silver 대기열과 완료 벡터를 재사용할 수 있습니다. [실제 대기열 점검과 복구](infra/ops/README.md#실제-문서-임베딩-대기열-복구)

**현재 v0.0.2**의 일반 실제 모드는 `/topics`에서 확정 Topic과 후보를 따로 보여 줍니다. `/status`는 Topic과 Event 게시 상태를 각각 표시합니다. 아래 Event 데모와 화면은 기존 분석 흐름의 재현 예제입니다. [실제 모드와 배포](infra/ops/RELEASE_0.0.2.md) · [운영 기록](docs/DEVELOPMENT_STATUS.md)

**v0.0.3 설계**는 단일 기사도 적격 Topic으로 탐색할 수 있게 하고, 다중 소속·관련 Topic·단기 및 장기 트렌드를 실제 입력부터 화면까지 기능별로 연결합니다. 랭킹은 중요도, 근거는 신뢰도, 의미적 유사도는 관련성을 각각 설명합니다. 개발자는 Pipeline Explorer와 Similarity Lab에서 결과를 재현하고 평가합니다. [조사와 변경 영향](docs/NABI_0.0.3_REVISION.md) · [개발 계획](docs/NABI_0.0.3_PLAN.md)

일상 작업은 기존 `main` 디렉터리에서 진행합니다. 개발자가 미커밋 diff와 관련 웹 화면을 검토한 뒤 커밋합니다. 원격 push와 운영 배포는 각각 별도 승인 단계입니다. [개발 지침](AGENTS.md#로컬-작업과-git)

[주요 기능](#주요-기능) · [화면](#화면) · [시작하기](#시작하기) · [아키텍처](#아키텍처) · [기술 스택](#기술-스택) · [데이터와 분석](#데이터와-분석) · [검증](#검증) · [문서](#문서)

## 주요 기능

| 기능 | 불나방에서 할 수 있는 일 |
|---|---|
| Topic 탐색 | 실제 모드의 Topic 목록과 상세에서 확정 Topic의 근거를 보고, 별도 후보 목록에서 유사 문서 그룹을 살펴봅니다. |
| 사건 탐색 | 관측 중인 사건을 찾아 언제부터 얼마나 자주 언급됐는지 살펴보고, 분류에 사용한 문서를 열어봅니다. |
| 트렌드 분석 | 시계열에서 관심이 급증하거나 이어지는 구간을 확인합니다. 개별 점수와 가중치, 과거 기준선, 분석에 필요한 데이터가 부족한 이유를 함께 볼 수 있습니다. |
| 산업 관계 그래프 | 관련 산업을 중심으로 공급·사용 방향과 직접 또는 2홉 거래 경로를 탐색합니다. 간선을 선택하면 거래액과 기준연도, 산업연관표의 원본 셀을 볼 수 있습니다. |
| 의미 검색 | 관심 있는 주제를 문장으로 입력해 의미가 가까운 사건이나 문서를 찾습니다. 결과에는 코사인 유사도와 원천 근거가 표시됩니다. |
| 출처와 데이터 상태 | 자료가 어디에서 왔는지, 분석에 사용한 데이터가 언제 게시됐는지, 이용 범위 확인이나 수집 보완이 필요한 출처가 무엇인지 확인합니다. |

## 화면

아래는 기존 Event 대시보드의 실행 화면입니다. 사건 상세에서 시계열과 근거 문서를 확인할 수 있습니다. **DEMO DATA** 표시는 합성 사건·문서와 Mock 검색을 뜻합니다. 산업 그래프의 거래 관계는 한국은행 공식 산업연관표에서 가져옵니다. [Frontend 설계·검증](web/README.md)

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

<details>
<summary>Topic 대시보드와 산업 탐색</summary>

![합성 Topic 목록과 게시물 정보](docs/images/topic-list-desktop.png)

![Topic 상세의 산업 관계 전체 화면과 공식 거래 근거](docs/images/topic-industries-fullscreen.png)

Topic 화면은 합성 A01 프로필이 설정된 로컬 DEMO 빌드에서 사용할 수 있습니다. 개별 Topic의 문서 검색과 일반 검색을 오가면 새 범위에 맞춰 입력과 결과가 초기화됩니다. [실행·검증과 추가 화면](docs/TOPIC_DASHBOARD.md)

A02 갱신 후보의 두 P2 수정은 독립 회귀를 통과했습니다. 같은 게시물로 대체 제공할 때 화면이 최신 응답의 `stale`을 표시하지 않는 결함으로 수용을 보류했습니다. [최종 판정](docs/DEVELOPMENT_STATUS.md#a02-갱신-후보-최종-수용-판정)

최종 후보 `a2764d5`는 동일 게시물의 대체 제공 경고를 수정해 A02 합성 수용 기준을 모두 충족했습니다. Mac과 Linux ARM64의 합성 실행을 확인했습니다. [최종 수용 판정](docs/DEVELOPMENT_STATUS.md#a02-최종-독립-수용-판정)

</details>

## 시작하기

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

아래 다이어그램은 기존 구현의 물리 배치와 분석 경계를 설명합니다. v0.0.3의 목표 흐름은 별도 다이어그램에서 확인할 수 있습니다. [v0.0.3 목표 아키텍처](docs/02_ARCHITECTURE.md#v003-목표-아키텍처)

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
    Sources["수집 출처 또는 합성 입력"] --> Collector["Collector"]
    Collector --> Bronze["Bronze JSONL · 원천과 계보"]
    Collector --> Runs["수집 실행·완료 기록"]
    Bronze --> Stream["Spark Structured Streaming"]
    Stream --> Silver["Silver Parquet · 문서 ID와 리비전"]
    Stream --> PendingAI["임베딩 대기"]
    PendingAI --> AI["BGE-M3 추론 · 합성 검증은 Mock 또는 Fixture"]
    Scope["운영자가 선택한 분석 소스"] --> AI
    AI --> Vectors["완료 임베딩"]

    subgraph Topic["Topic 분석 · 합성 검증"]
        Input["Topic Input · 적격 최신 리비전"]
        Assign["Anchor + Centroid 코사인 할당"]
        Catalog["Topic Catalog 고정 세대"]
        Pending["미할당 Pending"]
        Discovery["Complete-link 신규 Topic 발견"]
        Publish["Batch 카탈로그 게시"]
        Gold["G01 Topic Gold · Spark Batch + trend-v1"]
        Match["I01 의미 매핑 · Centroid 후보와 문서 근거"]
        Graph["I01 공식 거래 그래프 · 1~2홉"]
        IndustryGold["Topic Industry Gold"]
        Input --> Assign
        Catalog --> Assign
        Assign -->|기존 소속| Publish
        Assign -->|미할당| Pending
        Pending --> Discovery --> Publish
        Publish -->|다음 Catalog 세대| Catalog
        Catalog --> Gold
        Input --> Gold
        Gold -->|고정 상위 세대| Match
        Catalog --> Match
        Input --> Match
        Match -->|매핑 상품 코드| Graph
        Match --> IndustryGold
        Graph --> IndustryGold
    end

    Silver --> Input
    Scope --> Input
    Vectors --> Input
    Silver --> Gold
    Runs -->|수집·처리 Coverage| Gold
    Silver -->|고정 문서 리비전| Match
    Profiles["동일 임베딩 공간의 산업 프로파일"] --> Match
    BOK["한국은행 2020년 공식 거래표"] --> Graph

    subgraph Search["F01 Topic 의미 검색"]
        SearchSnapshot["Spark 검색 스냅샷"]
        TopicIndex["Topic Centroid · FlatIP"]
        DocumentIndex["최신 적격 문서 · FlatIP"]
        Bridge["Topic–문서 소속"]
        SearchSnapshot --> TopicIndex
        SearchSnapshot --> DocumentIndex
        SearchSnapshot --> Bridge
        Bridge -->|문서 Topic 필터| DocumentIndex
    end

    subgraph Next["Topic 읽기 모델과 후속 제공"]
        S01["S01 Topic Serving · JSONL과 정확 참조"]
        A01["A01 Topic API"]
        A02["A02 Vue Topic 전환"]
        S01 --> A01
        A01 -.-> A02
    end

    Gold -->|고정 세대| SearchSnapshot
    Catalog -->|Centroid와 소속| SearchSnapshot
    Input -->|최신 리비전 벡터| SearchSnapshot
    Silver -->|정확한 리비전| SearchSnapshot
    Scope -->|고정 소스 범위| SearchSnapshot
    TopicIndex -->|동일 G01과 원본 증거| S01
    DocumentIndex -->|동일 G01과 원본 증거| S01
    IndustryGold -->|동일 G01 선택 기능| S01
    Gold -->|필수 코어| S01
    Input -->|고정 문서와 리비전| S01
    Catalog -->|고정 소속과 Event 링크| S01
    Scope -->|소스와 정확한 문서 참조| S01

    subgraph Existing["기존 Event MVP"]
        Event["Event 탐지·카탈로그"]
        EventGold["Event 트렌드 Gold"]
        EventIndustry["Event 산업 Gold"]
        Snapshot["Event·문서 검색 스냅샷"]
        Index["FAISS IndexFlatIP"]
        Serving["Event Serving"]
        API["FastAPI · Vue Event 화면"]
        Event --> EventGold
        EventGold --> EventIndustry
        Event --> EventIndustry
        Event --> Snapshot
        EventGold --> Snapshot --> Index
        EventGold --> Serving
        EventIndustry --> Serving
        Index --> Serving
        Serving --> API
    end

    Vectors --> Event
    Silver --> EventGold
    Silver --> Snapshot
    Vectors --> Snapshot
    BOK --> EventIndustry
    EventProfiles["기존 Event 산업 프로파일"] --> EventIndustry
```

Complete-link는 미할당 Pending을 대상으로 신규 Topic을 찾습니다. 기존 소속과 새 Topic은 Batch에서 합류해 다음 Catalog 세대를 형성합니다. I01 산업 분석과 F01 의미 검색은 고정 Topic Catalog·G01을 공유하는 독립 파생 경로입니다. F01의 사용자 검색 결과는 Topic 배정과 신규 발견에 영향을 주지 않습니다. 그림의 점선은 후속 개발 경로입니다.

| 단계·알고리즘 | 입력 → 출력 | 역할과 선택 이유 |
|---|---|---|
| Collector · Bronze | 출처 레코드 → 수집 ID와 계보를 담은 Bronze JSONL 및 실행 기록 | 수집 사실을 남겨 Spark 정제와 이후 재처리에서 같은 원천을 추적합니다. |
| Spark Structured Streaming · Silver | Bronze와 체크포인트 → 정제된 문서·리비전, 계보, 임베딩 대기 | 파일 증분 처리와 재시작을 지원합니다. 출처·문서 키로 재수집과 내용 변경을 구분합니다. |
| BGE-M3 · Topic Input | 선택 소스의 최신 제목 → 1,024차원 단위 벡터 → 적격 최신 문서·리비전과 벡터의 고정 세대 | 기존 다국어 모델 공간을 일관되게 사용합니다. 합성 Topic 검증은 동일 공간의 Mock 또는 Fixture 벡터를 사용합니다. |
| Anchor · Centroid · 코사인 유사도 | 문서 벡터와 고정 Catalog의 Anchor·Centroid → 하나 이상의 적격 Topic 소속 또는 Pending | 기준 문서와 소속 전체의 평균 방향을 함께 비교해 새 문서의 의미를 확인합니다. 두 기준을 모두 적용합니다. |
| Complete-link | Pending의 적격 벡터와 근거 → 신규 Topic 후보와 Batch Catalog 게시 | 후보 그룹의 모든 구성원과 응집 조건을 확인해 약한 연결 하나로 그룹이 커지는 현상을 줄입니다. |
| Spark Batch · trend-v1 | 고정 Silver·Topic Input·Catalog, 수집·처리 Coverage와 소스 범위 → Topic Gold 7개 테이블 | Spark는 조인과 시간창 집계를 실행합니다. 기존 Event 점수와 구성 요소를 공유해 Topic의 언급량과 변화를 비교합니다. |
| Centroid 후보 · 문서 근거 | 정확한 G01 세대, 고정 Catalog 전체 소속, 동일 공간의 산업 프로파일과 적격 최신 리비전 → 산업별 관련성 순위와 근거 문서 최대 1건 | Centroid로 후보를 줄인 뒤 문서로 근거를 확인합니다. 후보 점수와 문서 점수는 각각 저장합니다. |
| 방향·가중 그래프 · 1~2홉 | 확인된 매핑 상품과 한국은행 전국 2020년 생산자가격 33×33 중간거래 행렬 → 공급→사용 노드·간선·경로 | 검증된 탐색을 재사용하며 백만원 단위 거래액의 부호와 원본 셀을 보존합니다. 의미 매핑에서 선택한 상품을 기준으로 거래 경로를 찾습니다. |
| FAISS IndexFlatIP · Topic | 고정 Catalog의 적격 Centroid, 질의 벡터 → 관련 Topic ID와 상위 K 점수 | 전체 Topic의 대표 방향을 비교합니다. 1,024차원 단위 벡터의 내적을 정확 검색의 기준으로 사용합니다. |
| FAISS IndexFlatIP · 문서 | 고정 Topic Input의 적격 최신 리비전과 질의 벡터 → 문서·리비전별 상위 K 점수 | 미할당 문서도 검색합니다. 출처·Topic 소속 필터를 순위 계산 전에 적용하고 다대다 소속은 별도 연결로 관리합니다. 기존 Event·문서 검색도 독립 경로에서 같은 정확 검색을 사용합니다. |
| S01 Topic Serving | 고정 G01과 적격 I01·F01 → 검증된 JSONL 읽기 모델과 기능별 상태 | 같은 G01의 결과만 연결합니다. 산업·검색 각각의 검증에 실패해도 적격 코어는 조회할 수 있습니다. |
| FastAPI · Vue | Event Serving 또는 서버가 선택한 Topic Serving → API 응답 | Event 조회와 Topic API·대시보드를 제공합니다. v0.0.2 실제 모드의 기본 화면은 Topic입니다. |

**구현과 검증 범위.** Topic Input·Catalog, G01 Topic Gold, I01 Topic Industry Gold, F01 Topic 검색과 S01 Topic Serving까지 합성 종단간 검증을 완료했습니다. I01은 실측 한국은행 거래표와 합성 Topic·산업 프로파일을 사용합니다. A01 합성 Topic HTTP 조회·검색은 Mac과 Linux ARM64 루프백을 통과했습니다. 직전 후보 `29038c4`의 수용은 임베딩 응답 경계의 오류 계약 위반으로 보류했습니다. 갱신 후보 `4cbb2c7`은 수정 후 A01 합성 수용 기준을 충족했습니다. A02는 기존 Event 기본 홈과 병행하는 합성 Topic 목록·상세·검색 화면으로 통합됐습니다. 실제 산업 매핑·검색 품질과 AMD64 운영 수용은 별도입니다. [A01 최종 판정](docs/DEVELOPMENT_STATUS.md#a01-최종-수용-판정) · [A02 최종 판정](docs/DEVELOPMENT_STATUS.md#a02-최종-독립-수용-판정)

**세대 의존성.** I01은 Catalog·Topic Input·Silver 스냅샷·Coverage와 소스 범위가 고정된 G01과 버전·해시가 일치하는 산업 입력을 사용합니다. PIT와 Backfill은 게시 경로가 분리됩니다. F01은 같은 G01의 최신 적격 리비전과 Catalog Centroid를 고정합니다. 고정 입력과 Parquet·JSONL의 완전성을 검증한 스냅샷으로 재구축하며, 정확한 보관 조회와 활성 fallback을 별도로 제공합니다. 이전 정책 기반 게시물은 기존 권리 판정을 적용해 읽습니다. [F01 검색 계약](contracts/search/topic_faiss_v1.md) · [F01 재현과 성능](docs/TOPIC_SEARCH.md#성능-측정) · [S01 계약](contracts/serving/topic_v1.md) · [S01 재현과 성능](docs/TOPIC_SERVING.md#실측)

**S01 복구.** 정상 게시물은 재사용하고, 손상된 사본은 보존한 채 같은 논리 세대를 새 물리 게시물로 복구합니다. 기존 v1 정확 참조는 원래 사본을 가리킵니다. 새 Reader는 v1·v2를 읽으며 v2 Writer에 앞서 전환합니다. [복구 결정](docs/adr/0009-serving-physical-publications.md) · [저장 계약](contracts/serving/topic_v1.md#물리-게시물-및-포인터-v2)

**해석과 한계.** I01 점수는 Catalog의 전체 적격 소속을 설명합니다. 개별 G01 시간창은 별도의 집계 범위입니다. Centroid는 복합 주제의 소수 산업 신호를 약하게 만들 수 있습니다. 공식 거래액은 2020년의 관측 구조를 기록하며, 의미 유사도와 트렌드 점수는 독립 지표입니다. [Topic 알고리즘 설계](docs/TOPIC_CLUSTERING_DESIGN.md) · [Topic 탐지와 합성 실험](docs/TOPIC_DETECTION.md#합성-성능) · [G01 집계·세대 재현](docs/TOPIC_GOLD.md) · [I01 계약](contracts/industry/topic_mapping_v1.md) · [I01 실측](docs/TOPIC_INDUSTRY.md#확인한-합성-결과) · [그래프 출력 규모 실험](benchmarks/topic_industry.py) · [시스템 설계](docs/02_ARCHITECTURE.md)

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
| 문화체육관광부 정책브리핑 정책뉴스 | 초기 승인 표본 11건과 과거 조회의 고유 메타데이터 125건을 보관합니다. 조회 범위와 응답 건수를 확인하는 동안 추가 호출을 중단한 상태입니다. | 확인한 메타데이터 범위와 출처 표기를 적용합니다. 운영자가 선택한 정책뉴스의 최신 적격 리비전을 실제 임베딩에 사용합니다. `ApproveDate` 의미, 시간대, 수집 완전성은 확인이 필요합니다. 과거 비교 기준선이 부족한 경우는 `insufficient_baseline`으로 표시합니다. |
| 한국은행 산업연관표 (KOSIS) | 전국 2020년 실측 생산자가격 통합대분류 XLSX의 33×33 거래 블록을 사용합니다. | 출처와 기준연도, 거래 수치·의미를 보존합니다. 2020년 구조로 현재의 인과 효과를 추정하는 기능은 범위 밖입니다. |
| 후속 연도 | 한국은행 2021~2024년 연장표의 공식 공표를 확인했습니다. | 연도별 원본 구조·분류·단위를 별도 검증한 뒤 채택을 검토합니다. 실제 데이터 전환 준비의 뉴스 원천은 정책뉴스로 한정합니다. |

계정의 일일 호출 제한은 1,000회입니다. 과거 조사는 프로젝트 승인 34회 중 20회 사용·14회 잔여 상태입니다. 실제 화면 활성화는 D02 품질 평가 이후 별도 승인합니다. [D01 전환 준비](docs/D01_SOURCE_READINESS.md) · [출처 등록부](docs/SOURCE_REGISTRY.md) · [제공기관 문의 최종본](docs/POLICY_NEWS_INQUIRY.md)

AMD64 이미지 기반 Cron은 Collector, Spark 처리, FAISS를 각 런타임에서 자동 실행합니다. 일반 비공개 분석은 `scoring.sources`로 소스를 선택합니다. CUDA 서비스 인증과 외부 수집의 설정·인증·예산은 각 경계에서 확인합니다. [실제 파이프라인과 운영 검증](docs/REAL_PIPELINE_OPERATIONS.md) · [이미지 및 Compose 인계](infra/ops/README.md)

0.0.2에서 도입한 `/topics/candidates`는 실제 프로필의 유사 기사 그룹과 제목·링크를 제공합니다. 이전 정책 기반 프로필은 그 게시의 표시 범위에 따릅니다. 기존 v1 Confirmed Topic은 독립 기원 증거가 필요합니다. 데이터 실행 이미지는 `1000:1000` 기본 빌드 계정을 사용합니다. [Candidate 저장 계약](contracts/topics/candidates_v1.md) · [0.0.2 빌드와 롤백](infra/ops/RELEASE_0.0.2.md)

일반 실제 모드의 기본 화면은 `/topics`입니다. 확정 Topic과 후보를 함께 확인하고, `/status`에서 각 Serving 게시 상태와 운영 Job 기록을 볼 수 있습니다. 기존 Event 대시보드는 `/event-dashboard`에서 접근합니다. [운영 상태 계약](contracts/api/operations_status_v1.md)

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
| S01 최종 수용 | `63610ca`가 기존 합성 수용 기준을 충족했습니다. Python **408개**, Vue **9개**, 집중 회귀 **165개**가 통과했고 Mac·Linux ARM64의 Active·PIT·Backfill에서 게시·복구·재사용을 재검증했습니다. [최종 수용 근거](docs/TOPIC_SERVING.md#63610ca-최종-수용-검증) |
| 기존 Event MVP HTTP·브라우저 | 이전 검증에서 Postman **5개**, Chrome **63개** 검사 통과. |
| 합성 종단간 | 새 문서와 리비전이 들어올 때 문서 수, 계보, 사건 ID를 비교합니다. 같은 입력의 반복 게시와 서비스 재시작에서 Serving 세대 재사용을 확인하는 시나리오가 포함됩니다. |
| A5000 실제 CUDA 추론 | RTX A5000, 실제 BGE-M3 CUDA 모델, 합성 입력, 루프백 요청으로 배치를 **3회** 측정했습니다. **85.05 documents/s**, 요청 지연 중앙값 **16.99 ms**, VRAM **1,375 / 24,564 MiB**입니다. |
| FAISS 정확 검색 | Mac ARM64, 1스레드, 합성 10만 벡터(1,024차원 `float32`), Top-10, 40질의에서 p50 **5.397 ms**, p95 **6.410 ms**. |
| F01 정확 검색 | Mac ARM64, 1스레드, 합성 문서 10만 건, Top-10에서 문서 검색 p50 **5.066 ms**, p95 **5.719 ms**. 현재 권리·상위 파일 검증은 별도로 계측했습니다. [F01 벤치마크](docs/TOPIC_SEARCH.md#성능-측정) |
| Backend HTTP | Linux ARM64 Docker 합성 데이터, 각 40회 순차 요청. 일반 조회 p50/p95 **1.316/2.406 ms**, Mock AI 포함 검색 **2.672/3.888 ms**. |

[테스트와 P0 장부](docs/DEVELOPMENT_STATUS.md) · [GPU 검증](infra/ai/README.md#실제-amd64-gpu-검증) · [FAISS 재현](infra/search/README.md#측정)

## 한계와 로드맵

개발자가 보고한 실제 파이프라인에서는 수집·정제·임베딩과 Topic Serving이 작동했고, 단일 제공처 입력의 확정 Topic은 0개였습니다. 화면 수용, 실데이터 품질 및 완전한 기준선의 증거는 후속 단계에서 확인합니다. 단일 VM은 공통 장애 지점이며 운영 재시작 검증을 별도로 추적합니다. [운영 보고와 소스 대조](docs/NABI_0.0.3_REVISION.md#운영-문제와-코드-근거)

다음 단계는 D01 운영 증거 정리와 승인된 실제 기사 목록부터 시작하는 R01입니다. 각 기능의 데이터·API·화면 연결을 개발자가 검토한 뒤 다음 기능으로 진행합니다. [개발 로드맵](docs/06_ROADMAP.md)

## 문서

| 문서 | 확인할 내용 |
|---|---|
| [시스템 설계](docs/02_ARCHITECTURE.md) · [D01~D32](docs/DECISIONS.md) · [ADR](docs/adr) | 아키텍처, 의사결정과 운영 경계 |
| [개발 장부](docs/DEVELOPMENT_STATUS.md) · [제품 범위 및 P0 기준](docs/01_PRD.md) | 검증 증거, 남은 수용 조건 |
| [Collector](collectors/README.md) · [Spark](infra/spark/README.md) · [데이터 명세](docs/03_DATA_SPEC.md) | 수집, Bronze·Silver, Batch와 체크포인트 |
| [AI 서버 가이드](infra/ai/README.md) · [데이터 VM 가이드](infra/README.md) | 이미지, 사설 연결, 배포 및 복구 |
| [Backend 계약](contracts/api/backend_v1.md) · [OpenAPI](contracts/api/openapi.v1.json) · [Frontend](web/README.md) | API, 화면 상태, 브라우저 재현 |
| [Topic HTTP 계약](contracts/api/topic_v1.md) · [루프백 재현과 실측](docs/TOPIC_API.md) | A01 합성 조회, 요청·응답, A02 전달 |
| [v0.0.3 설계](docs/NABI_0.0.3_ANALYSIS_DESIGN.md) · [계약 개정안](contracts/nabi_0.0.3_evolution.md) | Topic·랭킹·시간축의 개정 방향과 구현 전 결정 |
| [종단간 검증](infra/spark/verify_mvp.sh) · [출처 등록부](docs/SOURCE_REGISTRY.md) | 합성 테스트 시나리오와 이용 조건 |

**라이선스.** 프로젝트 자체 라이선스는 아직 명시되지 않았습니다. BGE-M3는 상류 모델의 MIT 라이선스를 따르며, 외부 라이브러리와 원천 데이터에는 각 배포처의 라이선스와 이용 조건이 적용됩니다. [AI 모델 정보](infra/ai/README.md) · [데이터 이용 조건](docs/SOURCE_REGISTRY.md)
