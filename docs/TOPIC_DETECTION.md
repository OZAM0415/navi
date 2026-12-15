# Topic Catalog와 탐지 검증

[권리·Coverage·Topic 입력 v1](RIGHTS_INPUT_V1.md)의 합성 세대에서 시작한다. [Topic Catalog 계약](../contracts/topics/catalog_v1.md)은 기존 Event와 별도이며 Event 링크는 동일 임베딩 공간의 확정 Event 세대에서 현재 적격 리비전을 공유하는 경우에 기록한다. Topic Gold·산업·검색·화면 게시와 실자료 권리는 후속 단계다.

## 처리 흐름

| 단계 | 실제 책임 |
|---|---|
| 입력 통지 | `enqueue`는 현재 권리와 Input manifest를 확인하고 현재 입력·고정 카탈로그·정책의 조합을 불변 JSON 한 파일로 게시한다. 입력 자체와 운영 데이터는 변경하지 않는다. |
| Structured Streaming | `readStream.text` → `foreachBatch`. Executor에서 통지를 읽고 Spark SQL 스키마와 제한된 collect를 적용한다. Driver가 고정 세대를 검증하고 두 코사인을 계산한다. 새 파일은 최대 1개씩 읽는다. 명시적 broadcast·벡터 shuffle은 없다. Spark는 read/parse/limit을 실행하며 실행 계획에 따른 limit 교환은 클러스터 설정의 영향을 받는다. |
| Batch | Spark DataFrame이 입력 멤버 JSONL에서 `doc_id`와 시각을 읽어 Pending 날짜 범위의 키를 Driver에 돌려준다. 이 스캔·UTC 필터·projection에 명시적 join, repartition 또는 broadcast를 사용하지 않는다. Python Driver가 이미 검증된 벡터로 집계, Complete-link, 승인 검증, 파일 게시를 수행한다. |

[실험 정책](../analysis/topic_policy.synthetic.json)의 Anchor 0.78·Centroid 0.82와 Batch 발견 0.84, 독립 근거 3건은 합성 개발의 초기값이다. 할당 점수는 두 코사인 중 낮은 값이며, 동률은 centroid 점수와 Topic ID로 해소한다. 두 기준을 통과한 후보 중 설정한 수까지 다중 소속을 기록한다. 배치는 현재 입력의 문서·리비전, 고정 카탈로그와 정책이 일치하는 Streaming 증거를 다시 계산해 대조하고, 그 외에는 현재의 유효한 Anchor·Centroid로 재검증한다.

## 근거와 정체성

- 최초 Anchor로 영구 ID를 생성하고 현재 Anchor와 분리한다. 현재 Anchor가 제거되면 남아 있는 적격 문서에서 대표 방향에 가장 가까운 문서를 선택한다. 적격 문서가 없거나 합 벡터 방향을 정의할 수 없는 Topic은 비활성화한다.
- 벡터 합 `S`와 적격 수 `n`을 별도로 보존한다. 권리가 확인된 과거 기여에 한해 `S - x_old + x_new`를 계산한다. 과거 벡터의 권리를 증명할 수 없으면 남은 적격 문서만 재합산한다. 새 Centroid는 `normalize(S)`다. 합성 리비전 교체에서 증분 합을 전체 `math.fsum`과 절대 오차 `1e-12`로 비교했다.
- 합성 보강 근거는 문서·리비전별 `origin_ref`, 선택적 canonical URL·제목이다. 해당 필드의 분석 또는 표시 권리를 확인한다. 원천 ID는 한 출처 내 재수집을 식별하고, URL·동일 벡터·Bronze 해시와 겹치는 기원 참조는 복제 가능성을 보수적으로 합친다. 근거가 없는 연결은 독립 증거를 추가하지 않는다. 알려진 기원이 들어 있는 연결 집합만 독립 건수로 센다. URL이나 벡터 자체로 실제 언론사의 독립 취재를 증명할 수 없다.
- 처리일과 후보 수, pair 비교 한도, 다중 소속, 중복 유사도는 정책 파일로 설정한다. 후보 슬라이스와 계속 위치를 보존하며 제외 문서는 Pending 사유를 유지한다. 각 슬라이스의 순서는 결정적이지만, 다른 슬라이스에 나뉜 문서는 그 실행에서 서로 비교되지 않는다. 합성 카탈로그의 Batch 실행은 자체 단위 키로 식별한다. 자동 병합·분할은 수행 범위 밖이다.

