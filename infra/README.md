# NABI 통합 검증 및 수동 배포

| 환경 | 책임 | 판정 |
|---|---|---|
| Mac ARM64 개발 | Git, 빌드, 격리 Compose로 합성 파이프라인 검증 | [실행 결과](../docs/DEVELOPMENT_STATUS.md) |
| Windows VMware의 Linux AMD64 | Collector, Spark Standalone, 데이터 저장·게시, FAISS, FastAPI, Vue | 개발자가 대상 VM에서 초기 빌드와 수용 시험 수행 |
| 기존 Ubuntu 24.04.5 LTS AMD64/Xen | RTX A5000 GPU 추론과 모델 캐시 | 개발자가 NABI BGE-M3 컨테이너와 실제 CUDA 검증 수행 |

Collector는 수집별 불변 Bronze v1과 완료 기록을 게시한다. Spark Streaming은 파일 목록과 입력 위치를 체크포인트에 기록하고 Silver 리비전, 계보, Pending을 한 배치로 게시한다. Pending 소비자는 문서·리비전·모델의 키로 결과를 저장한다. 사건 카탈로그 세대는 Batch가 게시하고, 트렌드 Gold와 산업 Gold, FAISS, Serving JSON이 이를 명시적으로 참조한다. FastAPI는 게시된 세대에서 읽고 Vue는 동일 Origin의 사용자 API를 요청한다. 현재 정책뉴스 Pending은 권리 확인 상태만 읽을 수 있다. 운영 Silver에는 검증된 장소·주체 ID가 없고 현행 사건 및 트렌드 Batch CLI는 합성 입력만 허용한다. 통합 검증의 장소·주체는 합성 Collector의 원천 payload에서 근거를 추적해 시험에서만 연결했다. [현행 아키텍처](../docs/02_ARCHITECTURE.md) · [데이터 계약](../docs/03_DATA_SPEC.md)

## Mac 종단간 재현

기존에 빌드한 Spark·Mock AI·Backend·Web·Search 이미지를 사용한다. 공식 산업표 XLSX는 기존 승인 표본의 절대 경로를 입력한다. 각 실행에 신규 데이터 디렉터리와 별도 Compose 프로젝트가 생성된다. 브라우저 확인을 포함하려면 기존 Chrome CDP 주소를 설정한다. `verify_mvp.sh`는 수동 검증 스크립트다. 실제 승인 API 키 대신 합성 token을 사용한다.

```bash
export NABI_MVP_WORKBOOK=/path/to/approved-bok-national-2020.xlsx
export NABI_CHROME_DEBUG_URL=http://127.0.0.1:9225
bash infra/spark/verify_mvp.sh
```

MVP 검증의 루프백 기본 포트는 Spark UI 18288, Backend 18292, Web 18293이다. 충돌 시 각각 `NABI_MVP_SPARK_PORT`, `NABI_MVP_API_PORT`, `NABI_MVP_WEB_PORT`를 지정한다. 확인에는 현재 세대의 경로, 합성 원천 ID와 리비전, Spark 잡 로그, API 응답, 브라우저 스크린샷을 사용한다. 시험용 Compose는 Spark에 Collector·테스트 소스를 읽기 전용으로 추가하고 Driver를 Mock AI 네트워크에도 연결한다. 운영 Driver는 Serving 게시용 `api/` 소스를 읽기 전용으로 사용한다. Vue와 Backend는 기존 Compose를 사용한다. 실행이 기록한 이름을 `NABI_MVP_PROJECT`에 지정해 로컬 검증 서비스만 멈출 수 있다.

```bash
docker ps --filter "label=com.docker.compose.project=$NABI_MVP_PROJECT"
docker ps -q --filter "label=com.docker.compose.project=$NABI_MVP_PROJECT" | xargs docker stop
```

## 데이터 처리 VM 준비

