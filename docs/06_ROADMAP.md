# 30시간 MVP, 검증 및 학습 계획

[10개 P0 수용 기준](01_PRD.md#d30-필수-완료-기준-p0)은 모두 적용한다. 아래 일정은 통합 승인 후 실출처 권한, 실제 과거 표본, 공식 산업표, VM 및 A5000 접근을 확보할 수 있다는 전제의 1인 작업 예산이다. 실제 작업 시간과 외부 접근 대기 시간을 구분해 기록한다.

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

작업을 시작할 때 목적별 브랜치를 생성한다. 의존 브랜치는 원칙적으로 선행 작업의 검증 및 승인된 병합 이후 시작한다. 아래 순서와 의존 관계는 실제 작업 범위에 맞춰 조정할 수 있다.

| 브랜치 | 작업 | 주요 선행 조건 |
|---|---|---|
| `docs/handoff-integration` | 기존 문서, D01~D32, 개발 규칙 통합 | 착수 승인 |
| `chore/dev-environment` | 기존 경로 확인, 독립 환경 구성안, Git 제외 설정 | 문서 통합 병합 |
| `feat/collector-validation` | 회귀 테스트와 실표본·반복 수집 확인 | 테스트 환경, 실제 호출 시 출처 승인 |
| `feat/spark-standalone` | Compose와 Spark Standalone | 런타임 검증 및 운영 접근 |
| `feat/ai-inference` | A5000 독립 임베딩 API | 승인된 GPU 접근·모델·환경·계약 |
| `feat/spark-streaming` | Bronze v1 → Silver 증분·체크포인트 | Bronze 호환 및 Spark 검증, GPU 계약 |
| `feat/event-detection` | 사건 카탈로그, 발견과 할당 | Silver·임베딩 계약 |
| `feat/spark-batch` | 과거 기준선과 사건 점수 | Silver·사건 데이터 |
| `feat/industry-analysis` | 산업연관표 기반 관계 | 승인된 공식 표, 사건 입력 |
| `feat/faiss-index` | 벡터·ID 매핑과 검색 | 임베딩 세대·차원 계약 |
| `feat/backend-api` | 버전이 지정된 실제 데이터 조회 | 서빙 및 인덱스 세대 계약 |
| `feat/frontend-dashboard` | Vue 대시보드와 산업 그래프 | 승인된 API 계약. 명시적 Mock 개발은 독립 가능 |
| `test/mvp-integration` | 종단간·재시작·접근 검증 | 선행 기능과 승인된 운영 환경 |

## 환경 복구와 호환성 검증

- 현재 checkout과 기존 checkout의 절대 경로, Git 루트·커밋·worktree 관계를 비교한다. 이전 가상환경의 실제 인터프리터와 패키지 및 재사용 가능성을 확인한다. 데이터 경로는 기존 설정 문서와 파일 존재 여부로 먼저 대조한다. 키 값은 표시·복사·기록하지 않고 승인된 계정과 로컬 환경 주입 절차만 확인한다.
- Collector, Spark, AI, API는 독립 환경으로 관리한다. Collector의 기존 로컬 기준은 Python 3.14이며, Spark의 Python/Java는 Spark 릴리스의 공식 호환 범위와 local/Standalone 실행 결과로 정한다. A5000은 GPU 드라이버·CUDA·PyTorch와 모델을 실제 추론으로 확인한다. FAISS/NumPy는 API 대상 아키텍처에서 같은 패키지 조합으로 검증한다. Vue·ECharts·Vue Flow는 Node 지원 범위와 빌드 결과로 선정한다.
- 호환성 후보 버전, 지원 근거, 실측 명령, 이미지 digest와 잠금 파일을 제안하고 실제 설치·신규 의존성은 승인 이후 적용한다. [PySpark 설치](https://spark.apache.org/docs/latest/api/python/getting_started/install.html) · [Spark Standalone](https://spark.apache.org/docs/latest/spark-standalone.html) · [PyTorch 설치](https://docs.pytorch.org/get-started/locally/) · [FAISS 설치](https://github.com/facebookresearch/faiss/blob/main/INSTALL.md)

### Spark 런타임 후보

- **Spark/PySpark 4.1.4, OpenJDK 17, Python 3.12.** Spark 4.1.4의 공식 지원 범위는 Java 17/21과 Python 3.10 이상이다. 기존 Collector 테스트는 Python 3.11에 추가된 `datetime.UTC`를 사용하므로 Ubuntu 24.04의 Python 3.12가 포함된 독립 Spark 개발·운영 이미지를 제안한다. 기존 Collector 자체 환경은 재사용이 확인된 Python 3.14.7을 사용한다. [Spark 4.1.4 지원 범위](https://spark.apache.org/docs/4.1.4/) · [Ubuntu Python 버전](https://ubuntu.com/developers/docs/reference/availability/python/)
- 공식 4.1.4 Java 17/Python 이미지의 AMD64·ARM64 정의를 확인했다. 이 이미지는 Jammy 기본 Python 3.10을 사용하므로 기존 Collector fixture를 함께 실행할 개발 이미지로는 Ubuntu 24.04 기반을 우선 검토한다. Spark 배포본의 서명·체크섬과 이미지 digest를 게이트에서 확인한다. 별도 PySpark 환경에는 `pyspark==4.1.4`와 검증용 pytest를 두고, 배포본에 이미 포함된 PySpark·Py4J는 같은 릴리스 조합을 사용한다. [Docker 공식 이미지 정의](https://github.com/docker-library/official-images/blob/master/library/spark) · [Spark 이미지 기반](https://github.com/apache/spark-docker/blob/master/4.1.4/scala2.13-java17-ubuntu/Dockerfile) · [PySpark 배포본](https://pypi.org/project/pyspark/4.1.4/)
- 승인된 확인 순서는 로컬 ARM64의 Spark 테스트 2개 → Linux AMD64의 동일 테스트 → Compose Standalone의 Bronze 읽기·Parquet 쓰기·재시작이다. Driver와 Executor의 Python 버전과 동일 데이터 마운트를 확인한다. Python Standalone 작업은 VM 내부 Driver 컨테이너에서 `spark-submit --deploy-mode client`로 실행하는 구성을 먼저 검증한다. API·AI는 별도 환경을 유지하고 A5000 호스트의 드라이버와 CUDA를 실측한 후 모델 환경을 선택한다. [Spark 제출 모드](https://spark.apache.org/docs/4.1.4/submitting-applications.html)

## 검증과 학습

| 시험 | 증거와 원리 |
|---|---|
| T01~T03 입력/게시 | 동일 파일·동일 문서, 잘못된 JSON·필수값·벡터, 작성 중 파일을 검증한다. staging·rename·완료 기록의 순서와 중복 제거 키를 비교한다. |
| T04~T07 처리/복구 | 두 파일과 늦은 이벤트, GPU 장애 복귀·pending, 체크포인트와 commit 사이 장애, Stream/Batch 동시 출력을 확인한다. microbatch·watermark·영속 상태를 구분한다. |
| T08~T10 분석/검색 | 작은 표본 급증과 큰 사건의 점수, 공식 산업표 방향·단위·근거, FAISS/NumPy 정확 검색과 인덱스 재생성을 비교한다. |
| T11~T14 통합/운영 | 실제 API/UI 데이터와 오류·stale, VM/컨테이너 재시작, 승인 VPN 경로와 비허용 접근 차단, 별도 Replay 경로를 확인한다. 확장 장애·복원·범용 Replay 검증은 P1에서 보강한다. |

Collector 환경 복구 뒤 `collectors/`에서 `.venv/bin/python -m pytest -q -rs tests`를 실행한다. Spark 케이스의 skip 사유를 기록하고 호환 Java·PySpark 환경의 `python -m pytest -q -rs tests/test_spark_bronze.py`로 재현한다. 승인된 Compose 구성이 생기면 `docker compose --profile mvp config --quiet`와 `docker compose --profile mvp ps`로 검증하고, 실제 사설 health·VM 재시작 전후 건수와 오프셋을 확인한다.

작업별로 동작 원리, 대안, 명령, 실측 결과, 직접 재현할 작은 표본과 한계를 남긴다. 후속 학습은 데이터 품질·사건 생명주기 → GPU/RAG → 물리 분산과 장애 → NumPy/MLlib/FAISS 비교 → 모니터링·저장 고도화 → 필요시 모델 훈련 및 예측 연구 순으로 진행한다. `benchmarks/`에는 버전, 하드웨어, 표본 출처, 모델과 전처리, 반복 조건, 결과·한계를 기록한다. 처리량·지연, 클러스터 shuffle, 검색 Recall@K와 사건 분류 정밀도·재현율을 측정하고 MLflow는 실험 관리 필요성이 확인되면 검토한다.
