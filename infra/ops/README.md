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

GPU 서버의 `NABI_AI_MODEL_VOLUME`은 이미 사용 중인 Named Volume의 정확한 이름이다. 외부 볼륨으로 참조하므로 신규 캐시를 생성하지 않는다. CUDA 컨테이너의 `/models`와 `HF_HUB_OFFLINE=1`을 유지한다. `NABI_AI_BIND_IP`는 검증 중 루프백을 사용하고 서버 간 연동 때는 개발자가 승인한 사설 LAN 또는 WireGuard 주소를 넣는다. 별도 Model 인증·GPU·권리 증거가 확보될 때 문서, 산업 프로파일, 질의 설정을 각각 활성화한다. [A5000 실행 및 권리 경계](../ai/README.md)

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
