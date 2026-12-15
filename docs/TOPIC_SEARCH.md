# F01 Topic FAISS 검색과 복구

[Topic FAISS v1](../contracts/search/topic_faiss_v1.md) · [ADR 0007](adr/0007-topic-faiss-search.md)

## 처리 흐름

```mermaid
flowchart TD
    G["G01 · 고정 입력과 검색 범위"] --> X["Spark · 검색 스냅샷 생성"]
    X --> SN[("검증된 교환본")]
    SN --> IX["topic-indexer · FAISS CPU"]
    IX --> T[("Topic 중심 벡터")]
    IX --> D[("문서 벡터와 소속 연결")]
    T --> F["F01 게시물"]
    D --> F
    F -.-> S["일치하는 S01에 연결"]
```

[교환본 생성](../jobs/batch/topic_search_snapshot.py)에는 같은 G01의 Silver·Topic Input·Catalog와 소스 범위가 필요합니다. [색인](../jobs/batch/topic_search.py)은 별도 작업입니다. 하나의 검색 게시물에 두 `IndexFlatIP` 색인, ID 매핑과 다대다 소속을 담습니다. 점선은 [Serving이 실제 게시 참조를 확인한 뒤](TOPIC_SERVING.md#게시-세대와-조회) 검색을 연결하는 조건입니다. 산업 결과를 기다리지 않습니다.

검색 요청에서는 동일한 모델 공간의 질의 벡터로 Topic Centroid 또는 문서를 비교합니다. L2 정규화한 1,024차원 벡터의 내적은 코사인 유사도와 같습니다. 문서 검색에서는 출처와 Topic 소속 조건을 상위 K 결과 선정 전에 적용합니다. 사용자 검색 결과는 Topic 배정·발견에 입력되지 않습니다. [실행 순서](../infra/README.md#v003-자동-배치와-복구)

1. 검색 설정의 가용 확인 시각을 기록합니다. PIT에는 G01의 입력 기준시각까지 존재했던 설정과 당시 입력 증거가 모두 필요합니다.
2. Spark `topic_search_snapshot.export()`가 고정 G01의 Topic Input·Catalog·Silver에서 정확한 최신 리비전과 임베딩 키를 대조합니다. 검색 가능한 문서·Centroid·소속의 Parquet와 JSONL 교환본 체크섬을 기록한 뒤 현재 권리와 활성 G01을 한 번 더 확인하고 스냅샷을 공개합니다.
3. 검색 전용 `topic_search.build()`가 교환본을 읽어 별도 CPU FlatIP 인덱스와 ID 매핑을 작성합니다. 연결 행과 Centroid 기여 관계가 고정 Catalog와 일치하는지 검사합니다.
4. `topic_search_store.publish()`가 staging의 Manifest·체크섬·FAISS 재로딩을 확인하고 불변 게시물과 포인터를 순서대로 교체합니다. `open_search()`와 `SearchReader.search()`는 검증된 게시물과 질의 벡터를 받습니다.

미할당 및 시간창 밖의 검색 적격 문서도 일반 검색에 포함됩니다. 문서만 수집 출처와 Topic 소속으로 필터링할 수 있습니다. 제목, URL, 증거 본문은 검색 산출물에 복제하지 않습니다. Spark 계획에서 최신 리비전 선택의 Window/Sort, 문서 키 조인과 벡터 키 조인을 확인했습니다. 벡터 교환은 DataFrame에서 수행합니다. G01 고정 입력 검증 과정에서는 기존 합성 상한의 Topic Input JSON 벡터를 Driver에서 읽고 해시합니다.

## 합성 재현

기존 Mac Python, Spark JDK, FAISS 환경을 사용합니다.

```bash
nabi_runtime=/absolute/path/to/navi/.data
nabi_run="$(mktemp -d /tmp/nabi-topic-faiss.XXXXXX)"
export JAVA_HOME="$nabi_runtime/spark-dev/jdk/jdk-17.0.21.1+2/Contents/Home"
export PYSPARK_PYTHON="$nabi_runtime/spark-dev/.venv/bin/python" SPARK_LOCAL_IP=127.0.0.1
export PYTHONPATH="$PWD:$PWD/collectors"
export PYSPARK_SUBMIT_ARGS='--master local[2] --conf spark.ui.enabled=false --conf spark.sql.shuffle.partitions=2 pyspark-shell'
"$PYSPARK_PYTHON" -B -m tests.topic_search_scenario prepare "$nabi_run/run" --explain
"$nabi_runtime/faiss-dev/.venv/bin/python" -B -m tests.topic_search_scenario verify "$nabi_run/run"
```

Linux ARM64는 검증된 이미지를 사용하는 [Standalone Compose](../infra/spark/README.md#compose-standalone-검증)와 `infra/spark/compose.mvp.yaml`을 사용합니다. Driver에서 위 `prepare`를 `PYSPARK_SUBMIT_ARGS=--properties-file /opt/nabi/spark-defaults.conf pyspark-shell` 설정과 동작 데이터 마운트 `/nabi/data/<새 경로>`로 실행합니다. 기존 `nabi-search:1.14.3` 이미지에도 소스와 **같은 컨테이너 절대 데이터 경로**를 마운트하여 `verify`를 실행합니다. Silver 스냅샷 해시에 그 경로가 포함됩니다.

두 환경에서 문서 5건·Topic 1건·소속 3건이 검색에 게시됐고 G01의 집계 적격 문서는 4건이었습니다. Active·PIT·Backfill 각각의 논리 세대 재사용, 정확 조회, 활성 포인터 보존 및 권리 변경 후 캐시 차단을 확인했습니다. Spark 파일 쓰기 직후 권리를 변경하거나 읽기 검사 이후 Parquet 바이트를 바꾸면 스냅샷 공개를 차단했습니다. 각 환경에서 손상된 상위 포인터를 사용하는 신규·캐시 조회 120건이 모두 제공을 차단했습니다.

기존 적격 입력에는 `python -B -m jobs.batch.topic_search_snapshot capture --capture-root <private-root>`로 설정 증거를 만든 뒤 `export --help`에 표시되는 인수에 G01과 입력 경로를 전달합니다. 검색 런타임에서는 `python -B -m jobs.batch.topic_search build --help`와 `query --help`를 사용합니다. 질의 파일은 `space`와 `vector`를 가진 로컬 JSON입니다. `--active`는 활성 네임스페이스를 고르고, `--archived`는 해당 네임스페이스에서도 지정 G01의 보관 탐색을 요청합니다. `--generation`과 `--publication`은 범위를 더 좁힙니다.


## 스냅샷 완전성

Spark는 고정 입력에서 문서·Topic·Bridge를 투영하고 실제 Parquet을 다시 읽어 스키마, 기대 행 수와 행 해시의 다중집합을 양방향으로 비교합니다. 행별 해시를 교환해 전체 벡터 배열을 비교용으로 셔플하거나 Driver로 수집하는 일을 피합니다. Spark의 같은 스키마와 JSON 인코딩으로 양쪽을 비교합니다. 파일 해시가 읽기 전후 동일할 때만 출력과 분리된 비공개 검증 디렉터리에 Spark 읽기 증거를 남깁니다.

CPU 빌더는 원본 JSONL의 선언 행 수와 체크섬에 더해 고정 G01·Topic Input·Catalog·Silver와 권리에서 전체 기대 키·행 해시를 독립 계산합니다. 비교 중 같은 키의 중복과 추가를 거부하고, 마지막에 미확인 기대 키가 하나라도 있으면 빌드를 중단합니다. 문서 벡터 내용은 고정 Topic Input의 원래 해시와 비교하며, Topic은 원래 Centroid를 검증합니다. 매 질의에서는 게시된 인덱스의 기여 문서에 대해 현재 권리를 다시 확인합니다.

업스트림 권리 변경이나 증거 파일 누락으로 검증에 실패하면 동일 스냅샷을 재사용하기 전에 새 경로로 재내보냅니다. 데이터를 다른 환경에서 이용할 때는 Spark가 만든 스냅샷과 같은 상위 경로의 `.topic-search-snapshots/verified-parquet/`를 함께 보존합니다. 검증 증거는 신뢰하는 로컬 Spark 작성자와 비공개 파일 권한을 전제로 하며 외부 작성자의 서명을 대체하지 않습니다.

## 보관 조회와 권리

포인터는 활성 선택에 사용합니다. 정확한 물리 게시물 요청은 한 위치만 검증합니다. 논리 세대 조회는 같은 세대의 물리 사본만 최신 확인 순서로 검증합니다. G01 보관 조회는 분석·입력·검색 설정 확인 시각과 논리 세대 순으로 범위를 좁힙니다. 각 후보의 캡처·Manifest·파일·현재 권리를 독립 검사합니다. 현재 Manifest가 손상되어 시각 비교가 불가능하면 같은 논리 세대 복원 외의 자동 승격을 보류합니다. 포인터의 손상은 활성 조회를 막으며, 정확한 게시물·G01 보관 조회는 별도 경로로 가능합니다.

현행 Topic Input과 현행 Rights 정책 세대가 일치하지 않으면 G01 적격성 확인부터 실패할 수 있습니다. 운영에서 정책이 바뀌면 적격 현재 Topic Input과 Catalog를 먼저 재확인해야 합니다. 만료 테스트는 현재 정책 해시를 유지한 채 비대표 기여자의 유효 시각만 넘겨 F01의 캐시 검사 자체를 검증했습니다.

## 성능 측정

Mac ARM64, FAISS 1.14.3, 1,024차원, 단일 스레드, seed 20261208, Top-10, 방식당 예열 3회와 순차 반복 40회입니다. 약 10%의 문서가 동일 좌표를 공유하며 일부 문서는 두 Topic에 속합니다. 표의 지연은 질의 검증·후보 선택·FAISS·결과 확장을 포함한 **CPU 벤치마크**입니다. 실제 G01 파일·현재 권리 확인은 별도로 계측했습니다.

| 논리 문서 / Topic / 소속 | 물리 문서 / Topic 벡터 | 빌드 / 게시 초 | 체크섬 / 검증 로드 초 | 문서 p50 / p95 / p99 ms | 최대 RSS MiB |
|---:|---:|---:|---:|---:|---:|
| 1,000 / 62 / 1,200 | 901 / 57 | 0.011 / 0.026 | 0.002 / 0.011 | 0.076 / 0.085 / 0.092 | 78.3 |
| 10,000 / 256 / 12,000 | 9,001 / 232 | 0.117 / 0.239 | 0.014 / 0.119 | 0.522 / 0.601 / 0.627 | 255.2 |
| 100,000 / 256 / 120,000 | 90,001 / 232 | 1.237 / 2.563 | 0.137 / 1.371 | 5.066 / 5.719 / 5.950 | 1,894.6 |

10만 문서 게시물은 398,787,347 B였습니다. 문서 FAISS 368,644,141 B, Topic FAISS 950,317 B, 문서 ID 매핑 24,275,002 B, 연결 4,910,000 B입니다. 벡터 버퍼의 이론상 크기는 369,594,368 B입니다. 최대 RSS에는 합성 원본, 정규화, 그룹 맵과 재로딩된 인덱스가 포함됩니다. 실제 운영 세대 교체의 시간별 RSS는 미측정입니다.

| 10만 문서 검색 p50 | 전체 그룹 순회 ms | 출처·Topic별 후보 집합 ms | 변경 뒤 FAISS 호출 ms |
|---|---:|---:|---:|
| 필터 없음 | 5.106 | 5.066 | 4.993 |
| 출처로 약 5% 선택 | 18.211 | 1.208 | 0.112 |
| 출처로 약 95% 선택 | 91.089 | 9.112 | 5.092 |
| Topic 소속 필터 | 28.420 | 0.204 | 0.151 |
| 동일 좌표 공유 다수 질의 | 7.375 | 7.235 | 5.008 |
| 256개 논리 Topic 검색 | 0.040 | 0.035 | 0.017 |

초기에는 모든 논리 근거를 순회해 `IDSelectorBatch`를 조립했습니다. 새 경로는 적재할 때 출처·Topic별 FAISS 위치와 논리 키를 연결해 후보를 구성합니다. 기존 문서·Event 필터는 기존 동작을 유지합니다. 이 시간은 실행당 반복 질의에서 얻은 관찰값입니다.

10만 문서에 권리 판정 함수만 적용한 합성 p50은 약 412 ms였습니다. 실제 G01·Topic Input·현재 권리를 검증하는 5건의 캐시 질의 p50은 Mac 1.938 ms, Linux ARM64 5.025 ms였습니다. 대규모 실자료의 권리 포함 지연과 운영 품질은 미검증입니다. 별도 실험에서 Manifest만 확인해 후보를 정렬하는 p50은 보관물 1·32·128개에서 각각 0.084·1.782·7.108 ms였습니다. 예열 3회와 반복 20회이며 Parquet·FAISS 파일 검증과 권리 판정 전 구간입니다.

```bash
nabi_bench="$(mktemp -d /tmp/nabi-topic-faiss-bench.XXXXXX)"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
for nabi_count in 1000 10000 100000; do
  "$nabi_runtime/faiss-dev/.venv/bin/python" -B -m benchmarks.topic_search "$nabi_count" "$nabi_bench/$nabi_count"
done
"$nabi_runtime/faiss-dev/.venv/bin/python" -B -m benchmarks.topic_search 0 "$nabi_bench/archive"
```


### 최종 검토 수정 비용

Mac ARM64에서 같은 5문서·1 Topic·3 Bridge의 활성 합성 스냅샷을 사용해 `001e1fa`와 수정본으로 프로세스를 각각 9회 교대로 시작했습니다. 매회 새 출력으로 처음 게시했고 FAISS는 단일 스레드입니다. 논리 검색 세대 ID는 전후 동일했습니다.

| 구간 | 수정 전 중앙값 | 수정 후 중앙값 |
|---|---:|---:|
| CPU 빌드·첫 게시 | 12.094 ms | 14.744 ms |
| 고정 집합·Parquet 증거 확인 | 미계측 | 4.001 ms |
| 프로세스 최대 RSS | 46.344 MiB | 45.750 MiB |

최대 RSS 범위는 각각 44.031–48.094 MiB와 44.969–47.062 MiB로 겹칩니다. 이 표본으로 메모리 개선을 판단할 수 없습니다. Spark의 활성 스냅샷 Parquet 읽기 비교에 기록된 세 테이블 시간의 합은 Mac 0.887초, Linux ARM64 Standalone 0.922초였습니다. 이는 동시 검증 실행에서 얻은 별도 단계 실측입니다. 위 CPU 측정이나 기존 10만 문서 필터 측정과 합산할 수 없습니다. 신규 완전성 검증의 대규모 CPU·Spark 메모리는 미측정입니다.

```bash
"$nabi_runtime/faiss-dev/.venv/bin/python" -B -m benchmarks.topic_search_build   "$nabi_run/run" "$(mktemp -d /tmp/nabi-topic-faiss-build.XXXXXX)/published"
```

## S01 전달 계약

`SearchReader.info()`의 논리 세대 및 물리 게시물 ID와 Manifest의 데이터셋, 모드, 프로필, 정확한 G01·Catalog·Input·Silver·Coverage·Rights 및 임베딩 공간을 함께 고정합니다. `SearchReader.search()`는 반환 직전 권리·리비전을 재검증합니다. Topic은 `topic_id`, 문서는 정확한 리비전 참조를 반환합니다. 산업 정보를 연결할 때는 동일한 G01을 참조하는 정확한 I01 세대도 검증합니다. 기존 Event 제공 계약과 별도로 Topic Serving, API, UI의 구현이 남아 있습니다.
