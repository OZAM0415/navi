# NABI 통합 검증 및 수동 배포

## v0.0.3 자동 배치와 복구

[운영 Compose](ops/compose.yaml)에서 세 컨테이너가 각각 [Supercronic](ops/entrypoint.py)을 실행한다. 설정 검사 후 스케줄러를 띄우고 기동 작업을 한 번 요청한다. 이후 아래 기본 UTC 주기를 사용한다. 시각이 겹쳐도 세 작업 사이에 시작·종료 순서 보장은 없다.

| 컨테이너 · Runner 명령 | 기본 주기 | 확인할 입력 → 남기는 결과 |
|---|---|---|
| `collector` · `collect` | 30분 | 허용된 정방향 슬롯·호출 예산 → 검증한 빈 응답 또는 Bronze와 완료 증거 |
| `spark-driver` · `process` | 10분 | 기존 Bronze·처리 증거·모델·분석 설정 → Silver부터 Serving까지 필요한 작업 |
| `topic-indexer` · `index` | 10분 | 활성 G01의 검색 인계 파일 → CPU 색인과 물리 게시물 확인 기록 |

```mermaid
flowchart TD
    Trigger["기동 · 정기 실행 · 수동 Runner"] --> Lock["같은 실행 경로의 잠금"]
    Lock --> Check["작업 입력과 기존 결과 대조"]
    Check -->|일치| Reuse["완료 결과 재사용"]
    Check -->|작업 필요| Ready["실행 조건 검사"]
    Ready -->|준비| Job["독립 Job 실행"]
    Ready -->|미준비| Wait["사유 기록 · 이후 재확인"]
    Job -->|성공| Result["결과 확인과 완료 기록"]
    Job -->|실패 또는 중단| Recover["원장과 실제 산출물 대조"]
```

