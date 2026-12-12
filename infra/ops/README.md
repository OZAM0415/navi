# 레지스트리 이미지와 Cron 배포 인계

데이터 서버는 `compose.yaml`, A5000 서버는 `compose.gpu.yaml`을 사용한다. 두 파일 모두 `image`를 참조한다. 서비스 코드와 기본 실행 설정은 이미지에 들어 있고, 호스트는 배포 설정과 기존 영속 데이터를 연결한다. 기존 개발용 Compose는 소스 bind mount를 사용하는 별도 실행 방법이다. [개발용 Spark Compose](../spark/compose.yaml) · [독립 Job 계약](../../contracts/operations/job_execution_v1.md)

이 문서의 이미지·컨테이너·운영 검증은 사용자가 승인된 배포 환경에서 진행한다. 개발 환경에서는 합성 설정으로 Compose 해석, Cron 실행 래퍼의 마운트 및 종료 처리를 확인했다. 실제 이미지 빌드, 레지스트리 접속, 운영 컨테이너, A5000 추론은 이미지 및 운영 수용 단계에 남아 있다.

## 이미지 빌드 정보

모든 빌드의 컨텍스트는 승인된 커밋을 체크아웃한 저장소 루트 `.`이고 운영 플랫폼은 `linux/amd64`다. 커밋마다 새 불변 릴리스 태그를 만들어 같은 릴리스의 서비스끼리 조합한다. Cron은 별도 데이터 엔진이나 Docker 제어 서비스가 필요하지 않다. Collector, Driver, F01 인덱서가 각 런타임에서 Cron과 공통 Job 실행기를 사용한다.

| 서비스 | Dockerfile · Target | 인자 · 이미지 변수 | 실행 위치 및 런타임 |
| --- | --- | --- | --- |
| Collector + Cron | `infra/ops/Dockerfile` · `collector` | `NABI_DATA_UID`, `NABI_DATA_GID` · `NABI_COLLECTOR_IMAGE` | AMD64 데이터 서버 / Python 3.14.7, Collector 자체 코드와 표준 라이브러리 |
| Spark Master·Worker·Driver + Driver Cron | `infra/ops/Dockerfile` · `spark` | 같은 UID/GID · `NABI_SPARK_IMAGE` | AMD64 데이터 서버 / Python 3.12.16, Java 17, Spark 4.1.4. CPU FAISS는 S01이 F01 물리 벡터를 검증하는 데 쓰인다. |
| F01 빌더 + Cron | `infra/ops/Dockerfile` · `search` | 같은 UID/GID · `NABI_SEARCH_IMAGE` | AMD64 데이터 서버 / Python 3.12.16, FAISS CPU. Spark 애플리케이션 없이 인덱스를 구축한다. |
| FastAPI | `infra/backend/Dockerfile` | 같은 UID/GID · `NABI_BACKEND_IMAGE` | AMD64 데이터 서버 / Python 3.12.16, FastAPI, CPU FAISS. PySpark 설치가 필요하지 않다. |
| Vue | `infra/web/Dockerfile` · 최종 Stage | `VITE_ALLOW_DEMO=false` · `NABI_WEB_IMAGE` | AMD64 데이터 서버 / Node.js 22, 승인된 API 스키마에서 생성한 정적 자산 |
| CUDA AI | `infra/ai/Dockerfile.gpu` | `NABI_AI_GPU_IMAGE` | 별도 Ubuntu AMD64 A5000 서버 / Python 3.12.16, CUDA 12.8, 고정 BGE-M3 모델 공간 |

0.0.2에서는 Collector·Spark·F01·Backend·Web을 교체하고 기존 CUDA AI 0.0.1을 재사용한다. 네 데이터 접근 이미지는 빌드와 실행의 UID/GID를 동일하게 설정한다. 빌드 기본은 `1000:1000`이며 이미지에 `nabi` 사용자 및 그룹을 등록한다. 시작 시 실제 실행 ID와 설정값이 이미지에 등록된 ID와 일치하는지 확인한 뒤에만 볼륨과 서비스에 접근한다. `HOME`, Python 임시 경로, Java 사용자 홈과 임시 경로는 쓰기 가능한 `/tmp`다. 새 빌드의 컨텍스트에는 실제 데이터, 한국은행 XLSX, 체크포인트, 개인 환경 파일과 GPU 캐시를 넣지 않는다. [0.0.2 릴리스 명령과 롤백](RELEASE_0.0.2.md) · [Dockerfile 허용 목록](Dockerfile.dockerignore) · [기존 GPU 이미지 가이드](../ai/README.md)

