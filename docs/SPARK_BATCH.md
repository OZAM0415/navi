# Spark Batch 재현과 학습

[Gold 사건 시계열 계약](../contracts/gold/trends_v1.md)의 실행 진입점은 `jobs/batch/trends.py`다. `--discover-events`는 기존 카탈로그 Batch 작성기를 먼저 호출해 신규 후보를 발견하고 중심을 갱신한다. 이 옵션을 생략하면 이미 확정된 카탈로그를 읽는다. 대량 문서 집계는 두 경로 모두 Spark DataFrame에서 수행한다. 현재 카탈로그 작성기는 단일 JSON과 Python 그룹 비교를 사용하는 초기 규모용 코드이며 Spark는 그 세대에서 사건 식별자와 리비전 키만 투영한다.

## 합성 시나리오 재현

저장소 루트에서 기존 Linux ARM64 Spark 이미지로 실행한다. 출력에 사용한 임시 경로와 실행 계획은 Git 제외 경로에 남는다.

```bash
nabi_gold_run="$(mktemp -d .data/batch-gold.XXXXXX)"
docker run --rm --network none --hostname localhost --workdir /workspace \
  --env PYTHONPATH=/workspace \
  --env 'PYSPARK_SUBMIT_ARGS=--master local[2] --conf spark.ui.enabled=false --conf spark.sql.shuffle.partitions=2 pyspark-shell' \
  --mount "type=bind,source=$PWD/analysis,target=/workspace/analysis,readonly" \
  --mount "type=bind,source=$PWD/jobs,target=/workspace/jobs,readonly" \
  --mount "type=bind,source=$PWD/tests,target=/workspace/tests,readonly" \
  --mount "type=bind,source=$PWD/$nabi_gold_run,target=/artifacts" \
  nabi-spark-dev:4.1.4 python -B -m tests.spark_gold_scenario /artifacts
```

이 명령은 Silver fixture와 카탈로그 관측을 게시하고 실제 Batch CLI를 두 번 호출한다. 리비전 중복 및 늦게 처리된 배치를 걸러 최신 두 시간창에서 문서 수 `1 → 2`, 기준선 1을 확인한다. 재실행은 같은 세대를 재사용한다. 실제 Parquet 한 테이블을 쓴 뒤 오류를 주입해 이전 정상 세대가 유지되는지 점검한다. 같은 이미지에 소스를 마운트해 `python -B -m pytest -q tests/test_gold_batch.py`를 실행하면 1→10, 500→700, 감소, 미확인·0 기준선, 출처 수, 지속성, 가중치 변경과 포인터 전후 장애를 추가로 확인할 수 있다.

로컬 Standalone에서는 합성 `silver/`, `catalog/` 및 `space.json`, `policy.json`, `settings.json`, `coverage.jsonl`을 Spark 공유 데이터 경로의 실험 폴더에 둔다. 해당 컨테이너 경로를 `NABI_GOLD_FIXTURE`에 지정한다.

```bash
docker compose -f infra/spark/compose.yaml exec -T spark-driver spark-submit \
  --properties-file /opt/nabi/spark-defaults.conf /opt/nabi/jobs/batch/trends.py \
  --silver-root "$NABI_GOLD_FIXTURE/silver" --catalog-root "$NABI_GOLD_FIXTURE/catalog" \
  --gold-root "$NABI_GOLD_FIXTURE/standalone-gold" --space "$NABI_GOLD_FIXTURE/space.json" \
  --event-policy "$NABI_GOLD_FIXTURE/policy.json" --settings "$NABI_GOLD_FIXTURE/settings.json" \
  --coverage "$NABI_GOLD_FIXTURE/coverage.jsonl" --as-of 2026-12-05T12:05:00Z --explain
```

## 실행 계획 읽기

| 개념 | 구현과 관찰 지점 |
|---|---|
| Spark Batch와 DataFrame | `select_silver`에서 확정 배치를 고정한다. Spark는 Parquet와 카탈로그의 리비전 키를 읽으며 사건별 집계, 시계열 및 저장을 분산 연산으로 처리한다. `--discover-events`로 재사용하는 사건 생성은 소규모 카탈로그용 계산이다. |
| GroupBy와 Window | 원천별 건수와 시간창 언급을 `groupBy`·`agg`로 묶는다. 밀집한 달력에서 `Window.partitionBy("event_id").orderBy("window_epoch")`와 과거 행의 범위를 정의해 기준선을 만든다. 현재 창은 성장 기준선에서 빠지고 지속성에 포함된다. |
| Shuffle과 Partition | 사건 ID·창·출처를 키로 조인하거나 집계할 때 같은 키를 묶기 위한 `Exchange`가 생긴다. 실험은 Spark 셔플 파티션 2개를 사용한다. 실제 데이터에서 키 편향과 셔플 크기를 확인한 뒤 파티셔닝과 compaction을 검토한다. |
| Spark 실행 계획 | CLI에 `--explain`을 넣으면 `HashAggregate`, `Exchange`, `Window`, Parquet 스캔을 확인할 수 있다. 통합 시나리오의 `spark-plan.log`에서 찾아보고 어느 키로 데이터를 재분배하는지 확인한다. |
| 정규화·저표본 | 절대량의 로그 변환과 증가의 평활 분모가 서로 다른 규모를 비교한다. 1→10의 원래 증가율은 크지만 성장 점수는 작은 표본의 급등이 순위를 지배하는 것을 줄인다. |
| 결측값과 신뢰도 | 달력에 값이 없을 때 원천 완료 증거와 사건의 시간 근거가 있으면 확인된 0으로 기록한다. 증거가 없는 기준선에는 결측 상태를 붙이고 점수와 신뢰도를 독립적으로 보존한다. |
| Gold·역할 분리 | Streaming과 AI 소비자는 입력 관측과 결과를 계속 게시한다. Batch는 고정 입력에 대해 사건 카탈로그와 Gold를 게시하며 서빙은 Gold 포인터가 승인한 세대를 읽는다. Gold를 연동한 FAISS·FastAPI·Vue와 산업 점수는 후속 단계다. |