[Runner](../jobs/operations_runner.py#L385-L471)는 같은 실행 경로의 중복 제출을 막고 작업별 입력과 결과를 확인한다. 유효한 완료 기록은 `verified_completion`으로 재사용한다. 중단 뒤 검증할 수 있는 산출물은 완료 기록을 복구하고, 증거가 부족하면 재시도 가능 여부와 시도 한도를 확인한다. 결과가 불명확한 외부 요청은 자동 반복하지 않는다.

**Driver가 전체 `process`를 실행할 때의 순서**는 [`operations_pipeline.process`](../jobs/operations_pipeline.py#L420-L715)를 따른다. 아래 순서는 매번 모든 Job을 새로 실행한다는 의미가 아니다.

1. Silver 확정 증거를 대조하고 필요하면 Structured Streaming을 `--available-now`로 실행한다. Spark 제출 전 Master·Worker와 잔여 Application을 검사한다. GPU가 준비되지 않아도 Silver 처리는 가능하다.
2. 활성화된 문서 임베딩은 GPU 준비·인증을 확인하고 현재 Pending과 저장 상태를 대조한다. Topic Input은 현재 리비전의 유효한 완료 벡터만 사용한다.
3. Topic Input이 확정되면 Candidate를 시도한 뒤 v1 Catalog를 처리한다. 두 작업은 Input을 각각 읽는다. Catalog가 준비되지 않으면 새 Gold로 진행하지 않는다. 단발 R01b와 Event MVP는 이 순서에 들어가지 않는다.
4. 설정된 경우 산업 프로파일과 산업 입력 캡처를 준비한다. 검색 설정도 확인한 후 `gold_capture`와 `gold`를 수행한다. 산업 **매핑**은 G01 게시 후에 실행한다.
5. 선택 산업 결과를 확인하고 검색 사용 시 `search_export`가 검증한 스냅샷을 `search-handoff.json`으로 인계한다. `serving`은 그 시점에 검증 가능한 결과만 코어에 결합한다.

[별도 `index` 실행](../jobs/operations_pipeline.py#L726-L780)은 활성 G01과 인계 파일, 교환본·Parquet 증거를 대조한다. 색인 게시 후 `search-receipts`에 기록한다. 이 작업은 S01을 게시하지 않는다. 같은 G01의 영수증을 읽을 수 있는 `serving` 실행에서 검색을 연결한다. 그 전에 코어가 게시됐다면 다음 제공 확인에서 반영할 수 있다.

[운영 설정 예시](ops/operations.example.json)는 수집 승인 파일을 지정하지 않고 문서 추론과 검색도 꺼 둔다. 실제 활성 여부는 설정·Job 원장·게시 참조와 `/status`로 확인한다. 컨테이너의 헬스체크만으로 분석 완료를 판정하지 않는다. [마운트 검사와 수동 실행](ops/README.md#기동과-복구) · [장애별 복구](../docs/REAL_PIPELINE_OPERATIONS.md#기동-실행과-장애-복구) · [현재 배포·롤백 절차](ops/RELEASE_0.0.3.md)

## 기존 Event MVP와 장비 검증 기록

이하 수동 실행·장비 준비 절차는 초기 검증 환경을 설명한다. 운영 Topic 서비스의 설정과 명령은 위의 v0.0.3 가이드를 사용한다.

| 환경 | 책임 | 판정 |
|---|---|---|
| Mac ARM64 개발 | Git, 빌드, 격리 Compose로 합성 파이프라인 검증 | [실행 결과](../docs/DEVELOPMENT_STATUS.md) |
| Windows VMware의 단일 Ubuntu AMD64 VM | Collector, Spark Standalone, 데이터 저장·게시, FAISS, FastAPI, Vue | 개발자가 대상 VM에서 초기 빌드와 수용 시험 수행 |
| 기존 Ubuntu 24.04.5 LTS AMD64/Xen | RTX A5000 GPU 추론과 모델 캐시 | 개발자가 `2915944`의 실제 BGE-M3 CUDA 추론 확인 · VM 연동 대기 |

Collector는 수집별 불변 Bronze v1과 완료 기록을 게시한다. Spark Streaming은 파일 목록과 입력 위치를 체크포인트에 기록하고 Silver 리비전, 계보, Pending을 한 배치로 게시한다. Pending 소비자는 문서·리비전·모델의 키로 결과를 저장한다. 사건 카탈로그 세대는 Batch가 게시하고, 트렌드 Gold와 산업 Gold, FAISS, Serving JSON이 이를 명시적으로 참조한다. FastAPI는 게시된 세대에서 읽고 Vue는 동일 Origin의 사용자 API를 요청한다. 당시 정책뉴스 Pending은 권리 확인 상태만 읽었다. 현재 실제 경로는 [선택 소스와 최신 리비전](../docs/REAL_PIPELINE_OPERATIONS.md#실제-문서-대기열과-완료-증표)을 사용한다. 운영 Silver에는 검증된 장소·주체 ID가 없고 현행 사건 및 트렌드 Batch CLI는 합성 입력만 허용한다. 통합 검증의 장소·주체는 합성 Collector의 원천 payload에서 근거를 추적해 시험에서만 연결했다. [현행 아키텍처](../docs/02_ARCHITECTURE.md) · [데이터 계약](../docs/03_DATA_SPEC.md)

## Mac 종단간 재현

호스트 계정의 `NABI_DATA_UID=$(id -u)`, `NABI_DATA_GID=$(id -g)`를 환경으로 설정해 빌드한 Spark 이미지와 기존 Mock AI·Backend·Web·Search 이미지를 사용한다. 공식 산업표 XLSX는 기존 승인 표본의 절대 경로를 입력한다. 각 실행에 신규 데이터 디렉터리와 별도 Compose 프로젝트가 생성된다. 브라우저 확인을 포함하려면 기존 Chrome CDP 주소를 설정한다. `verify_mvp.sh`는 수동 검증 스크립트다. 실제 승인 API 키 대신 합성 token을 사용한다.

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

아래 명령은 개발자가 VMware VM에서 직접 실행한다. 데이터 처리 서비스는 아래 사양의 단일 VM에서 기존 Docker Compose로 운영한다. 실제 서버 주소와 인증 정보는 현장에서 확인해 비공개 환경 설정으로 관리한다.

| 구분 | 확정 구성 |
|---|---|
| 개발 | Mac M4·RAM 24 GB, Codex CLI, Git 및 Docker 로컬 검증 |
| VMware 물리 호스트 | Windows, Intel Core i5-1340P (12코어·16스레드), RAM 32 GB, NVMe SSD 512 GB, 보고 시점 여유 277.78 GiB |
| 운영 VM | `nabi-data-01`, Ubuntu Server 24.04 LTS AMD64, 8 vCPU, RAM 20 GiB |
| VM 하드웨어 | UEFI, NVMe 컨트롤러, 동적 할당 OS 디스크 60 GiB·데이터 디스크 150 GiB |
| 네트워크·시간 | Bridged Network, VM 주소는 DHCP 확인 후 기록. 호스트 표준 시간대 `Asia/Seoul`, 수집·처리·저장 시각과 Spark SQL 세션은 UTC. |
| 별도 AI 호스트 | Ubuntu 24.04.5 LTS AMD64, 8 vCPU·RAM 24 GB, NVIDIA RTX A5000 24 GB. 기존 BGE-M3 CUDA 서비스와 모델 볼륨을 사용한다. |

동적 VMDK는 사용량에 따라 Windows 물리 디스크에서 커진다. 이미지·스냅샷·Parquet 배치의 일시 점유를 고려해 VM 내부와 Windows 호스트의 디스크 여유를 확인한다.

### Ubuntu 초기 확인

Ubuntu 설치 후 아키텍처와 DHCP 주소를 확인하고 호스트 시간대를 설정한다. Bridged 연결과 방화벽은 승인된 사설망 접근 조건에 맞춰 개발자가 확인한다.

```bash
hostname
cat /etc/os-release
uname -m
dpkg --print-architecture
lscpu
free -h
ip -br addr
sudo timedatectl set-timezone Asia/Seoul
timedatectl status
```

정상 기준은 호스트명 `nabi-data-01`, `x86_64` 및 `amd64`, 8 vCPU·20 GiB 배정, DHCP로 받은 주소 및 동기화된 시각이다. 이벤트 발생·게시·수집·처리 시각의 UTC 계약은 호스트 시간대와 별개다.

### 데이터 VMDK 초기화와 영속 마운트

Ubuntu 설치 완료 후 별도 150 GiB VMDK를 추가한다. `lsblk`에서 OS 디스크와 새 데이터 디스크를 구분한다. 다음 포맷 단계는 **새로 추가한 빈 VMDK의 초기화**에만 적용한다. `NABI_EMPTY_VMDK`는 확인한 디스크 장치에 개발자가 직접 지정한다. 파티션·시그니처·마운트가 있으면 해당 장치를 그대로 두고 기존 구성부터 확인한다.

```bash
lsblk -o NAME,SIZE,TYPE,FSTYPE,UUID,MOUNTPOINTS
(
  set -euo pipefail
  disk="${NABI_EMPTY_VMDK:?새 데이터 VMDK 장치를 먼저 지정}"
  test -b "$disk"
  test "$(lsblk -nr -o TYPE "$disk")" = disk
  test -z "$(lsblk -nr -o MOUNTPOINTS "$disk")"
  signatures="$(sudo wipefs --no-act --noheadings --output TYPE "$disk")"
  test -z "$signatures"
  sudo mkfs.ext4 -L nabi-data "$disk"
  sudo blkid "$disk"
)
```

`sudo install -d /data`로 마운트 지점을 만들고 `sudoedit /etc/fstab`에서 새 디스크의 실제 UUID를 사용해 한 줄을 추가한다.

```text
UUID=<새 ext4 디스크의 UUID> /data ext4 defaults 0 2
```

```bash
sudo findmnt --verify
sudo systemctl daemon-reload
sudo mount /data
findmnt --mountpoint /data -o TARGET,SOURCE,FSTYPE,OPTIONS
df -h /data
export NABI_VM_DISK=/data
# 실제 Collector 실행 계정을 지정한다. 현 검증 VM에서는 spark를 사용한다.
export NABI_DATA_ACCOUNT=spark
export NABI_DATA_UID="$(id -u "$NABI_DATA_ACCOUNT")" NABI_DATA_GID="$(id -g "$NABI_DATA_ACCOUNT")"
# 신규 경로를 선택한다. 기존 릴리스의 데이터 디렉터리는 별도로 유지한다.
export NABI_VM_DATA="/data/nabi-permissions-$(date -u +%Y%m%d%H%M%S)"
(
  set -euo pipefail
  mountpoint -q "$NABI_VM_DISK"
  test "$NABI_DATA_UID" -gt 0 && test "$NABI_DATA_GID" -gt 0 || exit 1
  test ! -e "$NABI_VM_DATA" && test ! -L "$NABI_VM_DATA" || exit 1
  sudo install -d -m 0750 -o "$NABI_DATA_UID" -g "$NABI_DATA_GID" "$NABI_VM_DATA"
  sudo install -d -m 0700 -o "$NABI_DATA_UID" -g "$NABI_DATA_GID" \
    "$NABI_VM_DATA"/{bronze,silver,checkpoints,embeddings,catalog,gold,industry,worker,verification}
  sudo install -d -m 0750 -o "$NABI_DATA_UID" -g "$NABI_DATA_GID" "$NABI_VM_DATA"/{indexes,serving}
)
```

`/data`가 원하는 UUID의 ext4를 가리키는지 확인한다. 서비스가 다시 시작될 때도 같은 디스크가 마운트됐는지 확인한다. NABI 데이터는 `/data` 아래의 승인된 릴리스별 경로에 두고 Collector와 Spark가 공유한다. Spark의 내부 마운트는 `/nabi/data`다. Backend는 `serving`과 `indexes`만 읽기 전용으로 읽는다.

### Docker 설치와 저장소 분리

새 VM에서는 Docker 공식 APT 저장소를 설정한 뒤 필요한 패키지를 설치한다. GPU 실행 환경은 이미 별도 AI 호스트에 있다. Docker 데몬의 사용 권한은 VM 운영 계정에 부여한다. [저장소 등록 명령](ai/README.md#ubuntu-설정-변경-절차) · [Docker 공식 Ubuntu 설치](https://docs.docker.com/engine/install/ubuntu/)

```bash
sudo apt update
sudo apt install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
mountpoint -q /data && sudo install -d -m 0711 /data/docker /data/containerd
```

첫 이미지 빌드 전에 `sudoedit /etc/docker/daemon.json`으로 Docker의 기존 설정 객체에 `data-root`를 넣는다.

```json
{
  "data-root": "/data/docker"
}
```

containerd 이미지 저장소를 쓰는 설치에서는 `/etc/containerd/config.toml`의 최상위 `root`도 `"/data/containerd"`로 정한다. 기존 파일의 설정 버전과 나머지 설정을 보존한다. 기존 데이터가 있는 데몬의 경로 이전은 별도 계획으로 관리한다. [Docker 데이터 디렉터리](https://docs.docker.com/engine/daemon/#daemon-data-directory)

부팅 시 `/data` 마운트가 먼저 활성화되도록 `sudo systemctl edit docker`와 `sudo systemctl edit containerd`에서 두 서비스에 아래 drop-in을 추가한다. 먼저 마운트와 데몬 설정의 유효성을 확인한 뒤 재시작한다.

```ini
[Unit]
RequiresMountsFor=/data
```

```bash
sudo dockerd --validate --config-file=/etc/docker/daemon.json
sudo systemctl daemon-reload
mountpoint -q /data && sudo systemctl restart containerd docker
sudo systemctl is-active containerd docker
docker version
docker compose version
docker info --format '{{.DockerRootDir}} {{.Driver}}'
sudo containerd config dump | sed -n '/^root = /p'
docker run --rm hello-world
docker system df
```

Docker root가 `/data/docker`, containerd 이미지 저장소를 쓰는 경우 containerd root가 `/data/containerd`로 표시되고 테스트 컨테이너가 정상 종료되면 다음 단계로 이동한다.

### Spark 자원 배정과 관측

현재 Compose의 Worker는 기본 2코어·1 GiB를 광고하고, 애플리케이션 하나의 최대 코어는 2개다. Driver는 JVM 힙 768 MiB, Executor는 1코어·512 MiB다. 8 vCPU·20 GiB VM의 첫 수용 시험은 이 기본값으로 Streaming과 Batch를 순차 실행한다. 두 작업을 함께 실행할 때는 운영 환경 파일의 `NABI_SPARK_WORKER_CORES=4`와 `NABI_SPARK_WORKER_MEMORY=4g`를 시작 후보로 검토한다. 각 앱 설정이 기본값이면 두 앱에 최대 2코어씩 배정할 여지가 생긴다.

Worker 광고 자원과 JVM 힙은 컨테이너 전체의 하드 한도가 아니다. Driver의 Python 프로세스, Executor의 오버헤드, FAISS 인덱스 로딩 및 세대 전환, Backend, Vue, Docker와 Ubuntu의 메모리·파일 캐시를 함께 측정한다. 동시 실행이 필요한 경우에만 환경값을 바꾼다. Master UI에서 두 앱에 Executor가 배정되는지, `docker stats --no-stream`과 `free -h`에서 메모리 여유가 유지되는지 확인한다. Swap 증가·OOM·Streaming 지연·디스크 임계 접근이 보이면 순차 실행으로 돌아간다. FAISS 재구축과 새 검색 세대 로딩까지 겹치는 경우의 자원 사용량은 VM에서 추가로 측정한다. [현행 Spark 설정](spark/spark-defaults.conf)

### 승인된 릴리스 전송

Mac 로컬 Git에서 승인된 커밋을 지정하고 아카이브와 체크섬을 만든다. `tests/`는 합성 수용 검증에 필요하다. 환경 파일·토큰·VPN 개인키·가상환경·실수집 데이터·체크포인트·모델 캐시는 운영 데이터 경로에서 별도로 관리한다.

```bash
: "${NABI_APPROVED_COMMIT:?개발자가 승인한 전체 커밋 ID를 설정}"
nabi_release="$(git rev-parse --short=12 "$NABI_APPROVED_COMMIT")"
git ls-tree -r --name-only "$NABI_APPROVED_COMMIT" -- \
  README.md collectors jobs analysis api ai infra contracts web tests docs > "nabi-vm-$nabi_release.files.txt"
git archive --format=tar --output="nabi-vm-$nabi_release.tar" "$NABI_APPROVED_COMMIT" \
  README.md collectors jobs analysis api ai infra contracts web tests docs
shasum -a 256 "nabi-vm-$nabi_release.tar" > "nabi-vm-$nabi_release.tar.sha256"
```

개발자가 기존 승인된 전송 경로로 아카이브·체크섬·파일 목록을 보낸다. Ubuntu VM에서 `nabi_release`를 인계받은 아카이브 이름의 12자리 릴리스 ID로 설정한 다음 검증한다. 릴리스별로 새 디렉터리를 사용한다.

```bash
: "${nabi_release:?전송받은 아카이브의 12자리 릴리스 ID를 설정}"
(
  set -euo pipefail
  sha256sum -c "nabi-vm-$nabi_release.tar.sha256"
  diff -u <(LC_ALL=C sort "nabi-vm-$nabi_release.files.txt") \
    <(tar -tf "nabi-vm-$nabi_release.tar" | sed '/\/$/d' | LC_ALL=C sort)
  install -d "$HOME/nabi-data/releases"
  mkdir "$HOME/nabi-data/releases/$nabi_release"
  tar -xf "nabi-vm-$nabi_release.tar" -C "$HOME/nabi-data/releases/$nabi_release"
)
cd "$HOME/nabi-data/releases/$nabi_release"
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

### 환경 파일과 기동

`NABI_OPERATOR_ENV`는 개발자 계정이 관리하는 권한 `600`의 환경 파일을 가리킨다. `NABI_DATA_UID`·`NABI_DATA_GID`는 호스트 Collector 계정의 숫자 ID로 설정한다. Spark Master·Worker·Driver의 빌드 계정과 실행 ID에 같은 값을 사용한다. `NABI_API_UID`·`NABI_API_GID`는 Backend의 별도 비특권 계정으로 설정한다. Compose는 읽기 전용 Serving·FAISS 마운트에 접근하도록 Backend에 `NABI_DATA_GID`를 보조 그룹으로 부여한다. 최초 VM 검증은 VM의 루프백에서 수행한다. UI가 동일 Origin에서 Backend를 프록시한다.

```bash
install -d -m 0700 "$HOME/nabi-data"
export NABI_OPERATOR_ENV="$HOME/nabi-data/data-permissions.env"
(umask 077 && touch "$NABI_OPERATOR_ENV")
chmod 600 "$NABI_OPERATOR_ENV"
"${EDITOR:-vi}" "$NABI_OPERATOR_ENV"
```

환경 파일의 초기 값은 다음과 같다. Spark Worker는 순차 시험의 기본 2코어·1 GiB를 명시한다. UID/GID는 대상 VM의 실제 값으로 바꾼다. AI 사설 연결을 확인할 때 주소와 토큰을 파일 안에 직접 입력한다. 기존 토큰은 두 서비스를 연결할 운영 세션에서만 사용한다.

```dotenv
# 아래 경로는 위에서 생성한 NABI_VM_DATA의 실제 값으로 바꾼다.
NABI_DATA_UID=<Collector의 숫자 UID>
NABI_DATA_GID=<Collector의 숫자 GID>
NABI_SPARK_IMAGE=nabi-spark-dev:permissions-candidate
NABI_BACKEND_IMAGE=nabi-backend:permissions-candidate
NABI_SPARK_DATA_DIR=/data/nabi-permissions-<검증 ID>
NABI_SPARK_WORKER_CORES=2
NABI_SPARK_WORKER_MEMORY=1g
NABI_SERVING_DATA=/data/nabi-permissions-<검증 ID>/serving
NABI_SEARCH_DATA=/data/nabi-permissions-<검증 ID>/indexes
NABI_API_UID=<별도 Backend의 숫자 UID>
NABI_API_GID=<별도 Backend의 숫자 GID>
NABI_API_BIND_IP=127.0.0.1
NABI_API_PORT=18092
NABI_WEB_BIND_IP=127.0.0.1
NABI_WEB_PORT=18093
NABI_WEB_ALLOW_DEMO=false
NABI_API_AI_ORIGIN=
NABI_AI_TOKEN=
```

```bash
: "${NABI_COMPOSE_PROJECT:?기존 프로젝트명 또는 격리 검증용 이름을 설정}"
nabi_compose=(docker compose --env-file "$NABI_OPERATOR_ENV" -p "$NABI_COMPOSE_PROJECT" \
  -f infra/spark/compose.yaml -f infra/backend/compose.yaml -f infra/web/compose.yaml)
"${nabi_compose[@]}" config --quiet
"${nabi_compose[@]}" build spark-master backend frontend
docker build -t nabi-search:1.14.3 infra/search
docker image inspect --format '{{.RepoTags}} {{.Os}}/{{.Architecture}}' \
  nabi-spark-dev:permissions-candidate nabi-search:1.14.3 nabi-backend:permissions-candidate nabi-web:0.1.0
mountpoint -q "$NABI_VM_DISK" && "${nabi_compose[@]}" up -d --no-build --wait --wait-timeout 60
"${nabi_compose[@]}" ps
curl -fsS http://127.0.0.1:18088/json/
curl -fsS http://127.0.0.1:18092/health
curl -fsS http://127.0.0.1:18093/healthz
curl -i http://127.0.0.1:18093/ready
```

운영 계정은 부팅 후에도 같은 `/data` 마운트를 확인하고 이 수동 CLI를 실행한다. 이미지는 `linux/amd64`, Spark Worker는 `ALIVE`, Backend·Vue의 health는 HTTP 200을 기대한다. Serving을 게시하기 전 `/ready`의 503은 데이터 미준비 상태다. 웹의 운영 이미지에서 합성 표시를 확인하려면 별도 검증 프로젝트에 합성 모드를 적용한다. [Spark](spark/README.md) · [FAISS](search/README.md) · [Backend](backend/README.md) · [Vue](../web/README.md)

### Linux 게시 파일 권한

Collector는 Spark와 같은 숫자 UID/GID로 실행한다. Spark가 `0600` Bronze를 읽고, Worker의 Executor와 Driver가 같은 Silver·체크포인트를 사용할 수 있어야 한다. Spark 이미지 빌드와 Compose를 같은 환경 파일로 실행한다. 비특권 계정이 등록됐는지 다음과 같이 확인한다.

```bash
id "$NABI_DATA_ACCOUNT"
"${nabi_compose[@]}" exec -T spark-driver id
"${nabi_compose[@]}" exec -T spark-worker id
"${nabi_compose[@]}" exec -T backend id
```

| 데이터 | 쓰기와 읽기 | 신규 경로 권한 |
|---|---|---|
| Bronze 및 수집 완료 기록 | 호스트 Collector가 쓰고 같은 UID의 Spark가 읽는다. | 임시 파일과 최종 JSONL `0600` |
| Silver·체크포인트 | Spark Driver와 Executor 및 같은 UID의 운영 점검 작업 | 배치 디렉터리와 체크포인트 루트 `0700` |
| 임베딩 상태·사건 카탈로그·Gold | Spark 작업이 공유하는 작성자 영역 | 개인 루트·staging `0700`, 상태 JSON·포인터 `0600` |
| FAISS·Serving | 작성자는 Spark 또는 같은 UID의 FAISS CLI다. Backend는 데이터 GID로 조회한다. | 비공개 staging `0700`, 게시 디렉터리 `0750`, 공개 파일과 포인터 `0640` |

FAISS·Serving은 같은 파일시스템의 비공개 staging에서 파일을 완성하고 권한을 설정한 후 디렉터리를 이름 변경한다. 정상 세대의 검증을 마친 뒤 포인터를 교체한다. Backend는 최종 두 경로를 읽기 전용으로 마운트한다. 현재 정상 세대가 있다면 다른 데이터의 경로나 포인터를 변경하기 전에 이전 컨테이너 프로젝트명, 배포 디렉터리, 이미지 ID와 포인터를 운영 기록에 보존한다.

검증 데이터 경로는 새로 만든다. 유지보수 시간에 기존 Compose 프로젝트의 서비스와 이미지 구성을 활용할 수 있다. 기존 서비스와 병행을 선택하면 격리 프로젝트 이름과 별도 루프백 포트를 사용하고 `NABI_SPARK_UI_PORT`, `NABI_API_PORT`, `NABI_WEB_PORT`와 상태 확인 URL을 맞춘다. 기존 `root:root` 배치와 체크포인트는 보존한다. 이미 승인된 Bronze를 검증 경로로 가져오는 경우, Collector 계정이 읽을 수 있는 파일만 대상으로 원래 디렉터리 구조와 해시를 유지하고 새 Silver·체크포인트 쌍으로 재생한다. 기존 체크포인트를 다른 출력에 연결하면 바인딩 검증이 거절한다. 기존 임베딩·카탈로그는 운영 경로에 보존한다.

FAISS·Serving을 게시한 경우 다음 읽기 검사를 실행한다. VM의 역할별 증거가 필요하면 별도 비인가 테스트 UID/GID에서 같은 게시 경로 접근 실패도 확인한다.

```bash
"${nabi_compose[@]}" exec -T backend python -c 'from pathlib import Path; print(Path("/nabi/serving/current.json").is_file(), Path("/nabi/search/current.json").is_file())'
"${nabi_compose[@]}" exec -T backend python -c 'from pathlib import Path; import json; assert all(json.loads(Path(path).read_bytes())["current"] for path in ("/nabi/serving/current.json", "/nabi/search/current.json"))'
curl -i http://127.0.0.1:18093/ready
```

독립 권한 수용에는 새 경로의 Mock Collector 파일과 기존 Spark 이미지로 수행하는 Silver 재개까지면 충분하다. 이 단계에는 AI 요청이 없다. 검색·Serving은 운영 승인을 받은 입력과 현재 운영 A5000을 사용할 수 있을 때 같은 방식으로 확인한다. Mac Linux 검증의 별도 합성 fixture와 Mock AI는 회귀 시험용이다.

롤백 시 격리 프로젝트의 잡을 끝내고 `"${nabi_compose[@]}" stop`으로 해당 프로젝트만 멈춘다. 기존 릴리스 디렉터리에서 기존 프로젝트명·환경 파일·이미지 태그로 `docker compose --env-file "$NABI_PREVIOUS_ENV" -p "$NABI_PREVIOUS_PROJECT" -f infra/spark/compose.yaml -f infra/backend/compose.yaml -f infra/web/compose.yaml up -d --no-build --wait`를 실행한다. 이 명령은 쉘에 다른 릴리스의 데이터 경로나 이미지 환경값이 들어 있지 않은 세션에서 사용한다. 기존 데이터·체크포인트·Serving/FAISS 포인터와 `/ready` 상태를 다시 대조한다.

## 수동 실행 순서와 복구

1. **수집.** 승인된 실제 출처를 쓸 때는 Collector 최신 실행 문서에서 수집 날짜와 안정적인 ID를 설정한다. 당시 정책뉴스 과거 조회는 20/34 사용·14회 잔여 상태로 추가 요청을 중지한다. 같은 실행의 재시도는 같은 ID를 유지한다. 이 검증에서 Collector는 수동 CLI를 기준으로 한다. [Collector](../collectors/README.md)
2. **Silver.** 기본 Streaming 실행은 60초 트리거를 사용한다. 배포 검증이나 제어된 소량 처리에서는 `--available-now`로 처리하고 종료한다. 이전과 같은 경로의 체크포인트로 다시 시작한다. [Spark 잡·체크포인트](spark/README.md)
3. **임베딩과 사건.** Pending 소비자를 별도로 실행해 대기·오류·재처리 건수를 확인한다. 이전 정책뉴스 큐의 권리 상태 점검은 당시 검증에 한정된다. 합성 전체 경로에서 Mock 모델을 사용할 수 있다. 실제 A5000 배치 연결 시험은 `--dataset mock --inference-mode cuda`로 권리와 모델 모드를 구분한다. [AI 계약과 검증](ai/README.md)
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

## A5000 사설 연결 및 AMD64 수용 검증

A5000의 `nabi-ai-gpu:2915944`는 Linux AMD64에서 healthy이며 고정 revision으로 실제 CUDA 추론을 통과했다. 현재 서비스는 `localhost:18091`에 바인딩돼 있다. VM 연동 시 개발자가 먼저 승인된 LAN 또는 WireGuard 주소와 VM의 사설 경로를 확인한다. 승인된 VM 출발지에서만 접속할 수 있는 정책을 적용한 뒤 A5000의 기존 Compose 프로젝트와 환경 파일에서 `NABI_AI_BIND_IP`를 승인된 사설 인터페이스 주소로 지정한다. Docker 게시 포트는 적용 중인 방화벽 방식에 맞춰 실제 접근을 검증한다. [GPU 실행 증거](ai/README.md#실제-amd64-gpu-검증) · [Docker 방화벽 동작](https://docs.docker.com/engine/network/packet-filtering-firewalls/)

개발자가 사설 링크 설정 후 각 호스트에서 주소·경로·리스너를 확인한다. A5000에서는 동일 승인 이미지 태그, 기존 Compose 프로젝트와 모델 볼륨으로 서비스 설정을 적용한다. 외부 공개 포트와 인터넷 포트포워딩은 사용하지 않는다.

VM과 연결할 때만 A5000 호스트에서 변경된 사설 바인딩을 기존 Compose 프로젝트에 적용하고 18091의 리스너를 대조한다. 이미지와 Named Volume은 재사용한다.

```bash
export NABI_AI_GPU_IMAGE=nabi-ai-gpu:2915944
docker compose --env-file "$NABI_AI_ENV_FILE" -f infra/ai/compose.yaml --profile gpu \
  up -d --no-build --no-deps --wait --wait-timeout 200 ai-gpu
ss -ltn '( sport = :18091 )'
```

데이터 처리 VM에서 승인된 사설 IP를 `NABI_AI_PRIVATE_IP`에 넣고 경로와 Ready 응답을 확인한다.

```bash
ip -br addr
ip route get "$NABI_AI_PRIVATE_IP"
curl -fsS --connect-timeout 3 "http://$NABI_AI_PRIVATE_IP:18091/ready"
```

데이터 처리 VM 환경 파일의 `NABI_API_AI_ORIGIN`을 확인된 사설 URL로, `NABI_AI_TOKEN`을 A5000 API와 동일한 토큰으로 설정한다. 토큰은 권한 `600` 파일에서만 관리하며 명령 기록과 로그에는 값이 남지 않게 한다. Backend에 변경된 환경을 적용하고 컨테이너 내부에서 Ready 응답을 확인한다.

```bash
"${nabi_compose[@]}" up -d --no-build --no-deps --wait backend
"${nabi_compose[@]}" exec -T backend python -c 'import os, urllib.request; print(urllib.request.urlopen(os.environ["NABI_API_AI_ORIGIN"].rstrip("/") + "/ready", timeout=5).status)'
```

### 격리된 수집·Streaming·GPU 시험

기존 Collector 실행 환경의 Python 3.14.7 절대 경로를 `NABI_COLLECTOR_PYTHON`에 지정한다. Collector를 Spark 이미지에 설정한 UID/GID의 호스트 계정으로 실행한다. [Collector 실행](../collectors/README.md)

```bash
test "$(id -u):$(id -g)" = "$NABI_DATA_UID:$NABI_DATA_GID"
umask 077
nabi_collector="${NABI_COLLECTOR_PYTHON:?기존 Collector Python 경로를 설정}"
"$nabi_collector" --version
nabi_smoke="verification/vm-$(date -u +%Y%m%d%H%M%S)"
mkdir -p "$NABI_VM_DATA/$nabi_smoke"
(
  cd collectors
  "$nabi_collector" -m nabi_collector --source mock --collection-id vm-demo-001 \
    --data-dir "$NABI_VM_DATA/$nabi_smoke"
)
nabi_spark=("${nabi_compose[@]}" exec -T spark-driver spark-submit --properties-file /opt/nabi/spark-defaults.conf)
"${nabi_spark[@]}" /opt/nabi/jobs/streaming/bronze_to_silver.py \
  --bronze-root "/nabi/data/$nabi_smoke/bronze/v1" --silver-root "/nabi/data/$nabi_smoke/silver" \
  --checkpoint-root "/nabi/data/$nabi_smoke/checkpoints" --dataset mock --available-now
```

정상 증거는 `vm-demo-001.jsonl`과 완료 기록, 해당 경로에 생성된 Silver 배치·체크포인트, 재실행 시 동일 문서 ID다. 동일 주소를 Spark Driver에도 사용해 이 합성 Pending의 CUDA 임베딩을 확인한다. 다음 토큰 입력은 현재 서브셸의 Spark 호출에만 사용한다.

```bash
(
  read -r -s -p 'A5000 공유 토큰: ' NABI_AI_TOKEN
  printf '\n'
  export NABI_AI_TOKEN
  "${nabi_compose[@]}" exec -T -e NABI_AI_TOKEN spark-driver spark-submit \
    --properties-file /opt/nabi/spark-defaults.conf /opt/nabi/jobs/embedding_pending.py \
    --silver-root "/nabi/data/$nabi_smoke/silver" --state-root "/nabi/data/$nabi_smoke/embeddings" \
    --dataset mock --inference-mode cuda --endpoint "http://$NABI_AI_PRIVATE_IP:18091"
)
find "$NABI_VM_DATA/$nabi_smoke/embeddings/v1/mock/cuda" -name '*.json' -print
```

성공 건수와 `cuda` 상태 파일의 고정 모델 revision·1,024차원을 확인한다. 이 시험은 실제 GPU 호출을 합성 입력으로 검증한다. 전체 서비스 검증에는 사건 맥락이 포함된 기존 검증 fixture와 [합성 MVP 절차](#mac-종단간-재현)의 스테이지 순서를 사용한다. 네이티브 Linux에서는 게시 후 Backend 컨테이너의 읽기와 Ready 상태를 확인한다. 자동 스크립트의 Mock 모델 결과와 위 A5000 상호 연결 결과는 별도 증거로 남긴다.

### 게시·조회·복구 수용 기준

승인된 입력으로 Gold 및 산업·검색 스냅샷을 생성한 뒤 FAISS와 Serving을 게시한다. `NABI_APPROVED_SEARCH_SNAPSHOT`은 `/nabi/data` 아래에서 검증된 검색 스냅샷 경로이며 `jobs.batch.build_faiss`의 컨테이너에서도 같은 마운트 경로를 사용한다. Serving 게시에는 해당 Gold·카탈로그·산업 세대의 설정별 경로를 사용한다. [Gold 게시 설정](../docs/SPARK_BATCH.md) · [산업 매핑 재현](../docs/EVENT_INDUSTRY.md) · [Serving 게시](backend/README.md)

```bash
docker run --rm --network none --user "$NABI_DATA_UID:$NABI_DATA_GID" \
  --mount "type=bind,source=$PWD/analysis,target=/workspace/analysis,readonly" \
  --mount "type=bind,source=$PWD/ai,target=/workspace/ai,readonly" \
  --mount "type=bind,source=$PWD/jobs,target=/workspace/jobs,readonly" \
  --mount "type=bind,source=$NABI_VM_DATA,target=/nabi/data" \
  nabi-search:1.14.3 python -B -m jobs.batch.build_faiss \
  --snapshot "$NABI_APPROVED_SEARCH_SNAPSHOT" --index-root /nabi/data/indexes
curl -i http://127.0.0.1:18093/ready
curl -i 'http://127.0.0.1:18093/api/v1/events?limit=1'
"${nabi_compose[@]}" logs --tail=100 spark-master spark-worker spark-driver backend frontend
```

게시 후 [읽기 권한](#linux-게시-파일-권한)을 확인하고 `/ready` 200, 웹과 API 응답의 같은 Serving 세대, 검색의 문서 ID·리비전 일치를 확인한다. 새 유입·게시 작업이 없는 검증 시점에 현재 Serving의 `active` 참조와 문서·사건 ID를 저장하고 아래와 같이 재시작한다. 동일 베이스 경로와 체크포인트로 재개해 세대·파일 수·문서·사건 ID를 대조한다. GPU 연결 실패 시 일반 사건 조회와 의미 검색의 상태를 각각 확인한다. 토큰·헤더·원문 없이 서비스별 로그와 HTTP 상태를 기록한다.

```bash
nabi_before="$(mktemp)"
nabi_after="$(mktemp)"
curl -fsS http://127.0.0.1:18093/ready > "$nabi_before"
"${nabi_compose[@]}" restart spark-driver backend frontend
mountpoint -q "$NABI_VM_DISK" && "${nabi_compose[@]}" up -d --no-build --wait --wait-timeout 60
curl -fsS http://127.0.0.1:18093/ready > "$nabi_after"
python3 - "$nabi_before" "$nabi_after" <<'PYTHON'
import json
import sys

with open(sys.argv[1]) as before, open(sys.argv[2]) as after:
    generation = json.load(before)["active"]
    assert generation and generation == json.load(after)["active"]
print("Serving generation and references match")
PYTHON
```

[P0 10개 조건](../docs/01_PRD.md#d30-필수-완료-기준-p0)은 [개발 진행 장부](../docs/DEVELOPMENT_STATUS.md)에서 확인한다. 정책뉴스의 `ApproveDate`, 응답 건수·누락, 임베딩 이용 범위는 [제공기관 질의](../docs/POLICY_NEWS_INQUIRY.md)의 확인 대기 상태다. 승인 예산 34회 중 20회 사용, 14회 잔여이며 추가 호출을 중단한다. [출처 등록부](../docs/SOURCE_REGISTRY.md)
