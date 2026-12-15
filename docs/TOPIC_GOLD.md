# Topic Gold 합성 실행과 복구

[Topic Gold v1](../contracts/gold/topic_trends_v1.md)과 [ADR 0005](adr/0005-topic-gold.md)의 구현이다. 아래 합성 실습은 실제 수집이나 추론을 활성화하지 않는다. 실제 프로필은 [운영 설정](../infra/ops/README.md)과 선택 소스 범위를 사용한다. Event Gold와 별개의 출력 경로를 쓴다.

## 관측량과 점수

```mermaid
flowchart TD
    SIL["Silver · 문서와 계보"] --> CAP["Gold 입력 고정"]
    LOG["수집·처리 증거가 있는 경우"] -.-> CAP
    TOP["Topic Input과 Catalog"] --> CAP
    CAP --> WIN["Spark · 시간창별 집계"]
    WIN --> SCORE["trend-v1 · 요소별 점수"]
    SCORE --> G[("G01 · Parquet 7개 표")]
```

[고정한 입력](../jobs/batch/topic_gold_inputs.py)에서 소속 관계와 적격 리비전을 대조한다. [Spark 집계](../jobs/batch/topic_trends.py)는 전체 문서 합집합과 Topic별 소속 수를 구분한다. 한 문서가 여러 Topic에 기여해도 전체에서 중복 집계하지 않는다. [게시 결과](../jobs/batch/topic_gold_publication.py)는 Topic 목록과 Topic별·전체의 시간창, 출처별·기관별 내역이다.

| 트렌드 요소 | 기본 가중치 | 계산 관점 |
|---|---:|---|
| 절대 언급량 | 40% | 시간창의 고유 문서 규모 |
| 증가 추세 | 25% | 과거 기준선 대비 증감과 저표본 보정 |
| 출처 다양성 | 15% | 관측 가능한 출처 수와 참여 범위 |
| 지속성 | 10% | 여러 시간창에 걸친 관측 여부 |
| 최신성 | 10% | 시간창 안에서 마지막 언급이 관측된 상대 위치 |

