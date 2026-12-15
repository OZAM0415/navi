# 개발 로드맵과 수용 계획

운영 릴리스는 v0.0.3이다. DF01 원천 프로파일링과 DF02 설계·문서화·검토·승인은 **Completed**, DF03 정책뉴스 부제목은 **In Review**(합성 검증, 실제·운영 미확인), DF04~DF08은 **Planned**다. [v0.0.4 Data Foundation](NABI_0.0.4_PLAN.md)에서 DF01~DF08의 진행 상태와 v0.0.5 Analysis Quality 검토 범위를 관리한다. v0.0.4의 구현·배포와 아래의 기존 수용 이력은 별도로 관리한다.

[10개 P0 수용 기준](01_PRD.md#d30-필수-완료-기준-p0)은 기존 릴리스 이력에 적용한다. v0.0.3은 D01 운영 자료 정리와 R01의 승인된 실제 기사 화면부터 개발한다. [단계별 v0.0.3 계획](NABI_0.0.3_PLAN.md)

일상 작업은 기존 `main` 디렉터리에서 작은 단위로 진행한다. 단위·회귀 테스트와 관련 화면 검증을 기록하고, 개발자가 diff와 결과를 확인한 뒤 커밋한다. 대규모 변경 또는 독립 실험의 격리는 개발자가 결정한다. [로컬 작업 규칙](../AGENTS.md#로컬-작업과-git)

## v0.0.3 마일스톤

기존 24개 마일스톤의 **18/24 구현 및 합성 수용 통합**을 당시 기준의 기록으로 보존한다. H01~H12, G01, I01, F01, S01, A01, A02가 해당한다. D01·D02와 O01~O04는 남은 실제 증거 또는 품질·운영 수용 조건을 추적한다. 기존 자동화와 v0.0.2 기능 통합에는 별도의 개발 근거가 있다. R01~R05는 개정 범위이며 기존 기록의 분모 또는 판정을 소급 변경할 근거로 사용하지 않는다. [개발 이력](DEVELOPMENT_STATUS.md) · [현행 기준 정리](NABI_0.0.3_REVISION.md#기존-마일스톤)

| ID | 개정 범위 | 첫 화면 수용 증거 |
|---|---|---|
| R01 | Topic Detection Revision | 기존 S01에서 실제 적격 기사 전체를 페이지로 조회하고, 단일 기사 Topic·N:M 소속·관련 Topic과 전이 근거를 확인 |
| R02 | Trend Ranking Revision | 1시간부터 장기까지의 조회, 단일 기사·단일 출처를 포함한 순위, 실제 해상도와 결측 사유 |
| R03 | Analysis Integration Revision | 독립된 두 경로에서 실제 Topic의 산업 적격성·공식 거래 근거, 문서·Topic 검색 및 세대 일치 확인 |
| R04 | API and Web Integration | 앞 단계 화면을 Topic 중심 메뉴로 연결, 독립 상태와 Event 진입 검증 |
| R05 | Data and Operations Revision | 공식 자료 업로드에서 게시까지 추적, 운영 오류 진단, 권리 설정과 Explorer 정리 |

권장 수용 순서는 **D01 증거 정리 → R01 → R02 → R03 → R04 → D02 품질 수용 → R05 → O01 → O02 → O03 → O04**다. D02의 라벨 정의와 평가 표본 수집, Explorer·Similarity Lab의 기능 일부는 R01부터 시작한다. R03의 I01과 F01은 정확한 G01을 각각 참조한다. 산업 입력 확인이 남아 있어도 F01의 자체 조건을 충족하면 먼저 진행할 수 있다. I01에 필요한 공식 산업 입력이 부족하면 R05의 파일 검증만 앞당기는 대안을 검토한다. 선행 조건·검증 단위·롤백은 [상세 계획](NABI_0.0.3_PLAN.md)에 있다.

## 초기 Event MVP 일정

아래 일정은 초기 Event MVP의 1인 작업 예산이다. 실제 작업 시간과 외부 접근 대기 시간을 구분해 기록한다.

| 누적 시간 | 작업과 의존성 | 수용 증거 |
|---|---|---|
| 0–2h | 계약 합의, VM/Compose 최소 구성, 출처·산업표·GPU 접근 확인 | P0-01 VM 서비스 상태와 health, 출처 실표본·장비 접근 상태 |
| 2–5h | Collector 회귀 검증, 승인된 정책뉴스 표본·과거 구간으로 Bronze 게시 | P0-02 실제 출처와 Bronze, 동일 ID 재실행 결과 |
| 5–8h | A5000 추론 환경과 배치 임베딩 API | P0-05 중 GPU 추론 기록, 모델 리비전·차원·타임아웃 |
| 8–13h | Streaming, Silver, 임베딩/사건 할당, 체크포인트·pending | P0-03·05 두 차례 증분 게시, 벡터와 안정적 사건 ID |
| 13–17.5h | Batch 기준선, 신규 사건, 공식 산업표, 점수와 FAISS | P0-04·06·07 실제 기준선·1~2홉 근거, 점수 구성, 검색 ID 일치 |
| 17.5–20h | 세대 단위 FastAPI 조회·검색 | P0-08 실제 Gold/인덱스와 API 응답 대조 |
| 20–23h | Vue 목록·상세·시계열·산업 그래프·검색 | P0-09 실제 사건과 UI의 값·근거 대조 |
| 23–25h | 통합·VM/컨테이너 재시작 | P0-10 영속 데이터와 체크포인트, 중복·누락 검사 |
| 25–26h | 직접 재현과 문서·증거 기록 | P0별 명령, 결과, 남은 제약과 실제 소요 시간 |
| 26–30h | 장애 대응 예비 | 예비 시간 사용 이유와 영향을 받는 P0 보고 |

0~25시간에 학습 실습 2시간을 포함한다. 실출처 → Bronze → Streaming/GPU → Silver → Batch/FAISS → API → Vue → 재시작이 선행 경로다. 2시간 지점에 출처 권리·과거 표본·산업표·VM 경로를, 8시간 지점에 실제 GPU 추론을 확인한다. 접근이 막힌 동안 독립 작업은 승인된 경로에서 진행한다. Mock은 개발에 활용하고 실제 수용 결과에서 구분한다. 시간이 부족하면 RAG·상세 운영·범용 Replay 등을 P1에, 물리 분산·비교 실험·훈련을 P2에 둔다. P0 축소는 미충족 근거와 대안을 제시해 개발자 승인을 받는다.

## 초기 작업 브랜치

아래 표는 초기 Event MVP에서 사용한 목적별 브랜치 계획의 기록이다. v0.0.3부터는 위의 로컬 작업 규칙을 적용한다.

| 브랜치 | 작업 | 주요 선행 조건 |
|---|---|---|
| `docs/handoff-integration` | 기존 문서, D01~D32, 개발 규칙 통합 | 착수 승인 |
| `chore/dev-environment` | 기존 경로 확인, 독립 환경 구성안, Git 제외 설정 | 문서 통합 병합 |
| `feat/collector-validation` | 회귀 테스트와 실표본·반복 수집 확인 | 테스트 환경, 실제 호출 시 출처 승인 |
| `feat/policy-news-history` | 예산이 정해진 과거 정책뉴스 조회와 완전성·권리 확인 | 승인된 공개 API 계정과 호출 범위 |
| `feat/spark-standalone` | Compose와 Spark Standalone | 런타임 검증 및 운영 접근 |
| `feat/ai-inference` | Mac에서 내부 임베딩 API·Pending 구현, Ubuntu에서 개발자가 A5000 검증 | Silver 병합·계약, GPU 검증 단계의 승인된 환경·모델 |
| `feat/spark-streaming` | Bronze v1 → Silver 증분·체크포인트 | Bronze 호환 및 Spark 검증, GPU 계약 |
| `feat/event-detection` | 사건 카탈로그, 발견과 할당 | Silver·임베딩 계약 |
| `feat/spark-batch` | 과거 기준선과 사건 점수 | Silver·사건 데이터 |
| `feat/industry-analysis` | 산업연관표 기반 관계 | 승인된 공식 표, 사건 입력 |
| `feat/event-industry-mapping` | 사건과 공식 상품분류의 관련성, 산업 Gold | 공식 거래 표, 사건 카탈로그와 추세 Gold |
| `feat/faiss-index` | 벡터·ID 매핑과 검색 | 임베딩·Gold 세대 계약과 승인된 FAISS 의존성 |
| `feat/backend-api` | 버전이 지정된 실제 데이터 조회 | 서빙 및 인덱스 세대 계약 |
| `feat/frontend-dashboard` | Vue 대시보드와 산업 그래프 | 승인된 API 계약. 명시적 Mock 개발은 독립 가능 |
| `test/mvp-integration` | 종단간·재시작·접근 검증 | 선행 기능과 승인된 운영 환경 |

## 환경 복구와 호환성 검증

- 현재 checkout과 기존 checkout의 절대 경로, Git 루트·커밋·worktree 관계를 비교한다. 이전 가상환경의 실제 인터프리터와 패키지 및 재사용 가능성을 확인한다. 데이터 경로는 기존 설정 문서와 파일 존재 여부로 먼저 대조한다. 키 값은 표시·복사·기록하지 않고 승인된 계정과 로컬 환경 주입 절차만 확인한다.
- Collector, Spark, AI, API는 독립 환경으로 관리한다. Collector의 기존 로컬 기준은 Python 3.14이며, Spark의 Python/Java는 Spark 릴리스의 공식 호환 범위와 local/Standalone 실행 결과로 정한다. A5000은 GPU 드라이버·CUDA·PyTorch와 모델을 실제 추론으로 확인한다. FAISS/NumPy는 API 대상 아키텍처에서 같은 패키지 조합으로 검증한다. Vue·ECharts·Vue Flow는 Node 지원 범위와 빌드 결과로 선정한다.
- 호환성 후보 버전, 지원 근거, 실측 명령, 이미지 digest와 잠금 파일을 제안하고 실제 설치·신규 의존성은 승인 이후 적용한다. [PySpark 설치](https://spark.apache.org/docs/latest/api/python/getting_started/install.html) · [Spark Standalone](https://spark.apache.org/docs/latest/spark-standalone.html) · [PyTorch 설치](https://docs.pytorch.org/get-started/locally/) · [FAISS 설치](https://github.com/facebookresearch/faiss/blob/main/INSTALL.md)

### Spark 런타임 기준

- **Spark/PySpark 4.1.4, OpenJDK 17.0.21.1, Spark Python 3.12.16, Collector Python 3.14.7**을 개발 기준으로 승인했다. macOS ARM64는 Temurin JDK, Linux ARM64 Docker는 Debian OpenJDK를 사용해 검증했다. Docker 이미지 빌드, 고정 의존성과 재현 명령은 [Spark 환경 문서](../infra/spark/README.md)에 기록한다. 기존 Collector 테스트에서 사용하는 `datetime.UTC`는 Python 3.11 이상에서 사용할 수 있다. [Spark 4.1.4 지원 범위](https://spark.apache.org/docs/4.1.4/)
- Compose의 Driver와 Executor는 같은 Python 버전과 공유 데이터 마운트를 사용한다. Python Standalone은 VM 내부 Driver에서 `spark-submit --deploy-mode client`로 제출한다. macOS ARM64 및 Linux ARM64 Docker 결과와 Windows VMware Linux AMD64 운영 검증을 구분한다. API·AI 환경은 독립 관리하며 A5000 환경은 GPU 드라이버와 CUDA를 실측해 확정한다. [Spark 제출 모드](https://spark.apache.org/docs/4.1.4/submitting-applications.html)

## 검증과 학습

| 시험 | 증거와 원리 |
|---|---|
| T01~T03 입력/게시 | 동일 파일·동일 문서, 잘못된 JSON·필수값·벡터, 작성 중 파일을 검증한다. staging·rename·완료 기록의 순서와 중복 제거 키를 비교한다. |
| T04~T07 처리/복구 | 두 파일과 늦은 이벤트, GPU 장애 복귀·pending, 체크포인트와 commit 사이 장애, Stream/Batch 동시 출력을 확인한다. microbatch·watermark·영속 상태를 구분한다. |
| T08~T10 분석/검색 | 작은 표본 급증과 큰 사건의 점수, 공식 산업표 방향·단위·근거, FAISS/NumPy 정확 검색과 인덱스 재생성을 비교한다. |
| T11~T14 통합/운영 | 실제 API/UI 데이터와 오류·stale, VM/컨테이너 재시작, 승인 VPN 경로와 비허용 접근 차단, 별도 Replay 경로를 확인한다. 확장 장애·복원·범용 Replay 검증은 P1에서 보강한다. |

Collector 환경 복구 뒤 `collectors/`에서 `.venv/bin/python -m pytest -q -rs tests`를 실행한다. Spark 케이스의 skip 사유를 기록하고 호환 Java·PySpark 환경의 `python -m pytest -q -rs tests/test_spark_bronze.py`로 재현한다. 승인된 Compose 구성이 생기면 `docker compose --profile mvp config --quiet`와 `docker compose --profile mvp ps`로 검증하고, 실제 사설 health·VM 재시작 전후 건수와 오프셋을 확인한다.

작업별로 동작 원리, 대안, 명령, 실측 결과, 직접 재현할 작은 표본과 한계를 남긴다. 후속 학습은 데이터 품질·사건 생명주기 → GPU/RAG → 물리 분산과 장애 → NumPy/MLlib/FAISS 비교 → 모니터링·저장 고도화 → 필요시 모델 훈련 및 예측 연구 순으로 진행한다. `benchmarks/`에는 버전, 하드웨어, 표본 출처, 모델과 전처리, 반복 조건, 결과·한계를 기록한다. 처리량·지연, 클러스터 shuffle, 검색 Recall@K와 사건 분류 정밀도·재현율을 측정하고 MLflow는 실험 관리 필요성이 확인되면 검토한다.

## 실제 운영 전환 후속 순서

아래 순서는 v0.0.2까지의 선행 계획과 검증 이력이다. 이후 단계에는 위의 v0.0.3 수용 순서를 적용한다.

1. [출처 권리, 수집 Coverage와 Topic 입력 v1](RIGHTS_INPUT_V1.md)을 합성 입력으로 구현하고 검증한다. 실제 출처 범위와 운영 반영은 별도로 승인한다.
2. [Topic Catalog·탐지](TOPIC_DETECTION.md)의 고정 세대 코사인 할당과 Batch Complete-link 신규 발견을 합성 Standalone에서 검증했다. [Topic Gold](TOPIC_GOLD.md)에서 합성 집계·권리·세대 게시를 검증한다. [Topic 산업 매핑 I01](TOPIC_INDUSTRY.md)은 고정 G01 기반 의미 매핑·공식 거래 경로·세대 게시를 합성 입력으로 검증한다. [F01 Topic FAISS](TOPIC_SEARCH.md)는 정확한 상위 세대와 검색 권리를 검증하는 두 인덱스와 보관 조회를 합성으로 검증했다. [S01 Serving](TOPIC_SERVING.md)은 하나의 G01, 선택 산업·검색 및 현재 권리의 합성 조회를 검증했다. [A01 Topic API](TOPIC_API.md)는 7개 합성 HTTP 경로를 구현했다. 직전 후보 `29038c4`는 [검색 오류 계약 위반](DEVELOPMENT_STATUS.md#a01-최종-수용-검토)으로 보류했다. 갱신 후보 `4cbb2c7`은 수정 후 [합성 수용 기준](DEVELOPMENT_STATUS.md#a01-최종-수용-판정)을 충족했다. [A02 Topic 화면](TOPIC_DASHBOARD.md)은 A01의 활성 합성 프로필을 읽으며 기존 Event 기본 화면과 병행한다. 향후 메인 화면 전환에는 별도 품질 승인이 필요하다. [기술 선정](TOPIC_CLUSTERING_DESIGN.md) · [영역별 구현 및 롤백](TOPIC_IMPLEMENTATION_PLAN.md)
3. 실제 데이터 처리 안정화 후 현행 CLI와 Compose를 기반으로 자동화를 구현한다. 작업 순서·재시도·재부팅·세대 갱신을 [운영 자동화 수용 기준](01_PRD.md#운영-자동화-수용-기준)으로 검증한다.
4. 권한 수정과 실제 데이터 기능을 통합 릴리스로 승인받아 개발자가 AMD64 운영 VM에서 검증한다. 기존 CUDA 결과, Silver, 체크포인트와 카탈로그를 보존한다.
