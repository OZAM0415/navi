# FAISS 검색 실행과 학습

## 개발 환경

`infra/search/requirements.txt`의 `faiss-cpu 1.14.3`, `numpy 2.5.2`, 전이 의존성 `packaging 26.4`를 CPython 3.12.16에서 사용한다. Mac 가상환경과 Linux 검색 이미지의 의존성은 Collector, Spark, AI 서비스와 독립적이다. 개발 Mac ARM64와 Linux ARM64 Docker에서 설치·import·`pip check`와 실제 인덱스 게시·검색을 검증했다. Linux AMD64는 배포 wheel을 확인했다. Windows VMware의 운영 AMD64에서 실제 실행은 미검증이다. [버전 선정 근거](../../docs/FAISS_PREPARATION.md)

기존 CPython 3.12.16 절대 경로를 `NABI_SEARCH_PYTHON`에 설정한 뒤 저장소 루트에서 실행한다.

```bash
"$NABI_SEARCH_PYTHON" -m venv --copies .data/faiss-dev/.venv
.data/faiss-dev/.venv/bin/python -m pip install --only-binary=:all: -r infra/search/requirements.txt
.data/faiss-dev/.venv/bin/python -m pip check
docker build --platform linux/arm64 --tag nabi-search:1.14.3 infra/search
```

## Spark에서 스냅샷을 만들고 검색 재현하기

합성 검증 명령은 기존 Spark Docker에 추가 패키지를 설치하지 않고 1,024차원 Pending·Silver·Gold·카탈로그를 만든다. 최신 리비전을 고르고 권리 차단 건을 제외한 검색 스냅샷을 Parquet와 교환 JSONL로 게시한다. 실제 입력 스냅샷을 만들 때는 Gold를 게시한 컨테이너와 같은 Silver 절대 경로를 `jobs.batch.search_snapshot`에 지정한다. `silver_snapshot` 해시에 해당 경로도 포함된다. [스냅샷 입력과 게시 계약](../../contracts/search/faiss_v1.md)

```bash
nabi_search_run="$(mktemp -d .data/search-e2e.XXXXXX)"
docker run --rm --network none --hostname localhost --workdir /workspace \
  --env PYTHONPATH=/workspace \
  --env 'PYSPARK_SUBMIT_ARGS=--master local[2] --conf spark.ui.enabled=false --conf spark.sql.shuffle.partitions=2 pyspark-shell' \
  --mount "type=bind,source=$PWD/analysis,target=/workspace/analysis,readonly" \
  --mount "type=bind,source=$PWD/ai,target=/workspace/ai,readonly" \
  --mount "type=bind,source=$PWD/jobs,target=/workspace/jobs,readonly" \
  --mount "type=bind,source=$PWD/tests,target=/workspace/tests,readonly" \
  --mount "type=bind,source=$PWD/$nabi_search_run,target=/artifacts" \
  nabi-spark-dev:4.1.4 python -B -m tests.spark_search_scenario /artifacts

nabi_search_python=.data/faiss-dev/.venv/bin/python
"$nabi_search_python" -B -m jobs.batch.build_faiss --snapshot "$nabi_search_run/snapshot" --index-root "$nabi_search_run/index-mac"
"$nabi_search_python" -B -m analysis.tests.verify_faiss_snapshot "$nabi_search_run/snapshot" "$nabi_search_run/index-mac"

docker run --rm --network none --platform linux/arm64 \
  --mount "type=bind,source=$PWD/analysis,target=/workspace/analysis,readonly" \
  --mount "type=bind,source=$PWD/ai,target=/workspace/ai,readonly" \
  --mount "type=bind,source=$PWD/jobs,target=/workspace/jobs,readonly" \
  --mount "type=bind,source=$PWD/$nabi_search_run,target=/artifacts" \
  nabi-search:1.14.3 sh -ec 'python -m jobs.batch.build_faiss --snapshot /artifacts/snapshot --index-root /artifacts/index-linux
    python -m analysis.tests.verify_faiss_snapshot /artifacts/snapshot /artifacts/index-linux'
```

검증 출력에는 문서 `a/v1`·`b/v2` 두 건, 사건 한 건 및 점수 `1.0`, `0.8`이 나온다. `mock-b` 필터를 걸면 `b/v2`가 반환된다. 같은 빌드 명령을 다시 실행하면 논리 세대가 재사용된다. Mac과 Linux ARM64에서 동일 세대를 생성했다. 단위 테스트는 검색 환경에서 기존 Spark 가상환경의 pytest를 읽기 전용으로 빌려 `analysis/tests/test_vector_search.py`를 실행했다.

## 코드로 보는 정확 검색

- `vector_search.unit_float32`는 1,024개의 수를 연속적인 32비트 실수로 저장하고 길이를 1로 맞춘다. 단위 벡터의 내적은 두 벡터 사이 각도의 코사인이다. 벡터 값만 저장할 때 한 행은 `1,024 × 4`바이트다.
- `vector_search.ExactIndex.search`의 `IndexFlatIP`는 모든 적격 벡터의 내적을 직접 비교한다. `IDSelectorBatch`로 필터를 검색 전에 적용하고, 동률 경계에서 `range_search`로 같은 점수의 후보를 포함한다. 근사 검색은 HNSW·IVF·PQ 등을 사용해 후보 탐색량을 줄이며, 적용 시 정확 검색 대비 Recall@K·지연·메모리를 비교한다. [FAISS 지표](https://github.com/facebookresearch/faiss/wiki/MetricType-and-distances) · [FAISS 인덱스](https://github.com/facebookresearch/faiss/wiki/Faiss-indexes)
- `search_store.publish`가 벡터·근거와 참조 세대의 해시를 계산한다. 디스크의 벡터 파일과 근거를 검사해 완성 세대를 원자적으로 활성화하고, 로더는 해당 Gold와 일치하는 세대만 메모리에 올린다.

## 측정

Mac M4 ARM64, macOS 15.3.1, CPython 3.12.16, FAISS 1.14.3, NumPy 2.5.2의 합성 단일 질의 순차 측정이다. 차원 1,024, float32, `K=10`, FAISS 스레드 1개, 규모당 예열 후 질의 40개를 사용했다. 입력 난수 seed는 142다. NumPy 내적으로 첫 질의의 순위·점수를 규모마다 대조했다. 최대 RSS에는 입력 벡터·정규화·근거·재로딩 검증이 포함된다. 처리량은 인메모리 검색 구간 기준이며 BGE-M3 의미 검색 품질은 별도 검증이다.

| 벡터 수 | 빌드 초 | 게시·검증 초 | p50 / p95 ms | 질의/초 | 최대 RSS MiB | 게시 파일 MiB |
|---:|---:|---:|---:|---:|---:|---:|
| 1,000 | 0.020 | 0.028 | 0.084 / 0.089 | 11,823 | 68.2 | 4.1 |
| 10,000 | 0.126 | 0.183 | 0.544 / 0.592 | 1,826 | 210.7 | 40.9 |
| 100,000 | 1.597 | 1.930 | 5.397 / 6.410 | 179 | 1,701.9 | 408.9 |

```bash
nabi_bench="$(mktemp -d .data/search-benchmark.XXXXXX)"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
for nabi_size in 1000 10000 100000; do
  .data/faiss-dev/.venv/bin/python -B -m benchmarks.faiss_exact "$nabi_size" "$nabi_bench/$nabi_size"
done
```
