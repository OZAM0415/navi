# 권리·Coverage·Topic 입력 v1

기존 정책 기반 게시물과 합성 재현의 호환 기록이다. 일반 실제 분석의 새 실행 명령은 운영 가이드를 사용한다. [실제 대기열과 게시 전환](../infra/ops/README.md#실제-문서-임베딩-대기열-복구)

Topic 카탈로그 앞단에서 새 계약을 검증하는 합성 Batch 경로다. 기존 Bronze v1, Silver v1, Embedding State, Event 카탈로그와 `trend-v1`은 기존 경로로 계속 처리한다. 신규 CLI는 Mock Collector와 가상 증거만 사용한다. 실제 정책뉴스의 추가 호출, AI 전송·검색, 운영 반영은 별도 승인 대상이다.

| 경계 | 계약과 구현 |
|---|---|
| 권리 | [출처 정책 v1](../contracts/input/source_rights_v1.md) · [권리 평가와 잠금](../analysis/source_rights.py) |
| 수집 실행 | [시도·Coverage v1](../contracts/input/collection_coverage_v1.md) · [Collector Journal](../collectors/nabi_collector/collection_runs.py) |
| Coverage | [윈도우 판정·해시 게시](../jobs/batch/collection_coverage.py) |
| Topic 입력 | [Topic 입력 v1](../contracts/input/topic_input_v1.md) · [Spark 조인·세대 게시](../jobs/batch/topic_input.py) |

## 합성 Collector → Coverage 재현

기존 Python 환경에서 저장소 루트를 기준으로 실행한다. 예제의 게시 시각 구간은 Mock Collector가 제공하는 가상의 2025년 1월 15일 문서 두 건을 확인하기 위한 범위다. `--coverage-evidence-ref`는 그 범위의 확인 근거이며, 생략 시 높은 건수만으로 완료 판정하지 않는다.

```bash
nabi_demo="$(mktemp -d)"
nabi_python="$PWD/.data/spark-dev/.venv/bin/python"
cat > "$nabi_demo/window.json" <<'JSON'
{"dataset":"mock","source":"mock","collection_scope":"fixture","time_basis":"published_at","window_start":"2025-01-15T00:00:00Z","window_end":"2025-01-16T00:00:00Z","mode":"backfill"}
JSON

"$nabi_python" -B -m collectors.nabi_collector \
  --source mock --collection-id window-fixture --data-dir "$nabi_demo/collector" \
  --coverage-window "$nabi_demo/window.json" --coverage-evidence-ref fixture/window
nabi_coverage="$("$nabi_python" -B -m jobs.batch.collection_coverage \
  --data-root "$nabi_demo/collector" --window "$nabi_demo/window.json" --output "$nabi_demo/coverage")"
cat "$nabi_coverage"
```

정상 출력은 `complete`, `observed_count=2`다. Collector의 동일 ID 재실행은 Bronze와 실행 증거를 재사용한다. 이어 Coverage CLI를 실행하면 동일 파일을 돌려준다. `collected_at` 기준으로 같은 과거 구간을 요청하면 지금 수집한 시각이 그 범위에 속하지 않아 `partial`로 판정한다.

## Spark 입력과 복구 재현

[기존 Spark 환경](../infra/spark/README.md)에서 Python·Java를 지정하고 실행한다. 테스트는 기존 Structured Streaming CLI를 호출해 임시 경로에 세 리비전을 게시하고, 완료 상태 파일을 가상 벡터로 구성한다. 현재 관측을 고른 뒤 정확한 문서·리비전·모델 공간으로 조인하며, 기존 완료 상태를 다시 추론하지 않는다. 최신 리비전의 권리 철회 후에도 이전 리비전은 선택하지 않는다. Silver, 체크포인트, 완료 상태 바이트는 전후 동일하다.

```bash
nabi_runtime="$PWD/.data/spark-dev"
export JAVA_HOME="$nabi_runtime/jdk/jdk-17.0.21.1+2/Contents/Home"
export PYSPARK_PYTHON="$nabi_runtime/.venv/bin/python" SPARK_LOCAL_IP=127.0.0.1
export PYSPARK_DRIVER_PYTHON="$PYSPARK_PYTHON"
export PYSPARK_SUBMIT_ARGS='--master local[2] --conf spark.ui.enabled=false --conf spark.sql.shuffle.partitions=2 pyspark-shell'
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 "$PYSPARK_PYTHON" -B -m pytest \
  -q -p no:cacheprovider tests/test_collection_coverage.py tests/test_rights_input.py tests/test_topic_input_spark.py
```

권리 정책 작성과 Topic의 최종 포인터 교환은 같은 파일 락으로 직렬화한다. 계산 중 권리가 바뀌면 staging 게시를 취소한다. 동일 세대의 시간이 경과해 권한이 만료된 경우도 읽기에서 차단한다. 이전 세대의 읽기 복구는 최신 권리가 일치하고 현재 세대와 차이가 추가뿐일 때 적용한다. 현재 게시본이 훼손되면 해당 세대를 복원할 때까지 변경 기록의 새 게시를 보류한다. 포인터 갱신 직전 중단된 완성본은 재실행에서 검증해 재사용한다.

문제가 생기면 신규 Coverage·Topic 빌더의 실행을 중지하고 기존 Collector·Silver·Event CLI와 포인터를 그대로 사용한다. 신규 세대의 복구가 필요한 경우 `TopicInputs.read_current`의 권리 검증을 사용한다. 운영 Backend가 이 계약으로 실제 조회를 차단하거나 자동 전환하는 동작은 이후 실데이터 활성화의 수용 기준이다.
