# 사건·산업 매핑 재현과 학습

기존 `feat/industry-analysis`의 `e80ca87`는 한국은행 실측표의 코드·명칭·금액·셀을 읽고 1~2홉 경로를 탐색한다. 현재 구현은 당시 파서 및 `trade_paths()`를 호출해 사건의 산업 후보와 연결한다. [기존 거래 표 계약](../contracts/industry/bok_2020_v1.md) · [사건·산업 Gold 계약](../contracts/industry/event_mapping_v1.md)

## 재현 명령

저장소 루트에서 기존 Linux ARM64 Spark 이미지로 실행한다. 먼저 [Spark Gold 실습](SPARK_BATCH.md)으로 만든 합성 스냅샷을 `NABI_TREND_FIXTURE`에 지정한다. 다음 명령은 실제 BOK XLSX를 읽고, 산업 설명에 대응하는 **합성 벡터**를 사용한다.

```bash
nabi_industry_out="$(mktemp -d .data/industry-gold.XXXXXX)"
docker run --rm --network none --hostname localhost --workdir /workspace \
  --env PYTHONPATH=/workspace \
  --env 'PYSPARK_SUBMIT_ARGS=--master local[2] --conf spark.ui.enabled=false --conf spark.sql.shuffle.partitions=2 pyspark-shell' \
  --mount "type=bind,source=$PWD/analysis,target=/workspace/analysis,readonly" \
  --mount "type=bind,source=$PWD/jobs,target=/workspace/jobs,readonly" \
  --mount "type=bind,source=$PWD/tests,target=/workspace/tests,readonly" \
  --mount "type=bind,source=$NABI_TREND_FIXTURE,target=/fixtures/gold,readonly" \
  --mount "type=bind,source=$PWD/.data/industry-validation/bok-national-2020-producer-price-large-class.xlsx,target=/fixtures/bok.xlsx,readonly" \
  --mount "type=bind,source=$PWD/$nabi_industry_out,target=/artifacts" \
  nabi-spark-dev:4.1.4 python -B -m tests.spark_industry_scenario /fixtures/gold /fixtures/bok.xlsx /artifacts
```

`jobs/batch/industry_mapping.py`의 실제 CLI는 `--gold-root`, `--catalog-root`, `--space`, `--event-policy`, `--workbook`, `--profiles`, `--output-root`와 실험 설정 `--min-score`, `--max-matches`, `--max-hops`를 받는다. 샘플 스크립트는 한 사건을 `A` 농림수산품과 `C01` 음식료품에 매핑한다. `A → C01 → C05`의 `E7`, `I9` 셀과 거래액, 음수 거래 보존, Gold/카탈로그 세대, 재실행을 확인한다. 실험 임계값은 0.8이다. 같은 이미지에 소스 경로를 마운트해 `python -B -m pytest -q tests/test_event_industry.py`를 실행하면 단일·복수·미분류, 코드와 벡터 공간 검증, 순환과 중복 경로를 별도로 확인한다.

## 코드로 배우는 산업 분석

- **사건과 상품분류.** `analysis/industry_mapping.py`는 고정 카탈로그의 대표 문서를, 근거가 붙은 산업 설명 벡터와 비교한다. L2 정규화하면 벡터 내적이 코사인이 되며 가까운 산업이 높은 관련성 점수를 받는다. 원천 코드명은 2020년 한국은행 상품 분류에서 온다. 실제 사건·산업 설명에 대한 BGE-M3 벡터 생성과 타당도 측정은 후속 작업이다.
- **거래 방향과 그래프.** `analysis/industry.py`에서 행은 공급 상품, 열은 사용 부문이다. 한 셀은 1홉이며, 두 셀의 사용 코드와 다음 공급 코드가 같으면 방향이 이어지는 2홉이다. `path_rows`는 탐색 기준 산업이 공급 측인지 사용 측인지 나타내고 간선 자체의 방향을 보존한다. 가격·부호는 원표의 관측 거래이며 사건 영향 추정은 별도 연구 문제다.
- **Spark Join과 Gold.** `build_outputs`는 이미 게시된 Gold 사건 ID와 매핑 후보를 연결한다. 소규모 공식 표에서 기준 산업별 경로를 한 번 만들고, 산업 코드로 후보와 경로를 Spark에서 조인한다. 경로에서 펼친 간선을 사건과 원본 셀로 중복 제거하고 노드의 이름을 공식 표에서 조회한다. 작은 카탈로그와 프로파일의 코사인 비교는 Driver에서, 네트워크 행 조합은 Spark에서 수행한다. `spark-plan-0.log`의 `Join`, `Exchange`에서 재분배되는 키를 볼 수 있다.
- **세대 일관성.** 산업 Batch의 `analysis_generation`은 추세 Gold와 카탈로그의 정확한 세대를 참조한다. 기존 Gold의 점수와 시간창은 갱신하지 않는다. 이후 조회 서비스는 같은 `gold_generation`을 기준으로 두 산출물을 합친다.

## 검증 결과

Linux ARM64 Docker에서 실측 원본과 합성 사건을 연결했다. `A`와 `C01`을 기준으로 경로 3,932개, 고유 거래 간선 1,024개, 노드 33개를 게시했다. 간선 1,024개 모두 원본 셀·공급 코드·사용 코드·금액과 일치했고 음수 거래 9개를 보존했다. `A → C01 → C05` 경로의 거래액은 `E7`에서 38,265,702백만원, `I9`에서 1,499,754백만원이다. 재실행은 동일 산업 세대를 재사용했다. 로컬 결과와 Spark 계획은 `.data/industry-gold.ehXtyl/`에 있다. 이 실험은 합성 프로파일 3개만 비교했으며, 전체 산업 설명 기반 BGE-M3 매핑과 운영 AMD64 검증은 남아 있다.
