# Topic 산업 매핑 I01

## 의미 매핑과 공식 거래

```mermaid
flowchart TD
    G["G01과 고정 Catalog"] --> C["Centroid로 산업 후보 선정"]
    P["같은 공간의 산업 프로파일"] --> C
    C --> M["소속 문서로 근거 확인"]
    D["Topic Input과 Silver"] --> M
    M -->|매핑 상품 코드| T["공급에서 사용으로 1~2홉"]
    B[("한국은행 2020년 실측표")] --> T
    T --> I[("I01 · 산업 Gold")]
    M --> I
```

I01a–c는 Catalog 전체 소속을 사용하며 G01의 시간창과 다른 분석 모집단을 명시한다. Driver가 고정 G01·Catalog·Input·Silver와 동일 모델 공간의 산업 프로파일을 확인하고 Centroid 후보를 선별한다. Spark는 문서·리비전·벡터 키를 고정해 후보의 개별 문서 점수를 계산하고 Topic과 산업의 조합별 근거 최대 한 건을 선택한다. 검증된 매핑의 공식 경로를 Spark에서 연결해 원천 셀 단위로 중복 제거한다. Event 산업 Gold와 Topic 탐지 및 trend-v1은 기존 실행 경로를 사용한다. [승인 ADR](adr/0006-topic-industry-mapping.md) · [6개 테이블 계약](../contracts/industry/topic_mapping_v1.md)