다음 명령은 대상 VM에서 개발자가 직접 실행한다. 기존 디스크 마운트와 Docker 접근 권한을 확인한다. 하드웨어 요구량은 고정된 운영 수용 기준이 아니다. 초기 자원 계획은 4 vCPU와 RAM 8 GiB 이상이며, Stream과 Batch를 동시 실행할 경우 Worker 코어·메모리와 실제 워크로드를 별도로 계측한다. 현재 Worker 기본은 2코어·1 GiB, Spark 앱 기본은 총 2코어, Driver 768 MiB·Executor 512 MiB다. 이 설정에서는 첫 운영 검증에서 Batch 실행 전에 Streaming을 완료 또는 중지하여 자원 경쟁을 피한다.

```bash
cat /etc/os-release
uname -m
lscpu
free -h
df -h
docker version
docker compose version
docker system df
```

Mac에서 로컬 Git의 승인된 커밋을 아카이브한다. VM에는 운영 데이터와 분리된 승인 릴리스 디렉터리에 푼다. 런타임 키·`.env`·WireGuard 개인키·가상환경·캐시·가중치·실수집 데이터·체크포인트·인덱스는 배포 소스와 별도로 관리한다. 공식 산업표 파일과 사용하는 profile/coverage 자료는 권리·검증 상태를 확인하고 별도 운영 데이터 경로에 배치한다.

```bash
git archive --output="$NABI_RELEASE_ARCHIVE" "$NABI_APPROVED_COMMIT" collectors jobs analysis api ai infra contracts web
shasum -a 256 "$NABI_RELEASE_ARCHIVE"
```

| 서비스 | 주소·의존 | 데이터·상태 |
|---|---|---|
| Collector | 호스트의 독립 Python 3.14.7 · 수동 CLI | `NABI_DATA_DIR`를 Spark 공유 경로의 루트로 지정 · 수집 ID·완료 로그 |
| Spark | Spark 4.1.4 / Python 3.12.16 / Java 17 · Master `7077` 사설 Docker 네트워크, Master UI 기본 `127.0.0.1:18088` | `NABI_SPARK_DATA_DIR` → `/nabi/data` · Master/Worker health · Worker 로그와 작업 디렉터리 |
| Pending 및 Batch | Driver에서 독립 잡으로 실행 · 승인된 AI 내부 주소와 `NABI_AI_TOKEN` | 지속 저장의 `silver`, `checkpoints`, `embeddings`, `catalog`, `gold` 및 `industry` · 성공 로그/신규 세대 확인 |
| FAISS | CPU 전용 `nabi-search:1.14.3` 이미지의 단발 게시 | Spark 검색 스냅샷 → 인덱스 · Manifest/체크섬/current |
| FastAPI | 기본 `127.0.0.1:18092` → `8000` · `/health`, `/ready` · LAN의 AI 주소 | `NABI_SERVING_DATA`, `NABI_SEARCH_DATA`는 읽기 전용 · UID/GID와 권한 일치 |
| Vue | 기본 `127.0.0.1:18093` → `8080` · `/healthz` 및 Backend와 동일 Origin 프록시 | 운영 이미지 정적 파일 · 합성 대시보드 차단 기본값 · stdout 로그 |
| A5000 | 별도 Ubuntu 호스트 · 승인된 내부 LAN 또는 WireGuard · `/health`, `/ready` | 모델 revision과 영속 캐시, 합성 요청 증거 · PyTorch CUDA/VRAM 기록 |

배포할 때 `NABI_OPERATOR_ENV`에 기존 권한 관리 경로의 파일을 지정한다. 기존 예시를 사용해 `NABI_SPARK_DATA_DIR`, `NABI_SERVING_DATA`, `NABI_SEARCH_DATA`, `NABI_API_UID`, `NABI_API_GID`, `NABI_API_AI_ORIGIN`, `NABI_AI_TOKEN` 등을 채운다. 세 데이터 디렉터리는 미리 생성하고 쓰기 작업자와 읽기 서비스 UID/GID 권한을 확인한다. 아래 명령은 승인된 VM에서만 실행한다. 기존 LAN/WireGuard 경계에 따라 접속이 허용된 서비스의 bind 값을 개발자가 관리한다.

