# S01 Topic Serving 재현과 검증

## 게시 세대와 조회

```mermaid
flowchart TD
    G["G01 · Topic Gold"] --> C["코어와 문서 근거"]
    D["고정 Input · Catalog · Silver"] --> C
    C --> S[("S01 · 읽기 모델")]
    I["I01 · 산업 Gold"] -.-> S
    F["F01 · 검색 게시 참조"] -.-> S
    S --> A["FastAPI · 요청별 뷰"]
    A --> W["Vue · Topic과 문서"]
```

실선은 코어 게시와 조회에 필요한 데이터다. 고정한 Input의 문서와 리비전, Catalog 소속 및 존재하는 Event 연결을 대조한다. [문서 목록](../api/topic_routes.py#L38-L46)은 소속 여부와 독립적이다. Candidate와 단발 R01b는 [각자의 게시 경로](TOPIC_CLUSTERING_DESIGN.md#v003-분류-경로)를 사용한다.

- **선택 기능** — 점선의 산업과 검색은 각각 **같은 G01**에 대한 검증을 통과해야 한다. [게시기](../jobs/batch/topic_serving.py)는 산업 결과를 투영하고 F01의 정확한 물리 게시물과 교환본 근거를 참조한다. 검색 인덱스 전체를 JSONL에 복제하지 않는다. 선택 기능이 준비되지 않아도 유효한 코어는 제공할 수 있다.
- **조회 경계** — [실제 프로필](../api/topic_profile.py#L118-L140)이 저장소를 선택한다. HTTP 요청은 하나의 정확한 게시 참조를 사용한다. 이전 정책 기반 게시물은 그 판정 계약을 유지한다. 활성 PIT와 Backfill을 섞지 않으며 새 G01에 이전 G01의 선택 결과를 붙이지 않는다.
- **복구** — 정상 게시물은 재사용한다. 손상된 사본은 보존하고 같은 논리 세대를 새 물리 게시물로 복구한다. 기존 v1 정확 참조는 원래 사본을 가리킨다. v1·v2 Reader가 v2 Writer보다 먼저 준비되어야 한다. [복구 결정](adr/0009-serving-physical-publications.md) · [저장 계약](../contracts/serving/topic_v1.md#물리-게시물-및-포인터-v2)

## 실행 경계

Spark 게시기 `jobs.batch.topic_serving`은 G01·I01 Parquet의 정렬된 행을 스트리밍해 검증 가능한 JSONL로 투영한다. G01은 Catalog 및 전체 고정 Topic Input을 함께 사용한다. F01은 원본 물리 게시물과 Spark 증거를 연결한다. 최초 연결에만 원본 교환본의 키·행·벡터 다이제스트를 읽어 Parquet 증거의 논리 모집단 해시를 대조한다. 조회 시에는 정확한 증거의 신원, 파일 무결성, 현재 분석·검색 권리를 검증한다.

`TopicServingRepository.open_active(allow_fallback=True)`는 현 G01에서만 이전 후보를 확인한다. `open_exact()`와 `open_archive()`가 보관 결과를 읽으며 포인터는 이동하지 않는다. 뷰의 `overview()`, `read()`, `search()`는 반환 직전에도 같은 뷰의 적격성을 확인한다. A01 조합 응답은 하나의 뷰에서 캡처한 조각을 `finalize_response()`로 검증해 반환한다. Topic HTTP·텍스트 검색은 A01에서 이 경계를 사용한다. Vue 화면은 [A02](TOPIC_DASHBOARD.md)에서 이 API를 사용한다. [조합 실행](#a01-응답-검증-실습) · [A01 HTTP 재현](TOPIC_API.md)

아래 UID와 권한은 당시 시험 기록이다. 현재 배포는 [이미지 사용자 계약](../infra/ops/README.md#설정과-데이터-경로)을 따른다. Linux 읽기 시험의 파일은 작성자와 같은 UID 10001이 소유하고 Backend 검증도 UID/GID 10001에서 수행했다. 기존 Event Compose 서비스의 기본 UID 1000은 0700 Topic 디렉터리를 읽을 수 없다. 실제 운영에서는 제한된 읽기 권한과 정확한 입력 마운트 경로를 별도 검증해야 한다. Silver 생성 시 사용한 절대 경로가 스냅샷 해시에 포함되며 Backend와 Spark는 그 경로를 동일하게 봐야 한다. 기존 Event Compose 설정을 유지한다. 새 잠금은 게시 단계에서 생성하고 Backend는 읽기 전용으로 연다. 스냅샷을 옮길 때 실제 F01 Manifest의 원본 스냅샷과 형제 `.topic-search-snapshots/verified-parquet/`의 정확한 증거를 함께 보존한다.

## 합성 재현

NABI 소스 루트에서 실행한다. 먼저 `nabi_runtime`에 기존 런타임이 있는 `.data`의 절대 경로를, `nabi_workbook`에 등록된 로컬 한국은행 XLSX의 절대 경로를 지정한다. 아래 명령은 새 임시 디렉터리의 실제 경로를 구한 뒤, 그 아래 `run`에 합성 Fixture를 만들고 경로를 `nabi_fixture`에 둔다.

```bash
: "${nabi_runtime:?기존 런타임이 있는 .data의 절대 경로를 지정하세요}"
: "${nabi_workbook:?등록된 XLSX의 절대 경로를 지정하세요}"
nabi_run="$(mktemp -d /tmp/nabi-topic-serving.XXXXXX)"
nabi_run="$(cd "$nabi_run" && pwd -P)"
nabi_fixture="$nabi_run/run"
export JAVA_HOME="$nabi_runtime/spark-dev/jdk/jdk-17.0.21.1+2/Contents/Home"
export PYSPARK_PYTHON="$nabi_runtime/spark-dev/.venv/bin/python" SPARK_LOCAL_IP=127.0.0.1
export PYTHONPATH="$PWD:$PWD/collectors"
export PYSPARK_SUBMIT_ARGS='--master local[2] --conf spark.ui.enabled=false --conf spark.sql.shuffle.partitions=2 pyspark-shell'
"$PYSPARK_PYTHON" -B -m tests.topic_serving_scenario prepare "$nabi_fixture" --workbook "$nabi_workbook"
"$nabi_runtime/faiss-dev/.venv/bin/python" -B -m tests.topic_serving_scenario index "$nabi_fixture"
"$PYSPARK_PYTHON" -B -m tests.topic_serving_scenario project "$nabi_fixture"
"$nabi_runtime/backend-dev/.venv/bin/python" -B -m tests.topic_serving_scenario verify "$nabi_fixture"
```

기존 ARM64 [Spark Standalone](../infra/spark/README.md#compose-standalone-검증) 재현 시 Spark Driver 및 Worker에 같은 `/nabi/data`를 마운트한다. `prepare`와 `project`는 Driver의 `--properties-file /opt/nabi/spark-defaults.conf`를 사용한다. 별도 `nabi-search:1.14.3`에서 `index`를 실행한 뒤 Backend에서 동일한 절대 경로를 읽기 전용으로 마운트하고 `verify --read-only`를 실행한다. 기존 Backend 이미지의 패키지 계층 위에 `infra/backend/Dockerfile`의 소스 COPY만 다시 빌드해 새 설치 없이 확인했다. 실제 입력을 쓰는 배치의 플래그는 `python -B -m jobs.batch.topic_serving --help`에서 조회한다.

Mac과 Linux에서 각각 Active·PIT·Backfill의 G01 7개 테이블, 문서 5개, Topic 1개·소속 3개, I01의 간선 1,024개·경로 3,932개 및 F01 검색 결과를 대조했다. G01 문서 분모는 4로 유지했다. 네 가지 선택 기능 게시 조합을 시험했다. Mac에서 표시 철회, Centroid 기여자의 검색 철회, 공통 권리 철회, 손상된 상위 포인터·Silver·I01 Manifest·F01 FAISS 및 Parquet 증거를 각각 주입하고 복구했다. Linux에서는 실제 ARM64·읽기 전용 마운트·UID/GID 10001 및 PySpark 없는 프로세스를 검사했다. 전체 회귀는 Python 323개와 Vue 9개가 통과했다. README의 Mermaid 연결과 문서 앵커는 정적으로 확인했다. 로컬 Mermaid 렌더러가 없어 렌더링 검증은 수행하지 않았다.

## 실측

Mac ARM64 Python 3.12, Spark 4.1.4, 단일 요청에서 측정했다. 각 실행의 Spark 준비, Spark 정렬 스트리밍과 JSONL 쓰기는 분리해 기록한다. 스트리밍과 JSONL 쓰기는 생산자·소비자가 함께 진행되므로 해당 경과 시간을 하나의 값으로 기록했다.

| 작은 합성 입력 | Mac 활성 재실행 | Linux ARM64 활성 최초 |
| --- | ---: | ---: |
| Spark 입력 및 계획 | 1.935 s | 2.184 s |
| Spark 스트리밍 및 JSONL | 3.784 s | 6.765 s |
| 행·체크섬 검증 | 45.3 ms | 43.9 ms |
| 최종 참조 확인과 게시 | 15.0 ms | 50.3 ms |
| 초기 코어 선택 | 9.57 ms | 25.72 ms |
| 간선 첫 조회 | 24.60 ms | 59.37 ms |
| 첫 FAISS 문서 질의 전체 | 64.65 ms | 73.41 ms |

Manifest 포함 활성 결과는 18개 파일, 2,459,769 B다. 같은 활성 입력에 warm-up 한 번과 20회 순차 요청으로 측정한 Mac p50/p95는 현재 권리 2.197/2.423 ms, 고정 입력 읽기 1.670/2.443 ms, 내부 목록 22.735/23.297 ms, 내부 검색 18.506/26.590 ms, FAISS 단독 0.033/0.045 ms, 목록 JSON 직렬화 0.015/0.017 ms다. Mac 프로세스 최대 RSS는 54.4 MiB였다. 현재 권리 시간에는 Topic Input 벡터 JSON 열기·파싱·해시 대조도 들어가며 벡터 단독 시간은 분리 계측하지 않았다. 측정 구간은 겹칠 수 있어 단순 합산하지 않는다. Linux 최초 조회 값과 Mac 재실행 값은 다른 실행 조건이다.

다음 규모에서는 실제 산업 경로를 복제한 새 Fixture의 JSONL 읽기만 비교했다. 샘플은 4번, 캐시는 새 객체로 시작했고 파일시스템 캐시는 초기화하지 않았다. 최대 RSS는 첫 뷰가 상세 경로를 읽은 상태에서 다음 뷰의 초기 적재까지 포함한다. 외부 권리 파일 재검증과 API 네트워크는 이 비교에 포함하지 않았다.

| Topic / 경로 행 | 저장 바이트 | 전체 적재 p50 / 최대 RSS | 초기 우선 p50 / 최대 RSS | 지연 경로 첫 적재 |
| --- | ---: | ---: | ---: | ---: |
| 1 / 3,932 | 2,462,985 | 17.30 ms / 61.9 MiB | 0.06 ms / 48.2 MiB | 13.65 ms |
| 16 / 62,912 | 39,376,815 | 343.42 ms / 364.2 MiB | 0.18 ms / 180.3 MiB | 308.02 ms |
| 32 / 125,824 | 78,799,615 | 811.08 ms / 702.3 MiB | 0.32 ms / 325.2 MiB | 698.17 ms |

보관 Manifest 탐색만 분리한 20회 p50은 8세대 0.845 ms, 64세대 6.730 ms, 128세대 13.104 ms였다. 전체 검증 비용은 각 후보의 파일과 권리에 따라 달라진다. 현 구조의 상세 첫 로드는 논리 테이블 전체를 파싱한다. 상세 그래프의 저장 규모와 첫 조회가 추가 분할을 검토할 지점이다.

```bash
"$nabi_runtime/backend-dev/.venv/bin/python" -B -m benchmarks.topic_serving "$nabi_run/run"
"$nabi_runtime/backend-dev/.venv/bin/python" -B -m benchmarks.topic_serving "$nabi_run/run" --topics 32 --strategy eager
"$nabi_runtime/backend-dev/.venv/bin/python" -B -m benchmarks.topic_serving "$nabi_run/run" --topics 32 --strategy lazy
"$nabi_runtime/backend-dev/.venv/bin/python" -B -m benchmarks.topic_serving "$nabi_run/run" --archives 128
```

## 실제 실패와 수정

- Spark 검증 첫 실행에서 미확인 발행기관의 null 키를 일반 필수 문자열 키로 판단했다. G01 계약에 맞춰 발행기관 집계 키에만 null을 허용했다.
- Catalog의 문서 참조는 Dataset을 내포하고 Serving의 리비전 키는 Dataset을 명시한다. 교차 관계를 검증할 때 양쪽을 같은 문서 형태로 비교하도록, 검증된 Serving Bridge의 정확한 리비전을 사용했다.
- 독립 검토에서 코어 반환 경로의 고정 입력 손상 검사, I01 근거 표시 권리, F01 모집단 증거의 최초 대조가 빠진 사례를 확인했다. 공통 판정에 고정 입력 검증을 옮기고, 근거를 현재 표시 권리로 판정하며, 최초 F01 연결에 원본 JSON 교환본을 대조했다. Staging 해시는 동일 읽기에서 계산하고 최종 잠금 경계에서 파일을 다시 확인한다.
- 로컬 Docker 네트워크 주소 풀과 Backend 빌드 소스 허용 목록에서 재현 문제가 있었다. 기존 격리 네트워크를 재사용하고 읽기 경계에 필요한 소스만 Docker 빌드 허용 목록에 추가했다. 새 Python 의존성 설치 없이 기존 Backend 패키지를 재사용했다.

상세 [데이터 계약](../contracts/serving/topic_v1.md) · [ADR 0008](adr/0008-topic-serving.md) · [개발 장부](DEVELOPMENT_STATUS.md).

## A01 응답 검증 실습

요청에서 한 번 연 `view`로 응답의 조각을 캡처한다. 문서 필드와 산업·Topic–Event 근거는 해당 읽기에서 허용된 범위로 캡처한다. 반환 직전에 조각을 검증하고, 응답은 최종 결과에 남은 조각에서 구성한다.

```python
parts = {
    "overview": view.overview_part(),
    "documents": view.read_part("documents"),
    "topic_events": view.read_part("topic_events", topic_id=topic_id),
    "industry_evidence": view.read_part("topic_industry_evidence", topic_id=topic_id),
}
checked = view.finalize_response(parts)
```

`checked["status"]`가 `unavailable`이면 응답 조각이 없다. `ready`이면 `checked["parts"]`에 남은 조각을 사용한다. 선택 기능이 부적격하면 해당 조각이 빠지고 `checked["features"]`에 상태가 남는다. 정상 빈 결과는 빈 목록을 제공한다. 검색을 포함하는 요청은 같은 뷰의 `search_part()`에서 얻은 조각을 전달한다. [A01 내부 계약](../contracts/serving/topic_v1.md#최종-응답-검증-경계)

회귀는 임시 Serving 게시물의 정확한 리비전과 합성 `RightsSnapshot`을 사용한다. 첫 읽기와 최종 검증 사이에 제목, URL, 근거 식별자, 산업 또는 검색의 적격 여부를 각각 바꾼다. 기존 Mac 합성 게시물은 정책 읽기만 메모리에서 대체해 실제 I01과 F01 결과를 확인했다. [집중 회귀](../tests/test_topic_serving_response.py)

Topic–Event 실습은 아래 명령으로 실행한다. 두 근거 중 한 리비전만 제한하거나 둘 다 제한한다. 첫 읽기와 캡처는 허용된 근거만 담는다. 모든 근거가 제한되면 연결 상태는 `linked`이며 `evidence`는 빈 목록이다. 권리를 회복한 뒤 기존 조각을 최종 검증해도 그 근거가 추가되지 않는다. 같은 물리 사본을 새 요청에서 열면 두 근거를 다시 표시한다.

```bash
"$nabi_runtime/spark-dev/.venv/bin/python" -B -m pytest -q -p no:cacheprovider \
  tests/test_topic_serving_response.py -k topic_event
```

## 게시 확정 경계 실습

S01 게시 가드는 기존 작성자와 상위 입력 잠금을 유지하고, 저장소가 실제 교체 직전에 호출할 권리 검사 함수를 제공한다. 저장소는 먼저 비공개 포인터 파일을 동기화한다. 새 세대 공개 직전에 권리를 확인하고 완성 디렉터리를 이동한다. 활성화할 경우 세대 디렉터리를 동기화한 뒤 권리를 다시 확인하고 포인터를 교체한다. 조회 가드는 읽기 종료 시점에도 권리 경계를 확인한다. [게시 계약](../contracts/serving/topic_v1.md#게시와-검증)

```bash
"$nabi_runtime/spark-dev/.venv/bin/python" -B -m pytest -q -p no:cacheprovider \
  tests/test_topic_serving_store.py -k 'publication_rights_expiry or serving_read_still_checks_expiry'
```

이 합성 시험은 포인터 준비 중, 새 세대 디렉터리 동기화 중, 포인터 교체 뒤, 보관 세대 공개 뒤에 가상 시계를 만료 시각으로 옮긴다. 만료로 활성화가 중단됐을 때 이전 포인터의 바이트를 대조하고, 이미 공개된 세대의 정확 조회 차단과 권리 갱신 후 같은 세대의 재사용도 확인한다. 포인터 교체 후 동기화까지 기존 여섯 잠금이 유지되고, 교체 이후의 만료에도 최종 반환값은 게시 성공이다. [확정 경계 회귀](../tests/test_topic_serving_store.py)

### 게시 재시도 동기화와 최종 가드

임시 사본의 I01 파일을 손상시키고, 복구본이 이동된 뒤 대상 `publications/`의 첫 동기화와 재시도의 동기화에 각각 오류를 주입한다. 두 실패에서 이전 포인터 바이트가 유지된다. 장애를 제거한 재시도는 남은 물리 ID를 재사용하고 파일·물리 디렉터리·게시 네임스페이스·`.staging`·프로필을 동기화한 뒤 활성화한다. 포인터 교체 뒤 프로필 동기화가 실패하는 별도 사례에서는 이미 교체된 헤드를 다음 호출에서 다시 동기화한다.

최종 가드 실습은 비공개 Stage에 예상 밖 파일을 추가하거나, 이동된 물리 사본의 파일을 포인터 교체 전 동기화 중에 변경한다. 검증에 실패하면 기존 활성 포인터가 유지된다. 포인터 교체 후 파일을 변경한 경우 Writer의 확정 결과는 유지되고, Reader가 손상된 새 사본을 거부한다. 같은 G01의 이전 정상 사본으로 fallback하는 경우도 대조한다. [저장 계약](../contracts/serving/topic_v1.md#게시와-검증) · [ADR 0009](adr/0009-serving-physical-publications.md#게시-재시도의-내구성)

```bash
"$nabi_runtime/spark-dev/.venv/bin/python" -B -m pytest -q -p no:cacheprovider \
  tests/test_topic_serving_store.py tests/test_topic_serving_recovery.py
```

기준 `8365619`에서 신규 시나리오 8개 중 7개가 실패했다. 확정 후 Reader 검증은 기준판에서도 통과했다. 수정 후에는 게시·복구 파일의 31개가 모두 통과했다. 이 시험은 독립적인 합성 파일, 가상 시계 및 I/O 장애 주입을 사용한다. 실제 전원 차단과 새 프로필의 상위 경로 전체가 장애 후 복구되는지는 확인하지 않았다.

동기화 비용은 macOS 15.3.1 ARM64와 Python 3.12.16에서 18개 파일, 약 2.35 MiB의 동일 합성 JSONL을 다시 투영해 측정했다. 모드별로 기준과 수정판에서 각각 새 출력 7개를 사용했다. [복구 벤치마크](../benchmarks/topic_serving.py)의 JSONL 재생 방식으로 v2를 최초 게시하고 정상 헤드 재사용을 측정한다. 다음으로 I01 간선을 손상시키고 새 사본 이동 직후 첫 게시 디렉터리 동기화에 오류를 넣어 이전 포인터 보존을 확인한다. 이어지는 성공한 재시도만 측정한다.

| 개별 `fsync()` 호출의 합 p50 | Active | PIT | Backfill |
| --- | ---: | ---: | ---: |
| 정상 재사용의 기존 사본·경로 동기화 | 0.0159 ms | 0.0194 ms | 0.0158 ms |
| 복구 재시도의 기존 사본·경로 동기화 | 0.0171 ms | 0.0152 ms | 0.0159 ms |

두 경로에서 이미 존재하는 파일 18개와 디렉터리 4개를 동기화했다. 기준판에는 이 단계의 호출이 없었다. `os.fsync()` 호출 직전·직후를 계측하고 파일 디스크립터의 경로 조회 시간은 제외했다. 수정판의 임시 파일과 디렉터리까지 포함한 동기화 전체 p50은 정상 재사용 0.7734–0.8377 ms, 성공한 재시도 0.8684–0.9121 ms였다. JSONL 재생·검증·가드까지 포함한 전체 p50은 각각 75.571–75.814 ms와 77.021–77.587 ms였다. Spark 집계, Fixture 복사, 첫 실패의 준비 비용은 제외했다.

## F01 물리 벡터 검증

Spark는 기존대로 원본 스냅샷, 고정 Parquet 증거와 물리 게시물의 논리 매핑을 대조한다. 게시 결과의 검색 상태는 이 연결의 결과다. Backend는 검색의 상태 또는 결과를 처음 제공할 때 실제 `IndexFlatIP`를 적재하고, 원본 교환본의 각 논리 키를 FAISS에 저장된 위치와 대조한다. 같은 좌표를 공유하는 모든 논리 키가 일치해야 한다. 원본 벡터는 기존 L2와 float32 변환을 거치고, 적재된 좌표는 저장된 바이트로 비교한다. 코어만 읽는 `overview_part()`는 검색 인덱스를 열지 않는다. [읽기 계약](../contracts/serving/topic_v1.md#읽기-및-복구)

검증을 통과한 인덱스와 증거로 확인된 좌표 불일치는 정확한 Manifest·스냅샷·증거 단위로 캐시한다. 일시적인 I/O 실패는 다음 조회에서 재시도할 수 있다. 캐시가 있어도 현재 권리, 원본 증거 및 파일 체크섬을 다시 확인한다. 벡터 검증 실패는 검색 상태를 `corrupt`로 바꾸며 코어와 산업 결과는 각각의 검증을 따른다. [회귀](../analysis/tests/test_topic_serving_vectors.py)

기존 Mac 합성 게시물을 읽기 전용으로 사용한다. 별도 셸에서 실행할 경우 `nabi_runtime`에 기존 런타임의 절대 경로를, `nabi_fixture`에 합성 `run`을 게시할 때 사용한 절대 경로를 지정한다. Backend 런타임에서 새 프로세스마다 다음 명령을 실행해 첫 적재, 반복 검색 및 최대 RSS를 비교한다. 실행 순서는 기준과 수정판을 교대로 배치한다. [벤치마크](../benchmarks/topic_serving.py)

```bash
: "${nabi_runtime:?기존 런타임이 있는 .data의 절대 경로를 지정하세요}"
: "${nabi_fixture:?준비된 합성 run의 절대 경로를 지정하세요}"
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
  "$nabi_runtime/backend-dev/.venv/bin/python" -B -m benchmarks.topic_serving \
  "$nabi_fixture" --repetitions 40
```

Mac ARM64, macOS 15.3.1, Python 3.12.16, FAISS 1.14.3 및 NumPy 2.5.2에서 같은 5문서·1 Topic 합성 게시물을 사용했다. 기준 `1919b97`과 수정판을 새 프로세스에서 7쌍 교대 실행했다. 반복 구간은 예열 1회 후 순차 40회이며 파일시스템 캐시는 초기화하지 않았다. 표는 프로세스별 측정값의 중앙값과 최솟값–최댓값이다.

| 측정 | 기준 | 수정 |
| --- | ---: | ---: |
| 최초 FAISS 적재 및 증거 검증 ms | 21.219 [20.461–42.179] | 22.040 [21.110–22.727] |
| 캐시 적중 내부 검색 p50 ms | 17.920 [17.456–18.138] | 18.147 [17.748–18.358] |
| 캐시 적중 내부 검색 p95 ms | 18.478 [18.157–20.689] | 18.640 [18.282–21.817] |
| FAISS 단독 p50 / p95 ms | 0.032 / 0.037 | 0.032 / 0.039 |
| 프로세스 최대 RSS MiB | 53.469 [51.531–54.313] | 54.594 [53.313–56.250] |

첫 적재는 `Authority.search()`의 파일·증거 확인과 `LoadedGeneration.indexes()`의 FAISS 적재를 포함한다. 수정판에는 물리 좌표 검증도 포함된다. 최대 RSS는 개별 인덱스의 메모리가 아닌 전체 프로세스 측정값이다. 범위가 겹치는 소형 Fixture 결과이며 큰 인덱스의 적재 비용과 동시 처리 성능은 미측정이다. Active·PIT·Backfill 모두 문서·Topic 검색과 출처·Topic 필터의 전체 응답 해시가 기준과 같았다.

## 손상된 선택 파일의 물리 게시물 복구

S01 v2 Writer는 새 사본을 `publications/`에 만들고, 검증된 논리·물리 참조를 v2 `current.json`에 확정한다. 동일 논리 세대의 정상 사본을 먼저 찾는다. 새 Reader는 v1 포인터와 디렉터리도 읽는다. 단일 인자 `open_exact(generation)`은 v1 사본을 계속 가리키고 v2는 `publication` 인자를 함께 사용한다. v2로 전환한 프로필에서 v1 Reader로 되돌리면 활성 조회가 중단된다. 현재 권리와 코어·선택 기능은 각 물리 사본에 대해 검증한다. [저장 계약](../contracts/serving/topic_v1.md#물리-게시물-및-포인터-v2) · [ADR 0009](adr/0009-serving-physical-publications.md)

기준 `8176366`은 Mac 합성 Fixture의 Active·PIT·Backfill에서 I01 간선 파일만 손상되면 동일 원본의 재게시를 체크섬 오류로 중단했다. 수정판은 원래 v1 게시물을 임시 출력에 복사해 세 모드에서 실제 Spark로 재투영했다. 동일 논리 ID로 다른 물리 사본이 생성됐고, 재실행은 그 사본을 재사용했다. 기존 뷰와 v1 정확 조회는 원래 사본에서 산업 `corrupt`를 반환했다. 새 뷰의 산업은 `ready`였으며 문서 검색 순위·점수는 기존과 같았다. 원본 합성 Fixture의 읽기 전용 검증도 통과했다. [집중 회귀](../tests/test_topic_serving_recovery.py)

단계별 비용은 Mac ARM64에서 약 2.34 MiB의 동일 JSONL을 재작성해 측정했다. 모드별로 새 임시 복사본을 만들어 5회 반복한 중앙값이다. Spark 집계와 Fixture 복사 비용은 제외했다. 게시 시간은 최종 권리·Stage 검증, 디렉터리 이동·동기화와 활성 포인터 교체를 포함한다. 최초 조회는 새 Repository에서 게시물 선택과 I01 간선 읽기를 포함한다.

| p50 ms | Active | PIT | Backfill |
| --- | ---: | ---: | ---: |
| 정상 재사용 전체 | 76.712 | 76.501 | 76.056 |
| 손상 사본 확인 | 0.796 | 0.744 | 0.761 |
| 복구본 JSONL 생성과 1차 검증 | 52.299 | 51.573 | 51.398 |
| 복구본 게시 | 11.934 | 12.064 | 12.039 |
| 복구 후 첫 산업 조회 | 28.441 | 29.195 | 29.158 |

기준판의 재게시 거부 p50은 64.0–65.3 ms였다. 기준판은 새 사본 게시와 포인터 확정까지 진행하지 않았다. 물리 사본이 누적되면 디스크 사용량과 후보 탐색 비용이 늘어난다. v2의 대규모 보관 비용과 Linux 운영 환경은 이번에 검증하지 않았다.

```bash
# 기존 Backend·Spark 테스트 환경과 정상 합성 Fixture를 사용한다.
: "${nabi_runtime:?기존 런타임이 있는 .data의 절대 경로를 지정하세요}"
: "${nabi_fixture:?준비된 합성 run의 절대 경로를 지정하세요}"
PYTHONPATH="$PWD:$nabi_runtime/spark-dev/.venv/lib/python3.12/site-packages" \
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
  "$nabi_runtime/backend-dev/.venv/bin/python" -B -m benchmarks.topic_serving \
  "$nabi_fixture" --recovery --repetitions 5
```

## 최신 S01 수용 재검토

`00c5ae2..b8adb7f`를 검토했다. 실행 코드는 `ed7a5d7`과 동일하다. 앞의 `79432e3` 기록은 당시 후보의 결과다. 이번 검토에서 최초 결함 다섯 건의 수정 결과를 확인했으며, 공통 Topic Input에 구조가 잘못된 행이 들어올 때의 예외 전파를 별도로 재현했다. S01 수용과 `main` 병합은 보류한다. [결함별 최신 판정](DEVELOPMENT_STATUS.md#s01--최신-수용-재검토)

- 수정한 셸 예제 3개를 문서에서 추출해 Mac ARM64에서 실행했다. 공백이 있는 XLSX 경로로 새 합성 준비, F01 색인, Spark 게시, Backend 조회가 이어졌고 검색 40회와 복구 모드별 5회 예제도 종료 코드 0을 반환했다. macOS의 `/tmp` 별칭을 거친 경로는 G01 Bronze 경로 검사와 달라질 수 있어 `pwd -P`로 실제 경로를 고정했다. 문서의 Bash 블록 7개가 모두 `bash -n`을 통과했다.
- Mac과 Linux ARM64에서 실제 Spark `local[2]`로 Active·PIT·Backfill을 검증했다. 별도 합성 사본에서 첫 게시 디렉터리 동기화 장애가 이전 포인터를 보존했다. 재시도는 남은 같은 물리 사본을 활성화했고 정상 재사용은 포인터를 유지했다. v1 정확 참조는 손상된 원래 사본을 열었고 v2 정확·활성·보관 조회는 정상 복구본의 I01 간선과 F01 문서 검색 키·순위·점수를 확인했다.
- Linux Backend는 기존 패키지 이미지에서 UID/GID 10001, 읽기 전용 루트·소스·합성 입력·출력 마운트와 PySpark 미탑재를 확인했다. 구형 Reader `8176366`은 v1 정확 참조를 열고 v2 포인터는 거부했다. 새 Reader가 v1을 읽을 수 있어 Reader-first 전환이 가능하다. v2 활성화 후 구형 Reader로의 롤백은 적격 v1 사본과 포인터가 필요하다. [저장 계약](../contracts/serving/topic_v1.md#물리-게시물-및-포인터-v2)
- Python 387개, Vue 9개, S01 집중 144개가 통과했다. 기존 Event HTTP 회귀를 포함하며 Mermaid 11.12.0과 Chrome에서 README의 두 도식을 각각 SVG로 렌더링했다. 실행 예제의 검색 p50/p95 20.108/21.984 ms와 정상 재사용 p50 80.705–81.415 ms는 새 합성 실행 1회의 결과다. 위의 교대 측정과 재시도 동기화 비용은 각 조건의 기록을 유지한다.
- 완전 무캐시 이미지는 기존 환경에 정확한 Python 베이스 이미지와 오프라인 설치 재료가 없어 미검증이다. 실제 전원 장애, 새 프로필의 상위 경로 전체의 내구성, 운영 AMD64, 대규모 물리 사본 보관 및 동시 요청은 이번 검토 범위에서 검증되지 않았다.

## Topic Input JSONL 행 검증

위 수용 검토에서 기록한 행 구조 결함을 수정했다. `TopicInputs._read()`는 `members`, `vectors`, `changes` 각 JSONL에서 물리 체크섬을 확인한 뒤, 필드에 접근하기 전에 행이 객체인지와 필수 키가 있는지 확인한다. 오류는 세대를 거부하는 `ValueError`로 전달한다. 정상 게시 형식, 변경 ID, 논리 세대 계산과 권리 검증은 기존 계약을 따른다. [Topic Input 계약](../contracts/input/topic_input_v1.md) · [Serving 실패 상태](../contracts/serving/topic_v1.md#읽기-및-복구)

```bash
: "${nabi_runtime:?기존 런타임이 있는 .data의 절대 경로를 지정하세요}"
"$nabi_runtime/spark-dev/.venv/bin/python" -B -m pytest -q -p no:cacheprovider \
  tests/test_rights_input.py -k 'topic_input_jsonl or malformed_topic_input'
```

기준 `a7139f0`에서는 이 회귀 21개가 실패했다. 수정 후 모두 통과했다. 독립 점검에서 체크섬과 논리 다이제스트가 일치하는 합성 사본도 대조했다. 기준판이 허용했던 `members`의 `null`, `vectors`의 배열 행, `changes`의 `doc_id` 누락 행은 수정 후 거부됐다.

Mac의 기존 v1·v2 합성 Fixture에서 Topic Input 임시 사본만 바꿔 Active·PIT·Backfill 세 모드를 확인했다. 세 JSONL의 비객체 행을 적용한 18개 조합에서 신규 조회는 `None`, 고정 뷰의 재검증 및 응답 조합은 기존 세대·게시물 참조를 담은 `unavailable`이었다. 정상 바이트를 복원한 뒤 Manifest, 멤버, 세대 ID, 게시물 ID, 응답을 다시 대조했다. 추가 전용 적격 이전 세대 선택, 권리 철회 및 리비전 교체 시 제공 차단도 확인했다. 원본 합성 파일과 포인터는 보존했다.

## 63610ca 최종 수용 검증

직전 검토 후보 `a7139f0`는 런타임 `ed7a5d7`에서 전체 Python 387개, Vue 9개, 집중 회귀 144개가 통과했고 Topic Input의 비객체 변경 행에서 예외 전파를 재현했다. 현재 실행 후보 `63610ca`의 소스와 기존 합성 입력으로 다음 결과를 새로 확인했다. [최종 수용 판정](DEVELOPMENT_STATUS.md#s01--63610ca-최종-수용-판정)

- Mac ARM64에서 전체 Python 408개와 Vue 9개, 집중 회귀 165개가 통과했다. Python에는 Collector·Spark·S01 305개, 기존 Event HTTP·Backend·분석·FAISS 78개, AI 25개가 포함된다. 기존 PySpark UDF와 OpenTelemetry 경고는 각 1건이었다.
- Mac·Linux ARM64의 실제 Spark `local[2]`에서 Active·PIT·Backfill을 각각 재검증했다. 새 복구 사본의 디렉터리 동기화 실패가 이전 포인터를 보존했고, 다음 시도에 같은 물리 사본을 활성화했다. 정상 재사용에서는 포인터가 유지됐다. v1·v2 정확 참조, I01 간선 및 F01 문서 검색 키·순위·점수를 비교했다.
- Linux ARM64의 기존 Backend 이미지에서 UID/GID 10001, 읽기 전용 마운트 및 PySpark 미탑재를 확인했다. 구형 Reader가 v1 정확 참조를 읽고 v2 활성 포인터를 거부하는 점도 두 환경에서 확인했다. 신형 Reader가 v1을 지원하므로 Reader-first 전환이 가능하다. [게시와 복구 계약](../contracts/serving/topic_v1.md#물리-게시물-및-포인터-v2)
- 환경별로 세 JSONL × 세 모드 × 두 저장 버전의 18개 조합을 검사했다. 임시 사본에서 물리 체크섬이 일치하는 비객체 행을 사용했고, 신규 조회는 `None`, 고정 뷰의 읽기·재검증·응답 조합은 기존 식별자가 담긴 `unavailable`을 반환했다. 정상 입력을 복원하면 Manifest, 멤버, 세대·게시물 ID, 응답이 일치했다. 원본 Fixture와 포인터는 보존했다.
- 실제 전원 장애, 새 프로필 상위 경로의 내구성, 운영 AMD64와 승인된 실제 데이터, 대규모 보관 및 동시 요청은 미검증이다. 정확한 Python 베이스 이미지가 로컬에 없어 완전 무캐시 빌드도 미검증이다. 위 성능 표는 각 실행 조건의 과거 측정값으로 유지한다.