[매핑 구현](../jobs/batch/topic_industry_mapping.py#L82-L135)은 후보의 의미 관련성 점수와 근거 문서 점수를 구분한다. 복합 주제에서는 소수 문서의 산업 신호가 중심 벡터에서 약해질 수 있다. 근거가 부족하면 매핑이 없을 수 있다. 아래 합성 실습은 실측 거래표와 합성 프로파일을 사용한다.

[산업연관표](../contracts/industry/bok_2020_v1.md)는 2020년 전국 생산자가격 33×33 중간거래 행렬이다. 공급 행에서 사용 열로 이동하며 거래액의 백만원 단위, 부호와 원본 셀을 보존한다. 의미 점수·공식 거래액·시간창별 추세는 서로 다른 지표다. 실제 경제적 영향은 별도 가설이다. 매핑이 필요 없는 표 조회는 [DF06 계획](DF02_DOCUMENT_CONTRACT.md#df06-산업연관표-독립-조회)이다. [그래프 출력 규모 실험](../benchmarks/topic_industry.py)

## 실행

기존 Mac Spark 환경의 JDK·가상환경을 사용한다. 아래 예제에서 `nabi_source`는 원본 XLSX와 런타임을 보유한 기본 저장소의 절대 경로다. 별도 worktree에서는 그 worktree의 루트에서 실행한다.

```bash
nabi_source="/absolute/path/to/navi"
nabi_runtime="$nabi_source/.data/spark-dev"
nabi_workbook="$nabi_source/.data/industry-validation/bok-national-2020-producer-price-large-class.xlsx"
nabi_industry_dir="$(mktemp -d /tmp/nabi-topic-industry.XXXXXX)"
export JAVA_HOME="$nabi_runtime/jdk/jdk-17.0.21.1+2/Contents/Home"
export PYSPARK_PYTHON="$nabi_runtime/.venv/bin/python" SPARK_LOCAL_IP=127.0.0.1
export PYTHONPATH="$PWD:$PWD/collectors" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
export PYSPARK_SUBMIT_ARGS='--master local[2] --conf spark.ui.enabled=false --conf spark.sql.shuffle.partitions=2 pyspark-shell'
"$PYSPARK_PYTHON" -B -m tests.topic_industry_scenario "$nabi_industry_dir" "$nabi_workbook" --explain
"$PYSPARK_PYTHON" -B -m pytest -q -rs -p no:cacheprovider collectors/tests tests
"$PYSPARK_PYTHON" -B -m benchmarks.topic_industry "$nabi_workbook" --topics 1 10 100 --members 3
```

Standalone은 기존 Linux ARM64 Spark 이미지로 Master·Worker·Driver를 기동한다. Driver에 `analysis`, `jobs`, `collectors`, `tests`, 승인된 로컬 XLSX와 새 산출물 경로를 마운트한다. `PYSPARK_SUBMIT_ARGS='--properties-file /opt/nabi/spark-defaults.conf pyspark-shell'`로 같은 시나리오를 실행한다. Spark 전용 Compose는 (기본 파일 기준) Driver에 `../../collectors:/opt/nabi/collectors:ro`, `../../tests:/opt/nabi/tests:ro`만 추가하면 된다. 모의 AI나 실제 API 호출 없이 명시적인 Fixture 임베딩을 사용한다.

기존 입력에 직접 적용하는 CLI는 `python -B -m jobs.batch.topic_industry_gold`의 `capture`, `run`, `read`다.

- 세 명령 모두 `--workbook`, `--profiles`, `--settings`, `--space`를 받는다. 설정 JSON의 합성 예는 `{"candidate_min_score":0.8,"evidence_min_score":0.79,"max_candidates":3,"max_hops":2}`다. 프로파일 JSON은 Event 프로파일 스키마에 `profile_version`과 `generation_method: synthetic_fixture`를 추가한다.
- `capture --capture-root <private-root>`는 확인 당시 가용 시각과 해시를 자체 파일명 해시로 고정한다. 현재 PIT를 진행하려면 이 캡처를 **G01 입력 캡처 전에** 확보한다. 이후 만든 캡처와 이전 G01의 조합은 Backfill G01을 참조할 수 있다.
- `run`과 `read`는 `--topic-gold-profile <G01-root>/v1/mock/<namespace>/<settings-id>`, `--topic-gold-generation <hash>`, `--output-root` 및 G01과 같은 `--silver-root`, `--collection-root`, `--input-root`, `--catalog`, `--rights`, `--policy`를 받는다. 활성 결과는 `--mode pit --active`, 보관한 PIT 결과는 `--mode pit`, 재계산은 `--mode backfill`이다. `run`에는 `--capture <hash.json>`을 지정한다. `run --explain`은 근거 순위와 경로 조인의 계획을 출력한다.

### 정확 조회와 fallback

| 읽기 옵션 | 선택 범위 |
|---|---|
| `read --capture <hash.json>` | 고정 G01과 캡처에서 결정한 정확한 I01 세대를 읽는다. 캡처나 산출물이 부적격이면 다른 세대를 반환하지 않는다. |
| `read --capture-root <private-root> --industry-generation <hash>` | 지정한 불변 세대 하나를 직접 확인한다. `--capture`와 ID를 함께 지정한 경우 둘 다 일치해야 한다. |
| `read --capture-root <private-root> --mode pit --active` | 요청한 활성 G01을 기준으로 I01 현재 포인터, 이후 이전 포인터를 검사한다. 후보마다 자신의 캡처를 직접 검증한다. |
| `read --capture-root <private-root> --mode pit` 또는 `--mode backfill` | 요청한 G01·프로필·모드에서 유효한 보관 Manifest를 찾아 새 항목부터 검사한다. 포인터에서 제외된 과거 세대도 조회할 수 있다. |

후보는 G01의 `analysis_as_of`, `input_as_of`, 산업 입력의 가용 시각을 정규화한 UTC 순으로 비교한다. 보관 선택에서 완전한 동률은 세대 ID로 결정한다. 해당 범위의 Manifest만 순위에 포함하고 산출물 체크섬, 자체 캡처, 정확한 상위 참조와 현재 권리를 검사한다. 파일 손상이나 JSON 파싱 실패는 해당 후보만 제외한다. 성공 JSON에는 `generation`, `selection`, `fallback`, `previous`, `manifest`를 포함한다. `previous`는 활성 포인터의 이전 슬롯을 뜻하고, 보관 모드의 `fallback`은 순위를 확인할 수 있는 선행 후보가 거절됐음을 뜻한다. 적격 결과가 없으면 `unavailable`, 요청 범위 검증에 실패하면 `invalid_read_scope`를 반환하고 종료한다.

보관 조회는 새 포인터를 쓰지 않는다. 동일 입력을 다시 실행하면 기존 유효 세대를 재사용한다. 동일 ID의 손상 세대는 현장에서 덮어쓰지 않는다. 보관 탐색은 해당 프로필의 Manifest를 읽는 로컬 탐색이며, 전체 파일 무결성 계산은 실제 후보에만 적용한다.

## 확인한 합성 결과

| 항목 | 실측 |
|---|---|
| 분석 입력 | Topic 1개, Catalog 소속 3건, 프로파일 3개, Centroid 비교 3회와 후보 2개. 근거 문서 비교는 소속 조인 전 후보 2행에서 조인 후 6행이며, 같은 세 프로파일을 모두 문서와 비교하면 9회다. 승인된 실제 프로파일 33개가 있다고 가정하면 Topic당 Centroid 33회, 후보 두 개의 근거 6회, 전체 문서 비교 99회다. |
| 데이터 정합성 | 상태 1행, 매핑·근거 각 2행, 33개 노드, 1,024개 간선, 3,932개 경로. 1홉 129개, 2홉 3,803개. 부호 있는 공유 셀 발생 7,735행을 1,024행으로 중복 제거하고 9개 음수 및 `E7`·`I9`를 원본과 대조했다. |
| Mac 로컬 | 첫 I01 생성·검증·게시 4.118초. 8개 Parquet 337,319바이트, 체크섬·산출물 검증 0.002507초, 잠금·게시 0.002528초. |
| Linux ARM64 Standalone | 첫 I01 생성·검증·게시 4.778초. 8개 Parquet 333,396바이트, 산출물 검증 0.023086초, 잠금·게시 0.007939초. `BroadcastHashJoin`, `SortMergeJoin`, `Exchange`, `Window`를 확인했다. |
| Standalone 애플리케이션 전체 | G01·I01 및 읽기 검증 전체의 성공 태스크 1,259개. Shuffle read/write 1,552,808/1,549,164바이트, memory/disk spill 0바이트. 최대 태스크 실행 메모리 16,845,760바이트. Driver/Executor RSS나 I01 단독 Shuffle로 해석하지 않는다. |
| 증거와 장애 복구 | 동일 세대 재사용, 사후 PIT 거절과 Backfill 분리, G01 활성 세대 변경 뒤 이전 I01 차단, 근거로 선택되지 않은 Centroid 기여 문서의 철회, Manifest·프로파일 변경 거부, 부분 쓰기·포인터 교체 전후 장애·동시 작성·정확한 상위 세대 fallback을 검증했다. |

위의 시간은 각 환경 첫 게시 1회이고 시작 상태와 JVM 준비 비용이 다르다. 실행 속도 개선율은 산정하지 않았다. [출력 규모 비교](../benchmarks/topic_industry.py)는 같은 두 기준 상품의 경로를 실제 공식 표에서 열거한 뒤 동일 Topic 반복을 가정한다. 1홉만 사용하면 1개 Topic에서 경로 129개와 간선 127개, 2홉까지 포함하면 3,932개와 1,024개다. 같은 관계를 Topic 100개에 게시한다고 가정하면 경로 393,200행과 Topic별 간선 102,400행이며, 공유하는 실제 원천 셀은 여전히 1,024개다. 이 계산은 Spark에서 Topic 100개를 수행한 처리량 측정이 아니다.

비교법 D는 직교 하위 주제의 소수 정보를 놓칠 수 있다. 축별 동일 소속 Fixture에서 코사인은 각각 0.707106781187이고 합성 기준 0.8에서는 두 산업이 후보에서 빠진다. 후보 한도·근거 적합성·공식 설명의 효과는 향후 권리 확인한 실제 자료에서 평가한다. 현재 Topic Input·Catalog 읽기는 고정 로컬 파일과 기존 합성 상한을 사용한다. 문서·Topic이 늘면 Driver의 메타데이터와 Spark의 근거 조인·거래 경로 행 수를 각각 계측한다.

## 후속 소비 계약

F01은 고정 G01과 Topic Input/Catalog의 벡터를 사용한다. 산업 필터가 필요한 경우에만 정확한 I01 세대의 `topic_industries`를 연결한다. S01은 `dataset`, `topic_id`, `topic_gold_generation`, 산업 `generation_id` 및 두 Manifest의 권리·계보가 일치할 때 같은 제공 세대로 묶는다. I01의 내부 문서 식별 참조에는 별도의 Evidence 표시 판정이 필요하다. Topic 검색·Serving·API·UI의 합성 통합을 완료했다. 국내 실제 Topic의 매핑 품질, AMD64와 운영 자동화는 후속 검증이다.

D01은 검증된 2020년 거래표와 1·2홉 로직을 재사용한다. 기존 `synthetic_fixture`에서 사용한 프로파일과 실제 상품코드 33개 프로파일의 생성 근거를 분리한다. 실제 입력은 공식 명칭·정의·대표 상품의 이용 범위를 확인한 뒤 정책뉴스와 동일한 BGE-M3 공간에서 생성한다. 후속 연장표는 원천·기준년·분류·시트·단위를 검증한 별도 입력으로 다룬다. [산업 프로파일과 연장표 검토](D01_SOURCE_READINESS.md#한국은행-2020년-실측표와-산업-프로파일)