```bash
nabi_compose=(docker compose --env-file "$NABI_OPERATOR_ENV" -p nabi-data \
  -f infra/spark/compose.yaml -f infra/backend/compose.yaml -f infra/web/compose.yaml)
"${nabi_compose[@]}" config --quiet
"${nabi_compose[@]}" build spark-master backend frontend
docker build -t nabi-search:1.14.3 infra/search
"${nabi_compose[@]}" up -d --no-build --wait --wait-timeout 60
"${nabi_compose[@]}" ps
"${nabi_compose[@]}" logs --tail=100 spark-master spark-worker backend frontend
curl -fsS http://127.0.0.1:18093/healthz
curl -i http://127.0.0.1:18093/ready
```

Spark → Backend 경로에서 일관된 호스트·컨테이너 경로를 선택한다. Gold의 Silver 스냅샷에는 Spark가 본 절대 경로가 포함되며 후속 잡도 같은 경로를 사용한다. 역할별 쓰기 경로가 다르므로 `/nabi/data` 전체를 각 서비스에 줄 필요는 없다. Spark Driver는 `jobs/`·`analysis/`·`ai/`·`api/`를 읽기 전용으로 마운트한다. FAISS 단발 실행과 Backend의 영속 경로 설정은 구성 문서에 있다. [Spark](spark/README.md) · [FAISS](search/README.md) · [Backend](backend/README.md) · [Vue](../web/README.md)

## 수동 실행 순서와 복구

1. **수집.** 승인된 실제 출처를 쓸 때는 Collector 최신 실행 문서에서 수집 날짜와 안정적인 ID를 설정한다. 정책뉴스는 현재 20/34 사용·14회 잔여 상태로 추가 요청을 중지한다. 같은 실행의 재시도는 같은 ID를 유지한다. Collector의 반복 운영은 수동 CLI를 기준으로 한다. [Collector](../collectors/README.md)
2. **Silver.** 기본 Streaming 실행은 60초 트리거를 사용한다. 배포 검증이나 제어된 소량 처리에서는 `--available-now`로 처리하고 종료한다. 이전과 같은 경로의 체크포인트로 다시 시작한다. [Spark 잡·체크포인트](spark/README.md)
3. **임베딩과 사건.** Pending 소비자를 별도로 실행해 대기·오류·재처리 건수를 확인한다. 현재 실제 정책뉴스 큐는 권리 상태를 읽기 전용으로 확인한다. 승인된 합성 검증에서만 `mock` HTTP를 사용한다. 실 A5000은 개발자가 독립적으로 합성 요청을 실행해 점검한다. [AI 계약과 검증](ai/README.md)
4. **Batch와 게시.** 실제로 게시된 설정별 `<gold-root>/v1/<settings-id>`를 산업 및 검색 스냅샷의 입력으로 넘긴다. 산업 분석 결과도 `<output-root>/v1/<settings-hash>` 단위로 선택한다. FAISS가 생성한 Manifest 검증이 끝나면 Serving을 게시한다. 스케줄러 없이 수동으로 순서와 세대를 기록한다. [트렌드 처리](../docs/SPARK_BATCH.md) · [산업 Gold](../docs/EVENT_INDUSTRY.md)
5. **조회 및 중지.** `/ready`의 `active`에서 Silver·사건·Gold·산업·FAISS·Serving이 맞는지 확인한다. 재시작 전에 해당 해시와 UTC를 저장한다. 종료 시 수동 잡을 끝내고 `"${nabi_compose[@]}" stop`을 실행한다. 재기동 후 같은 `current.json`과 체크포인트, 문서 키를 확인한다. 소스 이미지를 롤백하면 이전 승인 릴리스의 Compose 및 이미지 ID를 기준으로 다시 올린다. 데이터 호환성이 의심되면 이전 정상 세대를 별도 읽기 경로에서 확인한 후 전환한다.

