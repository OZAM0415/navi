# AI 추론 서버 개발과 배포

Mac M4가 소스와 Git의 기준이다. 개발자가 Ubuntu 24.04 LTS / RTX A5000 서버에 승인된 파일을 전송하고 빌드·검증한다. Windows VMware Linux VM은 Collector·Spark·Bronze/Silver/Gold·FAISS·FastAPI·Vue를 실행한다. 변수의 실제 서버 값은 운영 현장에서 확인한다. [운영 ADR](../../docs/adr/0003-ai-deployment-boundary.md) · [내부 API 계약](../../contracts/ai/embedding_v1.md)

## 런타임 후보와 선택 근거

| 후보 | 선정 근거와 검증 상태 |
|---|---|
| Python 3.12.16, Docker `python:3.12.16-slim-bookworm` | Mac/Spark에서 쓰던 해석기 버전과 맞추되 AI 패키지는 독립 환경으로 관리한다. Ubuntu 24.04는 호스트이며 Python 이미지의 Debian은 컨테이너 사용자 공간이다. 현재 운영 호스트의 CPU 아키텍처는 x86_64로 확인했다. [Python Docker 이미지](https://hub.docker.com/_/python) |
| PyTorch 2.11.0+cu128 / CUDA 12.8 | 공식 wheel 인덱스에 CPython 3.12의 Linux x86_64 wheel이 있다. Mac CPU 후보는 PyPI의 2.11.0 macOS ARM64 wheel이다. RTX A5000은 Compute Capability 8.6이다. Linux Driver는 CUDA 12.8 GA 기준 570.26 이상을 초기 호환성 기준으로 보고 실제 승인된 드라이버와 CUDA 커널로 검증한다. `nvidia-smi`의 CUDA 표시는 드라이버 지원 범위이며 wheel의 런타임은 `torch.version.cuda`로 본다. [공식 CUDA wheel](https://download.pytorch.org/whl/cu128/torch/) · [Mac wheel](https://pypi.org/project/torch/2.11.0/#files) · [CUDA 드라이버 표](https://docs.nvidia.com/cuda/archive/12.8.0/cuda-toolkit-release-notes/index.html) · [GPU 호환성](https://developer.nvidia.com/cuda/gpus) |
| Transformers 5.12.1, NumPy 2.5.2, Hugging Face Hub 1.5.0 | 모델과 토크나이저를 직접 로드해 BGE-M3의 CLS Dense 출력만 사용한다. NumPy는 Transformers 의존성으로, Hub는 공식 모델을 캐시에 준비하는 데 쓰는 같은 의존성으로 고정한다. [Transformers 5.12.1](https://pypi.org/project/transformers/5.12.1/) · [NumPy 2.5.2](https://pypi.org/project/numpy/2.5.2/) · [Hugging Face Hub 1.5.0](https://pypi.org/project/huggingface-hub/1.5.0/) |
| BAAI/bge-m3 | revision `5617a9f61b028005a4858fdac845db406aefb181`, MIT, 1,024차원. 공식 revision의 PyTorch 파일을 고정하고 `weights_only=True`, `trust_remote_code=False`, 실행 시 로컬 캐시를 사용한다. [모델 카드](https://huggingface.co/BAAI/bge-m3) · [고정 revision과 파일](https://huggingface.co/BAAI/bge-m3/tree/5617a9f61b028005a4858fdac845db406aefb181) · [CLS pooling](https://huggingface.co/BAAI/bge-m3/blob/5617a9f61b028005a4858fdac845db406aefb181/1_Pooling/config.json) |
| FastAPI 0.165.1, Uvicorn 0.52.4 | Python 3.12에서 ASGI 워커 하나가 모델을 시작 시 로딩한다. 운영 AMD64 컨테이너의 서비스 기동과 상태 응답을 확인했다. [FastAPI 릴리스](https://pypi.org/project/fastapi/0.165.1/) · [Uvicorn 릴리스](https://pypi.org/project/uvicorn/0.52.4/) |

FlagEmbedding은 공식 BGE 계열 파이프라인에서 Dense/Sparse/ColBERT·재순위화까지 비교할 때 적합하다. Sentence Transformers는 pooling, Normalize 모듈과 일괄 `encode`를 묶어 배포할 때 적합하다. 이번 서비스는 Dense만 사용하며 각 단계를 직접 재현할 수 있도록 Transformers 한 경로를 선택했다. FastAPI·Uvicorn과 모델 라이브러리의 직접 버전은 빌드 파일에 고정했다. 전체 전이 패키지의 실제 해결 결과와 베이스 이미지 digest는 첫 빌드 뒤 기록한다. [FlagEmbedding](https://github.com/FlagOpen/FlagEmbedding) · [Sentence Transformers](https://sbert.net/docs/sentence_transformer/usage/usage.html)

## Ubuntu에서 읽기 전용 점검

개발자가 승인된 접속 정보로 SSH에 접속해 실행한다. 출력은 OS·아키텍처·장비·버전과 오류 코드만 공유한다.

```sh
cat /etc/os-release
uname -m
dpkg --print-architecture
lscpu
free -h
df -h "$HOME" /var/lib/docker
nvidia-smi --query-gpu=name,uuid,driver_version,memory.total --format=csv
docker version
docker compose version
nvidia-ctk --version
docker info --format '{{json .Runtimes}}'
```

Mac ARM64와 Ubuntu의 실제 CPU 아키텍처는 이미지와 wheel 선택을 결정한다. 서버가 AMD64이면 Mac에서 만들어진 ARM64 이미지 대신 서버에서 소스를 빌드한다. GPU 이름, 실제 VRAM과 Driver 버전은 이 점검 결과로 기록한다.

개발자가 확인한 현재 운영 호스트는 Ubuntu 24.04.5 LTS, `x86_64` / Xen, 8 vCPU, 시스템 RAM 24GB다. RTX A5000의 VRAM은 24,564 MiB이며 Driver 595.91.07, Docker 29.9.2, Compose v5.6.1, NVIDIA Container Toolkit 1.20.1을 사용한다. 초기 4 vCPU·7.7 GiB 출력은 이전 점검 기록으로 보존한다. 현재 배포 시 Docker 저장소와 모델 볼륨의 여유 공간은 `docker info --format '{{.DockerRootDir}}'`와 `df -h`로 확인한다.

기존 컨테이너에서 장치 사용과 LLM 실행은 개발자가 확인했다. `nvidia-smi`의 CUDA 13.2는 Driver의 지원 범위다. 595.91.07은 CUDA 12.8 GA에 대응하는 Linux Driver 570.26보다 최신이므로 NVIDIA 하위 호환성 조건에 해당한다. 개발자는 배포 커밋 `92f9443`에서 AMD64 GPU 이미지 빌드, PyTorch 2.11.0+cu128와 CUDA Runtime 12.8, A5000 인식·행렬 연산, 2.2 GB 모델 캐시와 고정 revision을 확인했다. 당시 서비스는 모델 import에서 UID 조회 오류가 발생해 unhealthy였다. 수정 커밋 `2915944` 재배포 결과는 [실제 AMD64 GPU 검증](#실제-amd64-gpu-검증)에 기록했다. [NVIDIA CUDA 하위 호환성](https://docs.nvidia.com/deploy/cuda-compatibility/latest/why-cuda-compatibility.html) · [CUDA 12.8 릴리스 노트](https://docs.nvidia.com/cuda/archive/12.8.0/cuda-toolkit-release-notes/index.html)

## Ubuntu 설정 변경 절차

이 절의 명령은 운영 변경 승인과 유지보수 시간을 확보한 뒤 개발자가 실행한다. 드라이버 설치·재부팅과 Docker 재시작은 기존 서비스에 영향을 줄 수 있다. Docker가 설치되어 있으면 기존 배포 방식을 먼저 확인한다.

1. Driver가 없거나 호환되지 않을 때 `ubuntu-drivers list --gpgpu`로 후보를 확인하고 승인된 Driver를 설치한다. `sudo ubuntu-drivers install --gpgpu`는 Ubuntu 추천 후보를 설치하는 명령이다. 재부팅이 요구되면 유지보수 시간에 진행하고 `nvidia-smi`를 다시 확인한다. [Ubuntu 공식 NVIDIA Driver 가이드](https://ubuntu.com/server/docs/how-to/graphics/install-nvidia-drivers/)
2. Docker가 없으면 아래처럼 공식 Docker APT 저장소를 구성한다. 배포판의 기존 Docker 패키지가 충돌할 경우 설치를 중지하고 기존 서비스의 전환 절차를 먼저 확인한다. [Docker Engine Ubuntu 설치](https://docs.docker.com/engine/install/ubuntu/)

```sh
sudo apt-get update
sudo apt-get install ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
. /etc/os-release
{
  printf '%s\n' 'Types: deb' 'URIs: https://download.docker.com/linux/ubuntu'
  printf 'Suites: %s\n' "${UBUNTU_CODENAME:-$VERSION_CODENAME}"
  printf '%s\n' 'Components: stable'
  printf 'Architectures: %s\n' "$(dpkg --print-architecture)"
  printf '%s\n' 'Signed-By: /etc/apt/keyrings/docker.asc'
} | sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null
sudo apt-get update
sudo apt-get install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

3. NVIDIA 공식 저장소로 Container Toolkit을 설치한 뒤 Docker 런타임을 구성한다. `nvidia-ctk runtime configure`는 Docker 설정을 갱신하고, 다음 재시작에 반영된다. 마지막 명령은 실제 호스트 Driver가 컨테이너에 노출되는지 확인한다. [Container Toolkit 설치](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html) · [공식 GPU 확인 명령](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/sample-workload.html)

```sh
sudo apt-get install gnupg
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
  | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
  | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
  | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list >/dev/null
sudo apt-get update
sudo apt-get install nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
docker run --rm --runtime=nvidia --gpus all ubuntu:24.04 nvidia-smi
```

Driver는 호스트 커널에서 GPU를 관리한다. CUDA 지원 PyTorch wheel은 컨테이너에 사용자 영역 런타임을 설치한다. Container Toolkit이 Driver 인터페이스와 GPU를 컨테이너에 연결한다. 호스트 전체 CUDA Toolkit이나 호스트 Python 환경을 추가할 필요는 없다. [Compose GPU 장치 지정](https://docs.docker.com/compose/how-tos/gpu-support/)

## 승인된 파일 배포와 실행

전송 대상은 승인된 커밋에 포함된 `ai/`, `infra/ai/`, `contracts/ai/`다. 운영 이미지의 Build Context 허용 목록은 애플리케이션 Python과 요구사항 파일만 받는다. `.env`, API 키, VPN 개인키, 실제 수집 데이터·체크포인트·FAISS 인덱스, 모델 파일·캐시, 가상환경, `.git`, 인계 원본은 배포 대상에서 제외한다.

Mac 기준 저장소 루트에서 개발자가 승인된 커밋과 접속 대상을 입력한다.

```sh
nabi_release="$(git rev-parse --short=12 "$NABI_APPROVED_COMMIT")"
nabi_export="$(mktemp -d)"
git archive --output="$nabi_export/nabi-ai-$nabi_release.tar" "$nabi_release" ai infra/ai contracts/ai
ssh "$NABI_AI_SSH" 'mkdir -p "$HOME/nabi-ai/releases"'
scp "$nabi_export/nabi-ai-$nabi_release.tar" "${NABI_AI_SSH}:nabi-ai/"
```

Ubuntu에서 같은 릴리스 식별자로 새 디렉터리에 펼친다. 최초 실행에서만 템플릿을 복사한다. 권한 600인 환경 파일에 실제 공유 토큰과 승인된 바인딩 주소를 직접 입력한다. 새 이미지에는 커밋을 포함한 고유 태그를 써서 이전 이미지를 보존한다.

```sh
nabi_release='<전송한-릴리스-ID>'
mkdir -p "$HOME/nabi-ai/releases/$nabi_release"
tar -xf "$HOME/nabi-ai/nabi-ai-$nabi_release.tar" -C "$HOME/nabi-ai/releases/$nabi_release"
cd "$HOME/nabi-ai/releases/$nabi_release"
(umask 077 && test -e "$HOME/nabi-ai/ai.env" || (umask 077 && cp infra/ai/.env.example "$HOME/nabi-ai/ai.env"))
export NABI_AI_ENV_FILE="$HOME/nabi-ai/ai.env"
```

환경 파일 변수는 `NABI_AI_TOKEN`, `NABI_AI_GPU_IMAGE`, `NABI_AI_BIND_IP`, `NABI_AI_GPU_PORT`다. 기본 주소는 루프백이다. VM에서 접근해야 할 때만 승인된 LAN 또는 WireGuard 주소를 바인딩하고, 방화벽에서 승인된 출발지만 허용되는지 검증한다. Docker 게시 포트는 호스트 방화벽 구성을 확인해야 한다. 인터넷 포트포워딩 없이 사설 경로를 이용한다. GPU가 여럿이면 실제 A5000의 GPU UUID를 확인하고 승인된 Compose 장치 지정에서 `count` 대신 `device_ids`를 사용한다. [Docker 포트 게시](https://docs.docker.com/engine/network/port-publishing/) · [Docker와 방화벽](https://docs.docker.com/engine/network/packet-filtering-firewalls/) · [GPU 장치 지정](https://docs.docker.com/compose/how-tos/gpu-support/)

```bash
nabi_compose=(docker compose --env-file "$NABI_AI_ENV_FILE" -f infra/ai/compose.yaml --profile gpu)
"${nabi_compose[@]}" config --quiet
"${nabi_compose[@]}" build ai-gpu
"${nabi_compose[@]}" run --rm --no-deps -e HF_HUB_OFFLINE=0 ai-gpu python -B -m ai.model --download
"${nabi_compose[@]}" up -d --no-build --wait --wait-timeout 200 ai-gpu
"${nabi_compose[@]}" ps
"${nabi_compose[@]}" logs --tail 100 ai-gpu
"${nabi_compose[@]}" exec -T ai-gpu python -m pip freeze
bash infra/ai/verify_gpu.sh
```

모델 준비 명령은 별도 승인을 받아 공식 고정 revision의 Dense 파일만 볼륨에 채운다. 이미지에는 코드·라이브러리만 들어간다. 운영 서비스는 오프라인 설정에서 볼륨을 재사용한다. PyTorch에서 보는 CUDA 버전, 실제 이미지 ID와 베이스 digest, 전이 패키지 목록을 검증 기록에 남긴다.

## 기존 캐시를 사용하는 UID 장애 재배포

기존 이미지의 `USER 10001:10001`은 프로세스 권한을 지정했지만 passwd 항목을 만들지 않았다. Python 3.12의 `getpass.getuser()`는 로그인 이름 환경 변수가 비어 있을 경우 passwd를 조회한다. TorchInductor 기본 캐시 경로 계산에서 해당 UID 조회가 실패해 Transformers import가 중단됐다. 새 이미지에는 비특권 `nabi-ai` 계정과 그룹을 UID/GID `10001:10001`로 등록한다. `HOME=/home/nabi-ai`는 passwd의 홈과 일치한다. `XDG_CACHE_HOME`과 TorchInductor·Triton 캐시는 `/tmp/nabi-ai-cache` 아래의 쓰기 가능한 tmpfs를 사용한다. 모델은 `/models/hf`의 기존 Named Volume에서 읽는다. [Python getpass](https://docs.python.org/3.12/library/getpass.html) · [PyTorch 2.11 캐시 코드](https://github.com/pytorch/pytorch/blob/v2.11.0/torch/_inductor/runtime/cache_dir_utils.py) · [Docker 볼륨](https://docs.docker.com/engine/storage/volumes/)

먼저 위의 승인된 릴리스 전송 절차에 따라 새 커밋의 파일을 기존 서버에 배치한다. 이미 운영에 사용한 환경 파일과 같은 Compose 프로젝트 이름을 선택한다. 기본 이름은 `nabi-ai`다. 이전 컨테이너의 모델 볼륨 이름을 확인하고 같은 프로젝트에서 사전 점검을 통과한 뒤 서비스만 재생성한다.

```bash
(
  set -euo pipefail
  export NABI_AI_ENV_FILE="$HOME/nabi-ai/ai.env"
  export COMPOSE_PROJECT_NAME='<기존-Compose-프로젝트명>'
  export NABI_AI_GPU_IMAGE="nabi-ai-gpu:$nabi_release"
  nabi_compose=(docker compose --env-file "$NABI_AI_ENV_FILE" -f infra/ai/compose.yaml --profile gpu)

  nabi_old_container="$("${nabi_compose[@]}" ps -a -q ai-gpu)"
  test -n "$nabi_old_container"
  nabi_cache_volume="$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/models"}}{{.Name}}{{end}}{{end}}' "$nabi_old_container")"
  test -n "$nabi_cache_volume"
  docker volume inspect --format '{{.Name}}' "$nabi_cache_volume"

  "${nabi_compose[@]}" config --quiet
  "${nabi_compose[@]}" build ai-gpu
  bash infra/ai/verify_gpu.sh --preflight
  "${nabi_compose[@]}" up -d --no-build --no-deps --force-recreate --wait --wait-timeout 200 ai-gpu

  nabi_new_container="$("${nabi_compose[@]}" ps -q ai-gpu)"
  test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/models"}}{{.Name}}{{end}}{{end}}' "$nabi_new_container")" = "$nabi_cache_volume"
  bash infra/ai/verify_gpu.sh
  "${nabi_compose[@]}" logs --tail 100 ai-gpu
)
```

`--preflight`는 일회성 컨테이너의 실제 사용자로 passwd, 그룹, 임시 캐시 쓰기, AutoModel/AutoTokenizer import, CUDA 행렬 연산과 기존 모델 파일 읽기를 검사한다. 운영 컨테이너는 같은 볼륨을 오프라인으로 사용하고 로딩·워밍업 뒤에 `/ready`를 연다. 운영 재배포 절차에서 `ai.model --download`는 최초 캐시 마련이나 별도로 승인된 누락 복구에 해당한다. 이미 캐시한 모델을 이 재배포에서 그대로 사용한다.

시작 실패 시 Docker 로그의 `model_unavailable` 이벤트에 `stage`, `exception_type`, `traceback`이 기록된다. 단계는 Torch/Transformers import, 장치 초기화, 토크나이저, 가중치, 워밍업을 구분한다. Traceback은 파일명·함수·줄 번호와 예외 유형만 기록하며 예외 메시지, 절대 경로, 소스 내용, 로컬 변수와 인증 토큰을 출력하지 않는다. `/ready`와 임베딩 API는 기존 오류 코드를 반환한다.

## GPU 검증과 복구

`verify_gpu.sh`는 GPU 이름과 VRAM, PyTorch·CUDA 실제 장치 연산을 확인하고, 서버에 합성 문장으로 단일·배치 요청을 보낸다. 1,024차원·유한값·단위 norm을 검사하고 유사/비유사 코사인 순서, 요청 지연과 처리량을 출력한다. GPU 점유율은 요청 전후 `nvidia-smi` 스냅샷으로 확인하고, 피크가 필요하면 별도 터미널에서 검증 중 `nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv -l 1`을 사용한다. 모델 로그와 실제 데이터 분석 결과는 별도 증거다.

```sh
"${nabi_compose[@]}" exec -T ai-gpu python -c 'from urllib.request import urlopen; print(urlopen("http://127.0.0.1:8000/health").read().decode())'
"${nabi_compose[@]}" exec -T ai-gpu sh -c 'ls -ld /models/hf/hub/models--BAAI--bge-m3/snapshots/*'
"${nabi_compose[@]}" restart ai-gpu
"${nabi_compose[@]}" up -d --no-build --wait --wait-timeout 200 ai-gpu
bash infra/ai/verify_gpu.sh
"${nabi_compose[@]}" logs --tail 100 ai-gpu
```

| 증상 | 확인과 대응 |
|---|---|
| `cuda_unavailable` 또는 `cuda_initialization_failed` | 호스트 `nvidia-smi`, Toolkit 설정, 테스트 컨테이너 순으로 확인한다. GPU 모드가 자동으로 CPU로 바뀌지 않는다. |
| `cuda_out_of_memory` | `nvidia-smi`에서 기존 점유와 사용 VRAM을 비교한다. 승인된 입력 크기나 배치 크기에서 재현한다. CUDA 프로세스의 실제 완료 여부를 확인 후 재시작을 판단한다. |
| `model_files_unavailable` | 캐시 볼륨 경로와 고정 revision, 디스크 여유를 확인한다. 승인된 다운로드 명령을 재실행하면 기존 캐시 항목을 재사용한다. |
| HTTP 401/409 | 공유 토큰을 출력하지 않고 양쪽 주입 여부를 확인한다. `/ready`의 모델 ID·revision·전처리 버전을 요청과 대조한다. |
| HTTP 429/503 또는 연결 실패 | `/ready`, 서비스 로그, VM에서의 승인된 사설 경로를 확인한다. Pending 오류의 재시도 시각과 횟수를 확인한다. |
| 릴리스 롤백 | 승인된 이전 `NABI_AI_GPU_IMAGE`와 해당 릴리스 디렉터리를 선택해 `up -d --no-build --wait ai-gpu`로 다시 올린다. 기존 모델 볼륨을 유지하고 검증 스크립트를 다시 실행한다. |

### 실제 AMD64 GPU 검증

개발자가 Ubuntu AMD64 운영 호스트에 이미지 `nabi-ai-gpu:2915944`를 배포하고 아래 결과를 보고했다. `2915944`와 배포 아카이브 이름의 `29159443aec1`은 동일 커밋이다. 보고된 이미지 태그로 GPU 인프라와 실제 BGE-M3 CUDA 추론의 운영 호스트 검증을 완료했다.

| 확인 항목 | 개발자 보고 결과 |
|---|---|
| 이미지와 컨테이너 | Docker GPU 이미지 빌드·실행 성공, 컨테이너 healthy. UID/GID `10001:10001`, 사용자 `nabi-ai`, 홈 `/home/nabi-ai`, 임시 캐시 쓰기 정상 |
| GPU와 런타임 | NVIDIA RTX A5000, Compute Capability 8.6, NVIDIA Driver 595.91.07, PyTorch `2.11.0+cu128`, CUDA Runtime 12.8, Transformers import 성공 |
| 모델과 캐시 | 기존 BGE-M3 Named Volume 재사용, 가중치 로딩 391/391. 모델 `BAAI/bge-m3`, revision `5617a9f61b028005a4858fdac845db406aefb181`, `preprocessing_version=title-v1`, `inference_mode=cuda`, 1,024차원 |
| 상태와 추론 | `/health`의 `alive`, `/ready`의 `ready`, `bash infra/ai/verify_gpu.sh`의 단일·배치 추론 검증 통과 |
| 코사인 유사도 | 유사 문장 쌍 0.8730491555847867, 비유사 문장 쌍 0.3822088942954042 |
| 소규모 실측 | 85.05 documents/s, 요청 지연 중앙값 16.99 ms, 반복 3회, 보고된 VRAM 사용량 1,375 / 24,564 MiB |

`ai/verify.py`는 합성 문장 단일 요청으로 먼저 확인한 뒤 합성 문장 3개 배치를 3회 순차 요청한다. 처리량은 측정한 배치의 전체 문장 수를 요청 소요 시간 합계로 나눈 값이다. 측정 범위는 해당 루프백 요청과 두 문장 쌍의 유사도 비교에 한정된다. 운영 최대 처리량과 모델 정확도는 별도 평가가 필요하다. [검증 코드](../../ai/verify.py)

AI API는 현재 `localhost:18091`에 바인딩되어 있다. 데이터 처리 VM과의 사설 연결 및 방화벽 설정은 개발자가 수행한다. P0-05의 나머지 증거는 이용 권한을 확인한 실제 수집 데이터의 문서 벡터와 사건 ID다. 운영 서버 간 종단간 검증과 A5000 운영 컨테이너의 재시작 복구도 남아 있다. [개발 진행 장부](../../docs/DEVELOPMENT_STATUS.md#2026-12-06-utc--실제-amd64--a5000-운영-검증)

### 배포 후 공유할 증거

- 호스트 OS·아키텍처, `nvidia-smi`, `docker version`, `docker compose version`, `nvidia-ctk --version`과 `docker info --format '{{json .Runtimes}}'`을 기록한다. 테스트 컨테이너의 `nvidia-smi` 출력도 별도로 남긴다.
- 배포한 Git 커밋, `docker compose build ai-gpu`의 최종 이미지 ID, `docker image inspect <이미지> --format '{{.Id}} {{.Os}}/{{.Architecture}}'` 및 컨테이너의 `pip check`를 공유한다. 캐시의 snapshot 디렉터리에서 모델 revision을 확인한다.
- `verify_gpu.sh`의 실행 결과, 재시작 전후 `/health`, `/ready`, Compose 상태와 `logs --tail 100 ai-gpu`를 공유한다. GPU 이름·VRAM·CUDA 버전, 단일·배치 응답의 1,024차원과 정규화, 지연·처리량, 재시작 후 revision 일치 여부를 포함한다. 원문, 토큰, 접속 주소는 제외한다.

## Mac 검증과 Spark 연동

Mac 검증에서는 승인된 웹 의존성을 전용 가상환경에 설치하고 `dev` 프로필을 실제 빌드·실행했다. Mock에는 토크나이저나 가중치가 필요 없다. 실제 Mac BGE-M3 CPU 검증은 새 전용 가상환경에 Python 3.12.16, PyPI의 `torch==2.11.0`, API 및 모델 요구사항을 설치하고 가중치를 준비하는 별도 승인 작업이다. 해당 실행에서는 `NABI_AI_MODE=cpu`로 지정한다. GPU Dockerfile은 공식 `cu128` 인덱스의 `torch==2.11.0+cu128`을 사용한다.

```sh
docker compose --env-file infra/ai/.env -f infra/ai/compose.yaml --profile dev build ai-dev
docker compose --env-file infra/ai/.env -f infra/ai/compose.yaml --profile dev up -d --no-build --wait ai-dev
docker compose --env-file infra/ai/.env -f infra/ai/compose.yaml --profile dev exec -T ai-dev \
  python -B -m ai.verify --endpoint http://127.0.0.1:8000 --expect mock
```

루프백 Dev 서버에서 `postman collection run ai/tests/postman --env-var synthetic_token=<합성-토큰> --no-report-events`를 실행하면 `/health`, `/ready`, 배치 응답과 잘못된 입력을 재검증한다. 합성 토큰은 현재 로컬 Dev 검증에서 지정한 값이다. Mac 테스트의 실제 소켓 시나리오는 `ai/tests/test_live_http.py`에 있다.

기존 테스트 환경으로 `python -B -m pytest -q -rs ai/tests`를 실행하면 서비스 핵심과 루프백 HTTP 실패·영속 재시도를 검증한다. FastAPI 설치 환경에서는 ASGI 경로 시험도 실행한다. Spark 소비자는 확정된 Mock Pending의 제목을 join한 뒤 Driver에서 전송한다. 실제 데이터 경로는 상태 개수만 읽는다.

```sh
docker compose -f infra/spark/compose.yaml exec -T -e NABI_AI_TOKEN spark-driver spark-submit \
  --properties-file /opt/nabi/spark-defaults.conf /opt/nabi/jobs/embedding_pending.py \
  --silver-root "/nabi/data/$NABI_SILVER_FIXTURE/silver" --state-root /nabi/data/embedding-state \
  --dataset mock --inference-mode cuda --endpoint "http://${NABI_AI_PRIVATE_ENDPOINT}"
```

Driver의 환경에만 공유 토큰을 전달한다. Embedded 상태는 키별 JSON으로 먼저 검증하고 Spark의 Parquet 임베딩·사건 할당은 다음 단계에서 연결한다. 결과 폴더를 Silver와 분리하면 GPU나 HTTP 오류가 Silver 체크포인트를 막지 않는다. 단일 작성자 잠금과 원자적 상태 교체는 중복 저장을 방지한다.

## 코드로 배우는 추론 흐름

- Dockerfile은 이미지의 재현 입력이며 Compose는 실행 컨테이너·GPU·포트·볼륨을 선택한다. Docker Build Context는 데몬에 전달되는 빌드 입력이며, Dockerfile별 허용 목록이 소스와 의존성 파일을 고른다. 영속 볼륨은 컨테이너를 교체해도 모델 파일을 보존한다.
- `ai/model.py`는 Tokenizer로 문자열을 토큰 ID로 만들고 배치의 길이를 맞춘다. PyTorch Tensor가 CPU 또는 CUDA Device로 이동한다. Transformer가 각 위치의 표현을 계산하면 첫 CLS 위치를 Dense 벡터로 선택한다. 동시 배치 제한, 512토큰 상한, CUDA FP16이 초기 메모리 비용을 제한한다.
- `ai/service.py`는 각 벡터를 L2 norm으로 나눠 길이를 1로 맞춘다. 정규화 후 내적이 코사인 유사도가 된다. `ai/verify.py`에서 이 관계를 합성 문장으로 계산하며 Mock에서는 의미 순위를 수용 증거로 쓰지 않는다.
- `ai/consumer.py`는 모델 파일 revision, 전처리 버전과 문서 리비전으로 같은 결과를 식별한다. HTTP 결과가 유실되면 계산이 반복될 수 있으므로 영속 결과가 완료됐는지를 확인한다. 운영 파일은 승인된 커밋으로 전송하고 변경은 Mac에서 검증한 뒤 새 릴리스로 반영한다.

### 레지스트리 이미지와 실제 입력 활성화

GPU 서버에서는 기존 Compose 프로젝트 및 모델 캐시의 정확한 Named Volume을 참조한다. 승인된 사설 연결을 설정한 후 문서·공식 프로파일·질의 용도를 독립적으로 활성화할 수 있다. 각 용도에는 별도 토큰을 사용한다. Mac 합성 응답과 실제 A5000 추론 증거를 별도로 기록한다. [GPU Compose 인계](../ops/README.md#설정과-데이터-경로) · [AI 전송 계약](../../contracts/ai/embedding_v1.md#승인된-실제-입력)