[공통 점수 함수](../jobs/batch/scoring.py#L62-L110)는 양의 가중치를 받는 요소가 모두 계산될 때만 종합 점수를 낸다. 적은 문서에서 큰 증가율이 나와도 규모·지속성을 함께 평가한다. 기준선이 필요한 시간축에서 근거가 부족하면 `insufficient_baseline`이다. [점수 계약](../contracts/gold/trends_v1.md)

[현재 캡처](../jobs/batch/topic_gold_inputs.py#L250-L261)는 Mock에서만 시간창별 수집 증거를 채운다. 점선이 이 조건부 입력이다. 실제 입력은 Silver와 계보로 관측한 범위이며 전체 원천의 수집 완전성을 보장하지 않는다. 근거가 없으면 미확인으로 남긴다. 실제 정책뉴스 설정은 `collected_at` 관측이다. 이때 기준선 상태는 `observation_only`이고, 단일 출처에서 수집 범위가 완전해도 다양성은 `single_source_cohort`다. 이 설정과 기본 가중치에서는 `trend_score=null`이다. 관측 문서 0건, 집계 근거 부족, Job 실패를 구별한다. [설정 예시](../infra/ops/topic-scoring.example.json)

## 연산·책임 경계

- `topic_gold_inputs.capture_inputs()`에서 확정 Silver 파일, Topic Input, 일치하는 Catalog, 사용 가능한 수집 증거와 소스 범위(과거 프로필은 권리 스냅샷)을 캡처한다. 새 캡처에 현재 확인 시각을 부여한다. 늦게 확보한 자료로 이전 시점을 재구성하려면 Backfill로 기록한다.
- `topic_gold.article_inputs()`는 정확한 최신 리비전과 적용 권리를 대조하고, 캡처된 수집 범위의 lineage 문서를 분석 입력으로 만든다. `processed_coverage()`는 확인된 Bronze의 파일·행 해시별 수집, Silver 계보, 격리를 대조하고 현재 문서의 권리 제외·임베딩 대기를 구별한다. 기존 Coverage 판정의 공개 동작은 유지한다.
- `topic_trends.build_topic_gold()`는 출처·기관별 분모와 소속 문서 합집합을 먼저 확보한다. 문서와 Topic의 다대다 조인 이후에는 Topic별 사실을 집계한다. `score_windows(..., entity_key="topic_id")`의 공식·가중치는 Event와 같다.
- `topic_gold_publication.publish()`는 임시 Parquet, 체크섬, 현재 입력·권리 검증과 포인터 승격을 조정한다. `read_current()`는 한 manifest의 전체 세대를 반환하고 이전·오래된 입력의 상태를 표시한다. 현재 Backend는 [S01이 게시한 읽기 모델](TOPIC_SERVING.md#게시-세대와-조회)을 사용한다.

## Mac 합성 종단간

기존 Python, PySpark와 JDK를 사용한다. 이 checkout이 별도 worktree라면 `nabi_runtime`을 기존 기본 저장소 밑의 `.data/spark-dev` 절대 경로에 지정한다.

```bash
nabi_runtime="/absolute/path/to/.data/spark-dev"
nabi_gold_dir="$(mktemp -d /tmp/nabi-topic-gold.XXXXXX)"
export JAVA_HOME="$nabi_runtime/jdk/jdk-17.0.21.1+2/Contents/Home"
export PYSPARK_PYTHON="$nabi_runtime/.venv/bin/python" SPARK_LOCAL_IP=127.0.0.1
export PYTHONPATH="$PWD:$PWD/collectors" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
export PYSPARK_SUBMIT_ARGS='--master local[2] --conf spark.ui.enabled=false --conf spark.sql.shuffle.partitions=2 pyspark-shell'
"$PYSPARK_PYTHON" -B tests/topic_gold_scenario.py "$nabi_gold_dir/scenario" --explain
"$PYSPARK_PYTHON" -B -m benchmarks.topic_gold 4 1200
"$PYSPARK_PYTHON" -B -m pytest -q -rs -p no:cacheprovider collectors/tests tests
```

시나리오는 승인된 합성 스코프에 6줄을 수집해 Silver 계보 5줄·격리 1줄을 검증한다. 다른 스코프의 문서 하나를 비롯한 Topic Input 전체 5건 중 Gold 적격 4, 소속 3, 미할당 1을 검증한다. 반복 수집, 동일 세대 재사용, 별도 Backfill의 기존 활성 포인터 보존, 현재 권리 변경 후 조회 차단을 확인한다. 기관이 포함된 복수 출처 비교는 Spark DataFrame fixture를 사용한다. 벤치마크 1,200건은 집계 함수만 비교하며 현재 upstream Topic Input의 1,000건 검증 상한을 확장하지 않는다.

Linux ARM64 Standalone에서는 기존 `infra/spark/compose.yaml`과 Collector·tests를 마운트하는 `compose.mvp.yaml`을 함께 사용한다. `spark` 사용자가 등록된 검증된 기존 Spark 이미지를 선택한다. 신규 검증 Compose 프로젝트의 Driver에서 `PYSPARK_SUBMIT_ARGS=--properties-file /opt/nabi/spark-defaults.conf pyspark-shell`로 `python -B /opt/nabi/tests/topic_gold_scenario.py /nabi/data/<새-경로> --explain`을 실행한다.

## 기존 합성 입력의 CLI

`python -B -m jobs.batch.topic_gold`의 `capture`, `run`, `read`가 각각 고정 입력 작성, 새 세대 게시, 현재 읽기 검증을 맡는다. 공통 인수는 `--silver-root`, `--collection-root`, `--input-root`, `--catalog`, `--rights`, `--space`, `--policy`다. Collection root는 Bronze와 시도 증거가 함께 있는 상위 경로다. Silver 스트림의 `available-now` 종료와 Topic Batch 게시를 확인한 뒤 사용한다.

- `capture --profile <profile.json> --capture-root <private-root>`는 이후 현재 분석에 사용할 수 있는 명세 경로를 출력한다. 프로필은 `scoring`에 기존 Settings, `collections`에 출처별 `scope`·수집 `mode`, `publishers`에 기관 ID별 출처와 승인된 Silver 문자열 배열을 가진다. 예를 들어 `{"p1":{"mock":["Synthetic publisher"]}}`를 명시할 수 있다.
- `run --capture <capture.json> --gold-root <private-root> --mode pit --active`는 해당 캡처를 활성 프로필에 게시한다. `--active`를 생략하면 PIT 결과가 별도 저장된다. `capture`에 과거 `--analysis-as-of`를 주고 `run --mode backfill`로 실행하면 그 이후 자료를 과거 창에 재계산한다.
- `read --capture <capture.json> --gold-root <private-root> --mode pit --active`는 현재 적격 세대와 `previous`·`stale` 여부를 출력한다. 입력이 이미 최신이 아니더라도 이전 보고서를 안전하게 읽을 수 있는지는 현재 리비전·권리로 검증한다. 상태 판정이 불가능하면 오류로 종료한다.
- manifest의 `identity`는 분석·계약 버전, 프로필·모드, 두 기준시각, 고정 입력 명세 해시와 본문, 점수 버전을 담는다. 본문에서 I01/F01/S01의 정확한 Catalog, Topic Input, Silver, Coverage, 권리·모델·Topic 정책 참조를 얻는다.

## 장애 대응

포인터는 변경됐는지 실제로 확인한다. 중단된 staging은 활성 포인터에서 보이지 않는다. 불변 세대가 이미 완성돼 있다면 동일 입력으로 안전하게 재실행한다. 승격 이전에 권리가 변경되거나 파일이 손상되면 최신 적격 산출물을 다시 확인한다. 이전 세대의 데이터가 더는 적격하지 않으면 조회를 보류한다. 보존 파일이나 체크포인트를 초기화하지 않는다.

실제 운영에서의 상시 스트림·동시 승격, 적격 출처 기반 발행 기관 정규화·독립 기원 판별, 실제 AMD64 자원·시계열 품질은 별도 검증이다.