## 로컬 실행과 장애 복구

기존 Spark를 설정한 로컬 저장소 또는 기존 Standalone Driver에서 아래 명령을 실행한다. 각 변수는 서로 겹치지 않는 합성 입력과 별도 출력 경로를 가리킨다. `nabi_input`은 [Topic Input v1](../contracts/input/topic_input_v1.md)의 출력 루트다. `nabi_space`는 그 입력의 임베딩 공간 JSON, `nabi_rights`는 권리 정책 JSON이다. `nabi_proof`는 별도 v1 합성 근거 파일이며 봉투에 `schema_version: 1`, `dataset: "mock"`, `documents` 배열을 담는다.

```bash
nabi_python="$PWD/.data/spark-dev/.venv/bin/python"
nabi_topic=(--input-root "$nabi_input" --rights "$nabi_rights" --space "$nabi_space"
  --policy analysis/topic_policy.synthetic.json --catalog "$nabi_catalog")
"$nabi_python" -B -m jobs.streaming.topic_assignment enqueue "${nabi_topic[@]}" --queue "$nabi_queue"
"$nabi_python" -B -m jobs.streaming.topic_assignment stream "${nabi_topic[@]}" --queue "$nabi_queue" \
  --evidence "$nabi_assignment" --checkpoint "$nabi_checkpoint" --available-now
"$nabi_python" -B -m jobs.batch.topic_catalog "${nabi_topic[@]}" --unit fixture-001 \
  --evidence "$nabi_assignment" --corroboration "$nabi_proof"
```

같은 `--unit`·입력·정책·근거를 재실행하면 게시 세대를 재사용한다. 후보 상한으로 다음 슬라이스를 처리하려면 별도의 단위 키를 사용한다. 할당 증거 게시 직후 장애는 같은 Spark 체크포인트에서 기존 증거를 그대로 사용한다. Batch 포인터 교체 전 장애는 이전 세대를 남기고 재실행에서 완성된 동일 세대 파일을 재사용한다. 읽기 복구에서는 현재 적격 리비전과 권리를 확인하며, 제거된 이전 소속은 복구하지 않는다. Topic 잡을 중지해도 기존 Event·Silver와 별도의 경로여서 기존 실행을 계속할 수 있다. [할당·체크포인트 검증](../tests/test_topic_assignment.py) · [Batch·권리 복구 검증](../tests/test_topic_batch.py)

기존 Docker Compose의 Linux ARM64 Standalone에서 확인한 합성 사례의 Micro-batch ID는 0과 1이다. 첫 Batch는 세 문서의 비교 3회로 Topic 하나를 게시했고, 둘째 Batch는 동일 ID의 문서 수를 3에서 4로 갱신했다. 기록된 실행부 시간은 각각 1.315초와 1.279초다. Checkpoint 두 커밋 및 두 번째 할당 증거의 반영을 확인했다. 운영 서버 처리량과 품질은 별도 검증한다.

## 합성 성능

Mac ARM64의 기존 Python 3.12.16 환경, 1,024차원, 거의 같은 방향의 단위 벡터를 하나의 그룹으로 모으는 실험이다. 아래는 **Python 계산만** 잰 1회 결과이며 초기 Import, 입력 생성, Spark, 디스크 게시, GPU는 측정 밖이다. RSS는 Python 프로세스 전체의 누적 최대치이고 JSON 크기는 카탈로그 본문 직렬화 크기다.

| 후보 | 실제 pair 비교 | Python 경과 시간 | 문서/초 | 최대 RSS | JSON 본문 |
|---:|---:|---:|---:|---:|---:|
| 30 | 435 | 0.0174초 | 1,721 | 21.9 MiB | 36,115 B |
| 120 | 7,140 | 0.2203초 | 545 | 22.8 MiB | 102,057 B |
| 240 | 28,680 | 0.8020초 | 299 | 25.3 MiB | 189,995 B |

한 슬라이스의 최대 비교는 `n(n−1)/2`이고 내적마다 1,024차원을 읽는다. Python에서 전체 쌍의 행렬을 보존하지 않는다. 카탈로그의 Anchor·합·Centroid와 소속, 현재 입력 벡터를 Driver에 유지하므로 후보뿐 아니라 활성 Topic 수와 다중 소속도 메모리에 영향을 준다.

```bash
PYTHONPATH="$PWD" .data/spark-dev/.venv/bin/python -B benchmarks/topic_detection.py 30 120 240
```
