# 로컬 Spark 검증 환경

PySpark 4.1.4 배포본은 Spark 4.1.4와 Py4J를 함께 사용한다. 이 문서의 명령으로 기존 Bronze v1 회귀 테스트, Compose Standalone, Bronze → Silver 운영 잡의 재시작을 각각 재현할 수 있다.

## macOS ARM64

저장소 루트에서 실행한다. `.data/spark-dev/`에 Python, 가상환경, Java, 캐시를 두고 Collector의 Python 3.14.7은 기존 환경에서 사용한다.

```sh
nabi_runtime="$(pwd -P)/.data/spark-dev"
export UV_PYTHON_INSTALL_DIR="$nabi_runtime/python"
export UV_CACHE_DIR="$nabi_runtime/uv-cache"
uv python install --no-bin 3.12.16
uv venv --python 3.12.16 --no-python-downloads "$nabi_runtime/.venv"
uv --no-config pip install --index-url https://pypi.org/simple \
  --python "$nabi_runtime/.venv/bin/python" -r infra/spark/requirements-dev.txt
```

[Temurin 17.0.21.1+2 릴리스](https://github.com/adoptium/temurin17-binaries/releases/tag/jdk-17.0.21.1%2B2)의 `OpenJDK17U-jdk_aarch64_mac_hotspot_17.0.21.1_2.tar.gz`를 받는다. SHA-256 `2a88ccb044a8fb00957be93245da6357c11b55717511509d147cbcc5d93b2109`를 확인하고 `$nabi_runtime/jdk/`에 압축을 푼다.

```sh
cd collectors
env -u NABI_POLICY_NEWS_END_POINT -u NABI_POLICY_NEWS_SERVICE_KEY \
  -u NABI_DATA_DIR -u PYTHONPATH -u PYTEST_ADDOPTS -u PYTEST_PLUGINS \
  -u SPARK_HOME -u SPARK_CONF_DIR -u PYSPARK_SUBMIT_ARGS \
  JAVA_HOME="$nabi_runtime/jdk/jdk-17.0.21.1+2/Contents/Home" \
  PYSPARK_PYTHON="$nabi_runtime/.venv/bin/python" \
  PYSPARK_DRIVER_PYTHON="$nabi_runtime/.venv/bin/python" \
  SPARK_LOCAL_IP=127.0.0.1 PYTHONDONTWRITEBYTECODE=1 \
  PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 LC_ALL=en_US.UTF-8 \
  "$nabi_runtime/.venv/bin/python" -B -m pytest -q -rs -p no:cacheprovider tests
```

Spark의 Py4J 게이트웨이는 로컬 루프백 소켓으로 JVM과 통신한다. 테스트는 `local[2]` 세션에서 명시 스키마와 UTC를 적용하고 Streaming 쿼리와 세션을 종료한다. 샌드박스가 루프백 바인딩을 제한한다면 승인된 테스트 환경에서 동일 명령을 사용한다.

## Linux Docker

빌드 문맥은 `infra/spark`로 제한한다. 실행 시 Collector 코드를 읽기 전용으로 마운트하고 컨테이너 외부 네트워크 없이 Spark 테스트 2개를 실행한다. Java는 Debian의 OpenJDK 17로 제공된다.

```sh
docker build --tag nabi-spark-dev:4.1.4 infra/spark
docker run --rm --network none \
  --mount "type=bind,source=$(pwd -P)/collectors,target=/workspace/collectors,readonly" \
  nabi-spark-dev:4.1.4
```

Linux ARM64에서 Python 3.12.16, OpenJDK 17.0.21.1, PySpark 4.1.4로 테스트 2개가 통과했다. 실제 빌드에서 확인한 베이스 이미지 digest는 `sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64`다. Linux AMD64와 운영 VM은 후속 확인 항목이다.

## Compose Standalone 검증

Master는 `spark://spark-master:7077`에서 Driver의 애플리케이션 제출과 Worker의 등록을 받는다. Worker는 할당받은 CPU·메모리에서 Executor JVM을 시작한다. Driver 컨테이너에서 `spark-submit`을 client 모드로 실행하면 Driver가 그 컨테이너에서 계획을 만들고 Executor에 task를 보낸다. Python task는 Executor가 시작한 Python worker에서 실행된다. 제출과 실행에는 같은 이미지의 Python 3.12.16을 사용한다. 독립 Collector는 기존 Python 3.14.7에서 파일을 게시한다.

기본 Worker는 2 cores·1 GiB를 광고하고, Executor는 1 core·512 MiB, Driver는 768 MiB를 사용한다. `NABI_SPARK_WORKER_CORES`, `NABI_SPARK_WORKER_MEMORY`로 Worker 자원을 조절할 수 있다. Spark RPC는 Compose 내부 네트워크를 사용한다. Master UI의 호스트 바인딩은 Mac 루프백의 `127.0.0.1:18088`이며 `NABI_SPARK_UI_PORT`로 바꿀 수 있다. Worker UI와 실행 중인 애플리케이션 UI는 내부 서비스 네트워크에 있다.

저장소 루트에서 실행한다.

```sh
export NABI_DATA_UID="$(id -u)" NABI_DATA_GID="$(id -g)"
mkdir -p .data/spark-standalone
docker compose -f infra/spark/compose.yaml build spark-master
docker compose -f infra/spark/compose.yaml config --quiet
NABI_COLLECTOR_PYTHON=/absolute/path/to/collector/.venv/bin/python \
  bash infra/spark/verify_standalone.sh

docker compose -f infra/spark/compose.yaml ps
docker compose -f infra/spark/compose.yaml port spark-master 8080
docker compose -f infra/spark/compose.yaml logs spark-master spark-worker
docker compose -f infra/spark/compose.yaml stop
```

기본 호스트 데이터 경로는 `.data/spark-standalone/`이다. `NABI_SPARK_DATA_DIR`로 별도 경로를 지정할 수 있다. Driver와 Worker는 사전에 생성한 이 경로를 같은 컨테이너 경로 `/nabi/data`에 마운트한다. Spark 이미지의 계정과 Compose 사용자는 `NABI_DATA_UID`·`NABI_DATA_GID`를 공유한다. 로컬 검증 스크립트의 쓰기 ID는 명령을 실행하는 호스트 계정이므로 같은 값으로 이미지를 빌드한다. 환경별 배포 절차는 [Linux 게시 파일 권한](../README.md#linux-게시-파일-권한)을 따른다. 검증 스크립트는 실행별 폴더에서 아래 순서를 확인한다.

1. 기존 Collector로 첫 Mock Bronze v1을 게시하고, Spark Batch가 명시 스키마로 2건을 읽는지 확인한다.
2. Structured Streaming의 AvailableNow 트리거로 첫 파일 2건을 Parquet에 쓴다. 실제 Executor에서 Python 버전과 호스트를 확인한다.
3. 두 번째 Mock 파일을 게시하고 Master·Worker·Driver 컨테이너를 재시작한다. 같은 체크포인트로 새 파일 2건만 처리되는지 확인한다.
4. 입력을 추가하지 않고 다시 제출해 입력 0건, 출력 4건을 확인한다. 실행별 로그, Parquet, 체크포인트는 호스트에 남는다.

이 검증의 Parquet는 Standalone 구성 확인용이다. 실제 정제·문서 중복 제거의 재현 명령은 아래 운영 잡을 사용한다. Windows VMware의 Linux AMD64 환경은 후속 검증 대상이다.

## Bronze → Silver 운영 잡

이미 빌드한 이미지와 Compose 설정을 사용한다. 아래 예시에서 `/nabi/data/input/bronze/v1`은 호스트 저장 경로 아래의 Collector 게시 루트다. Worker와 Driver가 같은 위치에서 파일을 읽을 수 있어야 한다. 주기 실행은 60초마다 새 게시 파일을 확인한다. `--available-now`를 붙이면 제출할 때 가용한 파일을 처리하고 종료한다. 실데이터 기본 정제에는 추론 자격 증명이 필요하지 않다.

```sh
docker compose -f infra/spark/compose.yaml up -d --no-build --wait
docker compose -f infra/spark/compose.yaml exec -T spark-driver spark-submit \
  --properties-file /opt/nabi/spark-defaults.conf \
  /opt/nabi/jobs/streaming/bronze_to_silver.py \
  --bronze-root /nabi/data/input/bronze/v1 \
  --silver-root /nabi/data/output/silver \
  --checkpoint-root /nabi/data/checkpoints --dataset real
```

별도 합성 데이터에서 실제 운영 코드를 시험하려면 `bash infra/spark/verify_silver.sh`를 실행한다. 이 명령은 로컬 Compose의 Driver를 재시작하므로 해당 Driver에 실행 중인 작업이 없는 개발 환경에서 실행한다. 여러 파일 사이의 논리 중복, 타입 오류와 결측, 정정 파일, Silver 게시 후 Spark 커밋 전의 주입 장애를 재현한다. 체크포인트에 연결된 출력을 바꾸면 거절되고, 원래 출력으로 재개하고 새 입력 없이 다시 실행하면 확정 배치와 문서 수가 유지된다. `.data/spark-standalone/verify-silver.*/`에 배치 로그와 집계, 검증 JSON을 보존한다. [운영 데이터 계약](../../contracts/silver/bronze_to_silver_v1.md)

| 학습 개념 | 코드와 관찰 지점 |
|---|---|
| DataFrame과 명시적 스키마 | `readStream.schema`로 JSONL 한 줄을 읽고 `decode_bronze`가 봉투의 실제 타입과 출처 규칙을 검사한다. 유효 행의 컬럼 타입도 고정한다. JSON 파서가 숫자를 문자열로 바꾸거나 실패 행을 버리는 경우를 피한다. |
| 파일 Source와 Micro-batch | Collector가 게시한 `*.jsonl`을 Spark 파일 Source가 발견한다. `foreachBatch`는 그 구간의 DataFrame과 배치 번호를 Driver로 전달한다. 각 배치 안의 검증·정렬·쓰기 태스크는 Executor가 실행한다. |
| Transformation, Action, Parquet | `select`, `where`, `join`은 변환 계획을 구성한다. `collect`와 `write.parquet`가 계획을 실행한다. 같은 배치의 검증 결과를 여러 출력이 공유하므로 해당 DataFrame을 일시 캐시한다. 확정 디렉터리가 문서·계보·격리·Pending·지표의 게시 단위다. |
| Checkpoint와 멱등성 | Spark `offsets/`는 입력 진행 상황, `commits/`는 끝난 배치를 기록한다. 중단된 `foreachBatch`는 동일 배치 번호로 재실행될 수 있다. 잡은 원자적으로 게시한 배치를 찾으면 다시 쓰지 않는다. 검증에서 장애 직후 `commits/1`이 비어 있고 재개 뒤 생기는 것을 확인한다. |
| Event time과 Watermark | 발생·게시·수집·처리 시각은 서로 다른 컬럼이다. Watermark는 이벤트 시간 지연을 고려해 스트리밍 상태 유지 범위를 정하는 수단이다. 실제 정책뉴스 시각과 지연을 확인한 뒤 적용 여부 및 분석 창을 정한다. 현행 잡에는 watermark가 없다. |
| Stateful deduplication | Spark 체크포인트는 파일 발견 상태를, Silver의 Parquet 이력은 문서 리비전을 구분한다. 같은 배치 안에서는 `row_number`, 이전 배치와는 리비전 키 비교로 중복을 표시한다. Spark State Store의 시간 제한 중복 제거는 사용하지 않는다. 이력 스캔 비용은 표본 확대 시 측정한다. |
| Medallion과 계보 | Bronze의 봉투와 원본을 보존하고 Silver에서 정제한다. 수집 ID·파일 URI·행 해시와 관측 시각으로 정제 행 및 중복을 원본까지 추적한다. 후속 Gold가 사건·산업·점수를 집계한다. |
| 외부 AI 장애 복구 | Spark는 영속 Pending만 생성한다. 후속 소비자가 문서 리비전과 모델 설정을 포함한 멱등 키를 사용해 재시도하고, 결과의 영속 기록 뒤 완료를 표시한다. 실제 HTTP 장애와 결과 중복 방지 검증은 AI 연동 작업에 포함한다. [AI 계약 초안](../../contracts/ai/embedding_v1.md) |

### 레지스트리 이미지 기반 Job 실행

운영용 Spark Driver는 이미지가 포함한 코드와 기존 절대 데이터 경로를 사용한다. Compose 시작 후 Cron이 AvailableNow와 필요한 Batch를 실행하고, 동일 잠금·체크포인트를 사용하는 단발 Job도 지원한다. 기존 개발용 Compose와 수동 spark-submit 재현을 보존한다. [운영 Compose 및 실행 순서](../ops/README.md) · [체크포인트 복구](../../docs/REAL_PIPELINE_OPERATIONS.md#기동-실행과-장애-복구)