Cron 구현은 비특권 계정으로 포그라운드에서 동작하고, 컨테이너의 환경과 로그 스트림을 그대로 전달하는 Supercronic v0.2.51을 사용한다. AMD64와 ARM64용 바이너리의 SHA-256을 고정하며 배포 파일은 AMD64로 제한한다. 배포 서버에 새 데몬을 설치할 필요가 없다. [공식 릴리스 파일과 해시](https://github.com/aptible/supercronic/releases/expanded_assets/v0.2.51)

## 설정과 데이터 경로

| 설정 | 적용 위치 | 연결 내용 |
| --- | --- | --- |
| [data.env.example](data.env.example) | 데이터 서버 Compose의 `--env-file` | 현재 프로젝트 이름, 완전한 이미지 참조, 작성자 UID/GID, 기존 호스트 영속 경로 |
| [operations.example.json](operations.example.json) | `NABI_OPERATIONS_CONFIG_FILE`의 승인된 JSON | 컨테이너의 고정 경로. Collector·Spark Driver·F01에 `/run/nabi/operations.json`으로 읽기 전용 연결 |
| [space.example.json](space.example.json) · [topic-scoring.example.json](topic-scoring.example.json) | JSON의 `space`·`scoring` | 실제 CUDA 모델 공간과 수집 시각 관측 조건 |
| [Collector 환경](collector.env.example) · [파이프라인 환경](pipeline.env.example) · [Backend 환경](backend.env.example) | 각 서비스에서 읽는 별도 `env_file` | 승인한 기능의 환경과 자격 증명. 서버의 비공개 파일에만 작성하고 파일 권한을 제한한다. |
| [gpu.env.example](gpu.env.example) · [AI 환경](ai.env.example) | GPU 서버 Compose의 `--env-file`과 서비스 환경 | 기존 프로젝트 이름과 GPU 이미지, 사설 바인딩, 기존 모델 볼륨의 정확한 이름, 별도 기능별 토큰 |

데이터 서버의 `NABI_SPARK_DATA_DIR`에는 **기존 `/data` 아래 승인된 절대 경로**를 지정한다. 호스트에서 `findmnt --mountpoint /data`로 마운트 UUID와 파일시스템을 확인한다. 그 경로에 승인된 볼륨 식별자를 담은 `.nabi-volume-id`를 준비하고 `NABI_DATA_VOLUME_ID`에 같은 값을 지정한다. 작성자 컨테이너는 정확한 `/nabi/data` 마운트와 식별자가 유효한 경우에만 작업을 시작한다. Docker와 containerd의 `RequiresMountsFor=/data`도 유지한다. [VM 영속 마운트 가이드](../README.md#데이터-vmdk-초기화와-영속-마운트)

기존 Bronze v1, Silver, Spark 체크포인트는 배포 전 `_stream.json`과 `_silver_target`을 대조해 경로를 맞춘다. 구분된 기존 Bronze 루트가 있다면 `collections`에 해당하는 컨테이너 경로를 넣는다. 모델·임베딩·카탈로그·Gold·I01·F01·Serving과 실행 상태의 설정은 업무 승인 범위와 맞춘다. 새 실제 파생물은 별도의 `workspace` 경로 아래에 게시한다. 운영을 옮길 때 기존 권리 및 원장, 한국은행 2020년 공식 원본과 실측 정규화 증거를 그대로 보존한다. 다른 경로에 기록한 체크포인트나 저장 세대를 직접 고쳐 호환성을 만들지 않는다. [D01 전환 준비](../../docs/D01_SOURCE_READINESS.md) · [S01 저장 계약](../../contracts/serving/topic_v1.md)

Backend의 접근은 읽기 전용이다. 기존 Event Serving·인덱스 경로를 쓸 때는 `NABI_SERVING_DATA`, `NABI_SEARCH_DATA`를 선택한다. 실제 Topic 파일은 기존 비공개 작성자 권한을 사용하므로 Backend도 같은 데이터 UID/GID로 읽고, Spark와 같은 절대 경로에서 무결성을 확인한다. 실제 화면은 유효한 `/nabi/data/topic-profile.json`을 대상으로 `NABI_API_TOPIC_REAL_ROOT=/nabi/data`, `NABI_WEB_TOPIC_DATASET=real`을 설정한 경우 선택한다. 기본 화면과 Mock 정책은 기존 동작을 사용한다. 실제 질의 추론은 별도 승인된 질의 자격 증명과 서버·화면 설정이 필요하다. [Topic HTTP 계약](../../contracts/api/topic_v1.md)

같은 실제 프로필 설정에서 Candidate는 별도 `/nabi/data/topic-candidate-profile.json`을 사용한다. Spark Driver의 `topic_candidates` Job이 기존 Topic Input을 사용할 수 있을 때 이를 원자적으로 게시한다. 운영 JSON의 `candidate_similarity_threshold`는 생략 시 0.60이다. 기존 `discovery_min` 및 Confirmed Topic의 독립 표본 기준과 별개다. [Candidate 저장 계약](../../contracts/topics/candidates_v1.md)

일반 실제 Web 모드의 홈은 `/topics`다. `/status`는 `GET /api/v1/operations/status`에서 실제 운영 상태를 읽는다. Backend에는 같은 운영 JSON을 `NABI_API_OPERATIONS_CONFIG=/run/nabi/operations.json`으로 읽기 전용 연결한다. 기존 데이터 원장의 실경로는 JSON의 `state_root`를 사용하며, 화면은 경로 대신 표준 상태와 증거를 반환받는다. 같은 `NABI_CRON_COLLECT_SCHEDULE`을 전달해 화면에서 UTC 수집 주기를 표시한다. 기존 `/ready`는 Event 준비 상태다. [상태 계약](../../contracts/api/operations_status_v1.md)

GPU 서버의 `NABI_AI_MODEL_VOLUME`은 이미 사용 중인 Named Volume의 정확한 이름이다. 외부 볼륨으로 참조하므로 신규 캐시를 생성하지 않는다. CUDA 컨테이너의 `/models`와 `HF_HUB_OFFLINE=1`을 유지한다. `NABI_AI_BIND_IP`는 검증 중 루프백을 사용하고 서버 간 연동 때는 개발자가 승인한 사설 LAN 또는 WireGuard 주소를 넣는다. 각 기능은 서비스 인증과 GPU 준비 상태를 확인한 뒤 활성화한다. 운영자는 문서·산업 프로파일·질의의 이용 범위를 설정 단계에서 확인한다. [A5000 실행](../ai/README.md)

## 기동과 복구

```mermaid
flowchart LR
  Mount["영속 마운트와 볼륨 ID 확인"] --> Collector["Collector Cron"]
  Mount --> Master["Spark Master"]
  Master --> Worker["Worker 등록"]
  Mount --> Driver["Spark Driver Cron"]
  Worker -. "Spark Job의 준비 조건" .-> Driver
  Mount --> Index["F01 Cron"]
  Driver --> Artifacts["검증한 G01·I01·S01"]
  Driver --> Snapshot["F01 Spark 스냅샷"]
  Snapshot --> Index
  Index --> Artifacts
  GPU["A5000 준비 및 승인 확인"] -. "문서·프로파일 추론에 한함" .-> Driver
  Artifacts --> Backend["FastAPI 읽기 전용"]
  Backend --> Vue["Vue"]
```

| 구성 | 확인 |
| --- | --- |
| Collector·Spark Driver·F01 | 시작 직후 지정 Lane을 한 번 확인하고 UTC Cron으로 반복한다. 기본 수집 30분, 처리 확인 10분, 인덱스 확인 10분이다. 각 스케줄은 `NABI_CRON_COLLECT_SCHEDULE`, `NABI_CRON_PROCESS_SCHEDULE`, `NABI_CRON_INDEX_SCHEDULE`에 표준 5필드 식으로 설정한다. Cron JSON 로그의 다음 예정 시각과 Job 원장의 재시도 가능 시각을 각각 확인한다. |
| Spark | Master RPC `7077`은 Compose 내부 이름을 사용한다. Master UI 기본 `127.0.0.1:18088`, Worker 등록과 Master `/json/`을 확인한다. 잔존 작업이 있는 경우 재제출 대신 대기한다. Master 복구 메타데이터는 `/nabi/data/spark-master-recovery`, Worker 작업은 `/nabi/data/worker`에 둔다. |
| API·Vue | 호스트 기본 루프백 포트는 FastAPI 18092→8000, Vue 18093→8080이다. `/health`·`/healthz`와 데이터의 실제 Topic 응답을 각각 확인한다. Vue는 내부 `http://backend:8000`으로 전달한다. |
| GPU | 기본 18091→8000. `/ready`로 CUDA 모델 공간이 준비됐는지 확인한다. 연결·추론 준비 지연이 수집과 Silver를 막지 않는다. |
| 종료·재기동 | Compose init의 종료 신호 시각을 기준으로 Cron은 30초 마감을 계산하고, 실행기와 자식 그룹에는 24초 마감을 전달한다. Compose 유예 시간은 45초다. Cron이 실행한 설정 검사도 같은 30초 예산에서 종료 신호, 대기, 필요 시 강제 종료의 대상이 된다. 래퍼는 소유한 세션의 살아 있는 구성원을 확인하고, Linux에서는 pidfd로 소속을 재검증한 프로세스에만 신호를 보낸다. 작업 그룹 리더를 이미 회수했거나 실행기가 멈춰도 소유 세션의 자식을 정리할 수 있다. 정상 정리가 확인되면 Cron은 `0`을 반환하며, 실제 실행이 중단된 Job의 원장은 `interrupted / 143`을 기록한다. 제한 초과나 강제 종료는 `124`를 반환한다. 다음 기동은 같은 실행 ID의 원장과 산출물을 대조한다. `restart: unless-stopped`을 적용하며 Health Check는 스케줄러 리더의 생존을 확인한다. |

유지보수 점검은 동일 설정과 영속 Job 잠금을 사용한다. 아래 예에서 `data_compose`는 사용자가 선택한 기존 프로젝트, 설정 파일, Compose 파일을 보유한 Bash 배열이다. `entrypoint.py exec`는 명령을 실행하기 전에 `/nabi/data` 마운트와 볼륨 식별자를 검증한다.

```bash
"${data_compose[@]}" exec -T spark-driver python -B /opt/nabi/infra/ops/entrypoint.py \
  exec python -B -m jobs.operations_runner \
  --config /run/nabi/operations.json status
"${data_compose[@]}" exec -T spark-driver python -B /opt/nabi/infra/ops/entrypoint.py \
  exec python -B -m jobs.operations_runner \
  --config /run/nabi/operations.json process --job silver
```

제공 단계의 상태는 Job 로그, 실행 원장, Spark UI, Backend 응답 및 GPU `/ready`로 대조한다. `operations.example.json`은 실제 수집 권한, 문서 추론과 검색을 기본적으로 활성화하지 않는다. 추가 수집은 별도로 승인된 허용 입력과 기존 원장을 제어 설정에 연결하는 작업이 필요하다. [수집 증거 및 중단 상태](../../docs/D01_SOURCE_READINESS.md)

## 실제 문서 임베딩 대기열 복구

0.0.3의 새 적용과 운영 롤백에는 단계별 절차를 사용한다. [0.0.3 이미지·배포·검증 가이드](RELEASE_0.0.3.md)

`blocked_source_rights`는 과거 Silver와 소비자 상태 파일에서 읽는 호환 표식이다. 현재 실행은 `legacy_queue_count`, 신규 저장(`embedded`)과 완료 벡터 재사용(`already_embedded`)을 각각 기록한다. 기존의 `already_final`에는 영구 실패도 포함됐으므로 운영 점검에는 세부 건수를 사용한다. [운영 증표와 상태 해석](../../docs/REAL_PIPELINE_OPERATIONS.md#실제-문서-대기열과-완료-증표)

적용 전 기존 Compose, `data.env`, 운영 JSON, 활성 S01의 논리·물리 ID, 이미지 참조와 `topic-profile.json`, `topic-candidate-profile.json`을 별도로 보관한다. 기존 권리 파일은 이전 프로필 조회와 롤백용으로 원래 경로에 보관한다. 데이터 UID/GID, `/nabi/data` 마운트, 체크포인트, `workspace`, 볼륨 ID와 임베딩 저장 위치를 유지한다. 새 파생물은 `workspace/source-scope-v1`에 만든다.

운영자는 이용 조건을 확인한 `policy-news`를 기존 `scoring.sources`에 설정한다. 신규 수집은 기존 `collection_approval`과 호출 제한을 적용한다. 일반 분석의 운영 JSON은 `rights`를 생략한다. 이전 운영 JSON의 같은 키가 남아도 새 실행은 사용하지 않는다. `ai_origin`과 Driver의 `NABI_AI_REAL_DOCUMENT_TOKEN`을 기존 사설 GPU 연결에 맞춘다. 기존 GPU 이미지에서는 `NABI_AI_ENABLE_REAL_PREVIEW=1`과 전용 `NABI_AI_REAL_PREVIEW_TOKEN`을 계속 사용할 수 있다. 새 GPU 이미지에서 문서 토큰은 비공개 AI 환경 파일에 한 번 설정한다. [GPU 인증](../../contracts/ai/embedding_v1.md#승인된-실제-입력)

개발자 검토와 커밋 후 승인된 소스에서 Collector·Spark·검색 인덱서·Backend·Web을 함께 빌드한다. AMD64 빌드 예시의 `tag`에는 새 커밋에 해당하는 불변 릴리스 태그를 사용한다. 새 분석 경로에서 인덱서를 찾으려면 Spark와 인덱서의 버전이 일치해야 한다. 기존 GPU 이미지는 이전 문서 토큰 설정으로 재사용할 수 있다. 새 문서 토큰 이름을 GPU에도 사용하는 경우 AI 이미지를 별도로 빌드한다. 기존 데이터 UID/GID를 빌드에 명시하고 유지보수 시점에 같은 Compose 프로젝트를 업데이트한다. Driver의 기동 Job은 즉시 실행되므로 문서 계획을 먼저 볼 때는 운영 JSON에 `enable_document_embedding=false`를 설정한다. [빌드 인자](#이미지-빌드-정보) · [AMD64 빌드 명령 예시](RELEASE_0.0.2.md#이미지-빌드)

```bash
data_compose=(docker compose --env-file "${NABI_RELEASE_DATA_ENV:?기존 배포 env 지정}"
  -f "${NABI_RELEASE_COMPOSE:?배포 Compose 지정}")
"${data_compose[@]}" config --quiet
"${data_compose[@]}" pull collector spark-master spark-worker spark-driver topic-indexer backend frontend
"${data_compose[@]}" stop collector spark-driver topic-indexer
"${data_compose[@]}" up -d --no-deps collector spark-master spark-worker spark-driver topic-indexer backend frontend
"${data_compose[@]}" ps
```

Dry-run의 두 변수는 `/run/nabi/operations.json`에 있는 `silver`, `workspace`의 컨테이너 내부 경로다. 예시는 `/nabi/data/silver`, `/nabi/data/topic-real`이다. 계획은 Spark local 모드에서 기존 대기열과 상태 파일을 읽으며 GPU 토큰 없이 실행할 수 있다. Driver의 쓰기 작업이 끝난 시점을 사용한다.

```bash
: "${NABI_SILVER_ROOT:?기존 silver 경로 지정}"
: "${NABI_TOPIC_WORKSPACE:?기존 workspace 경로 지정}"
"${data_compose[@]}" exec -T \
  -e 'PYSPARK_SUBMIT_ARGS=--master local[1] --conf spark.ui.enabled=false pyspark-shell' spark-driver \
  python -B /opt/nabi/infra/ops/entrypoint.py exec \
  python -B -m jobs.embedding_pending --dataset real --dry-run \
  --silver-root "$NABI_SILVER_ROOT" --state-root "$NABI_TOPIC_WORKSPACE/embeddings"
```

계획의 `would_embed`가 처리할 적격 건수다. 예전 소비자 상태 파일에서 복구할 항목은 `recoverable_blocked_state`에 포함된다. 이미 완료한 벡터는 `already_embedded`로 집계된다. 실행을 승인하면 운영 JSON의 `enable_document_embedding`을 켜고 Spark Driver가 갱신된 설정을 읽게 한다. 설정 파일을 원자적으로 교체한 경우에는 같은 Compose 프로젝트에서 `up -d --no-deps --force-recreate spark-driver`로 마운트를 갱신한다. 자동 실행을 기다리거나 아래 수동 Job을 실행한다. 수동과 자동은 같은 Lane 잠금을 사용한다. `75`와 `spark_active_application` 또는 잠금 대기가 발생하면 실행이 끝난 뒤 한 경로에서 재시도한다.

```bash
"${data_compose[@]}" exec -T spark-driver python -B /opt/nabi/infra/ops/entrypoint.py \
  exec python -B -m jobs.operations_runner --config /run/nabi/operations.json process --job embedding
"${data_compose[@]}" exec -T spark-driver python -B /opt/nabi/infra/ops/entrypoint.py \
  exec python -B -m jobs.operations_runner --config /run/nabi/operations.json process
# 운영 설정에서 검색을 사용하고 Search Export가 생성됐을 때 실행한다.
"${data_compose[@]}" exec -T topic-indexer python -B /opt/nabi/infra/ops/entrypoint.py \
  exec python -B -m jobs.operations_runner --config /run/nabi/operations.json index
```

인덱스 완료 후 다음 Driver 주기가 S01에 검색 참조를 연결한다. `/status`에서 신규·재사용·재시도·실패와 마지막 성공을, `/pipeline/documents` 및 `/topics`에서 `dataset=real`과 정확한 게시 세대를 확인한다. 기존 Vue 호스트의 승인 주소를 `NABI_WEB_ORIGIN`에 지정해 응답을 대조할 수 있다.

```bash
curl -fsS "$NABI_WEB_ORIGIN/api/v1/operations/status"
curl -fsS "$NABI_WEB_ORIGIN/api/v1/topics/documents?limit=1"
curl -fsS "$NABI_WEB_ORIGIN/api/v1/topics?limit=1"
```

새 벡터가 필요 없으면 `already_embedded`가 확인된 상태도 정상이다. 동일 입력에서 `verified_completion`이 발생하고 관련 처리 건수가 유지되는지 확인한다. 집계에 변화가 있으면 정확한 리비전·모델과 상태 증표를 대조한다. v1 Catalog의 실제 확정 Topic 수는 유사도와 독립 기원 충족 여부에 따른다. 재시도 또는 실패가 남으면 GPU 준비와 Job 오류를 확인한다.

롤백은 같은 프로젝트에서 새 작성자 Job을 정지한 뒤 보관한 Compose·이미지·운영 JSON과 기존 Topic 유지 프로필을 복원한다. 새 프로필도 보관하고, 원래 프로필의 권리 파일과 마운트가 유효한지 확인한 다음 서비스들을 재기동한다. 이전 Backend는 원래 프로필이 가리키던 G01·S01을 읽는다. 새 파생물, 공유 임베딩, 기존 Bronze·Silver·체크포인트와 실행 원장은 함께 보존한다. 이전 Driver에서 새 `pending` 행을 지원하는지는 이전 릴리스에 따라 확인하며, 지원하지 않는 Driver로 복귀한 경우 수정된 Driver에서 새 행의 처리를 재개한다.

## 빌드와 배포 수용

1. 사용자가 승인된 전체 Git 커밋에서 이미지 표의 타깃을 각각 빌드한다. Mac ARM64에서 Buildx의 `--platform linux/amd64`를 지정하고, `docker image inspect --format '{{.Os}}/{{.Architecture}}' "$IMAGE_REF"`가 `linux/amd64`를 반환하는지 확인한다.
2. 사용자 개인 레지스트리의 정확한 이미지 참조와 커밋 기반 불변 태그를 운영 기록에 남긴다. 운영 서버에는 Compose·설정 파일을 전달하고 데이터를 기존 경로에 연결한다. 레지스트리 인증 및 pull, Compose 실행은 사용자가 수행한다.
3. GPU 서버에서 외부 모델 볼륨 연결과 CUDA `/ready` 확인을 먼저 할 수 있다. 분석 서버의 Collector·Silver와 기존 게시 조회는 GPU 상태와 독립적으로 확인한다. Spark Worker가 등록되고 초기 Job 로그 이후 설정한 UTC 주기로 상태가 갱신되는지 확인한다.
4. 실제 처리 승인 이후 적격 입력과 출력의 정확한 세대·물리 게시물 ID, 웹 표시, GPU 모델 공간을 대조한다. 기존 적격 게시물을 유지한 채 격리된 수용 환경에서 관련 컨테이너 장애와 재기동을 검증한다.
5. 이전 이미지 참조와 같은 설정을 먼저 기록한다. 배포 실패 시 승인된 이전 릴리스가 현재 저장 계약을 읽을 수 있는지 확인하고, 호환되는 이미지 참조와 화면 모드로 복귀한다. 기존 볼륨, 체크포인트, 원장과 게시물을 보존한다.

```mermaid
flowchart LR
  Commit["승인된 Git 커밋"] --> Build["사용자 AMD64 이미지 빌드"]
  Build --> Registry["사용자 개인 레지스트리"]
  Registry --> Data["데이터 서버 Compose"]
  Registry --> GPU["GPU 서버 Compose"]
  Data --> Verify["서비스·산출물 수용"]
  GPU --> Verify
  Verify -. "이전 호환 릴리스 참조로 복귀" .-> Registry
```

로컬 정적 검사는 `bash infra/ops/check_compose.sh`와 `python -B -m pytest -q tests/test_ops_container_entrypoint.py`로 실행한다. 사용자 운영 환경의 볼륨·이미지·GPU 없이 Compose 해석과 래퍼 기능만 검증한다.

### R01b 기사 기반 Topic 확인

R01b만 배포할 경우 Spark, Backend, Web 세 이미지를 빌드하고 기존 Collector·Search·GPU 이미지를 재사용한다. 비공개 분석의 소스 범위 변경도 배포할 경우 위 대기열 복구 절차의 이미지 조합을 사용한다. 데이터 작성 UID/GID, `/nabi/data` 마운트와 활성 실제 프로필은 현재 운영 구성을 사용한다. [이미지별 역할과 마운트](#이미지-빌드-정보) · [실제 문서 전환](#실제-문서-임베딩-대기열-복구)

개발자가 이미지 교체를 완료한 뒤 기존 Compose 프로젝트에서 단발 배치를 실행한다. 현재 Spark 앱이 끝난 시점에 실행하면 기존 처리와 Spark 리소스 경합을 피할 수 있다.

```bash
data_compose=(docker compose --env-file "${NABI_RELEASE_DATA_ENV:?set the deployment env file}"
  -f "${NABI_RELEASE_COMPOSE:?set the data Compose file}")
"${data_compose[@]}" exec -T spark-driver python -B -m jobs.batch.topic_singletons \
  --profile /nabi/data/topic-profile.json
```

배치 결과의 `topics`, `members`, `topic_input_generation`을 기록한다. 기존 Bronze, Silver, 임베딩과 Input은 그대로 사용한다. R01b가 생성하는 산출물은 별도 `revision/v2` 아래의 Catalog·Gold 집계·기사 조회 투영이다. 새 Input이 게시되면 같은 배치를 실행해 v2 결과를 갱신한다.

이미 승인된 Web 설정에서 `NABI_WEB_TOPIC_CATALOG_VERSION=2`를 선택하면 `/topics`에서 v2 목록과 상세를 볼 수 있다. 기존 Web 주소를 사용해 Dataset과 게시 세대 및 건수를 확인한다.

```bash
curl -fsS "${NABI_WEB_ORIGIN:?set the existing Web origin}/api/v2/topics?limit=20" |
  jq '{dataset, topic_input_generation, topic_catalog_generation,
       topic_gold_generation, serving_publication, topics: .data.total}'
```

상세의 대표 기사 ID·리비전·제목·허용 링크를 같은 Input의 Silver 리비전과 대조한다. 기존 R01a 화면은 `/pipeline/documents`, 이전 확정 Topic은 `/topics/confirmed`에서 확인한다. 화면 전환을 되돌리려면 Web 설정을 `NABI_WEB_TOPIC_CATALOG_VERSION=1`로 선택한다. R01a 릴리스로 이미지까지 되돌릴 때는 보관한 Spark·Backend·Web 참조를 같은 프로젝트와 볼륨에 적용한다. v2 파일은 이후 비교 검증을 위해 보존한다. [R01b 게시와 HTTP 계약](../../contracts/topics/catalog_v2.md)