기존 Bronze를 사용하는 승인된 데이터 처리 경로에서 Streaming과 권리 확인을 재현하는 명령이다. 지속 처리 시 `--available-now` 인자를 생략한다.

```bash
nabi_spark=("${nabi_compose[@]}" exec -T spark-driver spark-submit --properties-file /opt/nabi/spark-defaults.conf)
"${nabi_spark[@]}" /opt/nabi/jobs/streaming/bronze_to_silver.py \
  --bronze-root /nabi/data/bronze/v1 --silver-root /nabi/data/silver \
  --checkpoint-root /nabi/data/checkpoints --dataset real --available-now
"${nabi_spark[@]}" /opt/nabi/jobs/embedding_pending.py \
  --silver-root /nabi/data/silver --state-root /nabi/data/embeddings --dataset real
```

장애 시 서비스별로 확인할 최소 근거는 Collector 완료 및 JSONL, Spark 체크포인트 `commits`와 Silver `metrics.json`, Pending 결과의 상태·시도 번호, Batch와 FAISS·Serving의 활성 세대 및 이전 참조, API 응답의 `X-NABI-Serving-Generation`이다. API 실패가 전체 화면 연결 문제인지 의미 검색 단독 오류인지 구분한다. 계보는 `source_record_id → doc_id/revision_id → embedding_key → event_id → Silver/Catalog/Gold/Industry/FAISS/Serving 세대`와 `bronze_sha256`을 조인해 확인한다. 파일이나 체크포인트를 삭제하는 방식 대신 각 단계의 게시 상태와 재실행 결과를 먼저 비교한다.

## A5000 배포와 실제 데이터 수용

개발자가 기존 [A5000 배포 가이드](ai/README.md#승인된-파일-배포와-실행)의 `git archive`, 전송, GPU 이미지 빌드, 환경 파일, 영속 모델 캐시, 검증 스크립트와 롤백을 수행한다. 확인된 사양은 Ubuntu 24.04.5 LTS, x86_64/Xen, 8 vCPU, RAM 24 GB, RTX A5000 24,564 MiB, Driver 595.91.07이다. CUDA 12.x 컨테이너의 드라이버 역호환 가능성과 실제 CUDA 연산 성공을 별도로 확인한다. VM에서 Backend 컨테이너의 사설 추론 주소로 준비 상태를 확인하고, 승인된 합성 요청은 GPU 검증 스크립트 절차를 사용한다. 합성 단일·배치 추론, 재시작 후 캐시, VRAM/처리량과 VM 안에서 사설 API 접근 결과를 개발 장부에 첨부한다. [NVIDIA CUDA 호환성](https://docs.nvidia.com/deploy/cuda-compatibility/minor-version-compatibility.html)

[P0 10개 조건](../docs/01_PRD.md#d30-필수-완료-기준-p0)의 증거와 미충족 항목은 [개발 진행 장부](../docs/DEVELOPMENT_STATUS.md)에서 확인한다. 정책뉴스의 `ApproveDate`, 응답 건수·누락, 임베딩 이용 범위는 [제공기관 질의](../docs/POLICY_NEWS_INQUIRY.md)를 통해 확인한다. 소방청 연간 화재 CSV는 접수와 출동·도착·완진이 구분되는 사건 후보이며 GDELT는 뉴스 기반 사건 후보로 별도 모집단으로 관리한다. 두 후보의 원천 자료 다운로드와 신규 API 연동은 별도 승인 범위다. [소방청 파일 설명](https://www.data.go.kr/data/15163122/fileData.do) · [GDELT 공식 문서](https://gdeltproject.org/data.html) · [출처 등록부](../docs/SOURCE_REGISTRY.md)

```bash
"${nabi_compose[@]}" exec -T backend python -c 'import os, urllib.request; print(urllib.request.urlopen(os.environ["NABI_API_AI_ORIGIN"].rstrip("/") + "/ready", timeout=5).status)'
```
