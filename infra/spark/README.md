# 로컬 Spark 검증 환경

PySpark 4.1.4 배포본은 Spark 4.1.4와 Py4J를 함께 사용한다. 검증 대상은 기존 Collector의 Bronze v1 Batch·Streaming 테스트다. 운영 Standalone과 영속 sink 복구는 별도 작업이다.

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
docker compose -f infra/spark/compose.yaml build spark-master
docker compose -f infra/spark/compose.yaml config --quiet
NABI_COLLECTOR_PYTHON=/absolute/path/to/collector/.venv/bin/python \
  bash infra/spark/verify_standalone.sh

docker compose -f infra/spark/compose.yaml ps
docker compose -f infra/spark/compose.yaml port spark-master 8080
docker compose -f infra/spark/compose.yaml logs spark-master spark-worker
docker compose -f infra/spark/compose.yaml stop
```

기본 호스트 데이터 경로는 `.data/spark-standalone/`이다. `NABI_SPARK_DATA_DIR`로 별도 경로를 지정할 수 있다. Driver와 Worker는 이 경로를 같은 컨테이너 경로 `/nabi/data`에 마운트한다. 검증 스크립트는 실행별 폴더에서 아래 순서를 확인한다.

1. 기존 Collector로 첫 Mock Bronze v1을 게시하고, Spark Batch가 명시 스키마로 2건을 읽는지 확인한다.
2. Structured Streaming의 AvailableNow 트리거로 첫 파일 2건을 Parquet에 쓴다. 실제 Executor에서 Python 버전과 호스트를 확인한다.
3. 두 번째 Mock 파일을 게시하고 Master·Worker·Driver 컨테이너를 재시작한다. 같은 체크포인트로 새 파일 2건만 처리되는지 확인한다.
4. 입력을 추가하지 않고 다시 제출해 입력 0건, 출력 4건을 확인한다. 실행별 로그, Parquet, 체크포인트는 호스트에 남는다.

이 검증의 Parquet는 학습용 출력이다. 운영 Silver, 연속 실행과 문서 단위 중복 제거, Windows VMware의 Linux AMD64 운영 환경은 후속 검증에 해당한다.
