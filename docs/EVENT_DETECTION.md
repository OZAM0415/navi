# 사건 탐지 재현과 학습

## Event MVP 데이터 흐름

```mermaid
flowchart TD
    D["합성 관측 · 문서와 벡터"] --> E["Event 증분 관측"]
    E --> C[("Batch · 사건 카탈로그")]
    C --> G[("Event 트렌드 Gold")]
    G --> I["사건별 산업 Gold"]
    G --> F["사건·문서 교환본과 FAISS"]
    G --> S[("Event Serving")]
    I --> S
    F --> S
    S --> Web["Event API와 Vue"]
```

[탐지 CLI](../jobs/event_detection.py)는 Fixture 또는 Mock Silver와 같은 공간의 완료 벡터를 읽는다. `stream`은 관측을 모으는 증분 실행이며 반복 시 polling을 사용한다. `batch`가 소속·신규 사건·중심 벡터와 상태를 갱신한다. [사건 판정](../analysis/events.py#L166-L188)은 장소·주체 일치, 시간 범위, 벡터 유사도를 확인한다. 문맥이 부족하면 미분류로 남는다.

[기존 통합 시나리오](../infra/spark/verify_mvp.sh)는 합성 근거와 [트렌드](../jobs/batch/trends.py)·[산업](../jobs/batch/industry_mapping.py)·[검색](../jobs/batch/search_snapshot.py)을 연결한다. 트렌드에는 Silver와 관측 범위도 필요하며 검색에는 해당 리비전과 벡터가 필요하다. [게시기](../jobs/batch/publish_serving.py)가 자료와 조회 참조를 묶는다. [사건 계약](../contracts/events/catalog_v1.md) · [Event 검색 계약](../contracts/search/faiss_v1.md)

실제 정책뉴스에서 장소·주체 ID를 임의로 만들지 않는다. Event 탐지·트렌드 CLI는 `mock`으로 제한되어 있고 v0.0.3 자동 Job에는 포함되지 않는다. [Topic과의 연결](02_ARCHITECTURE.md#topic과-event)은 양쪽에서 동일한 문서 리비전을 근거로 삼은 경우에만 가능하다.

## 합성 재현

[사건 카탈로그 v1 계약](../contracts/events/catalog_v1.md)과 [분석 로드맵](04_ANALYSIS.md)을 기준으로, 합성 Fixture의 Streaming·Batch 흐름을 다음처럼 재현한다. 저장소 루트에서 실행한다.

```bash
nabi_catalog="$(mktemp -d .data/event-fixture.XXXXXX)"
nabi_event_args=(--catalog-root "$nabi_catalog" --space tests/fixtures/events/space.json \
  --assignment-min 0.8 --discovery-min 0.85 --context-hours 24)
for nabi_fixture in initial increment increment; do
  python3 -B -m jobs.event_detection stream "${nabi_event_args[@]}" \
    --fixture "tests/fixtures/events/$nabi_fixture.json"
  python3 -B -m jobs.event_detection batch "${nabi_event_args[@]}"
done
```

첫 실행은 사건 1개·할당 문서 2개·미분류 1개, 다음 실행은 사건 2개·할당 문서 4개다. 두 번째 입수분에는 기존 문서의 새 리비전과 두 번째 사건의 완성에 필요한 문서가 들어 있다. 같은 입수분을 재실행하면 새 inbox 파일이나 카탈로그 세대가 생기지 않는다.

실제 합성 Mock 결과를 검증하려면 `stream`에 `--fixture` 대신 `--silver-root`와 `--embedding-state`를 지정한다. `--space`는 해당 Mock 상태 레코드와 모델 ID·revision·전처리·모드·차원을 일치시킨다. Spark가 Silver의 정확한 리비전과 완료 임베딩을 연결하고 Driver가 확정 inbox에 게시한다. 주기 운전은 `stream --poll-seconds 60`을 별도 프로세스로 실행하고 Batch는 다른 잡에서 실행한다. 임베딩 상태 파일은 재시도 중 같은 경로가 갱신되므로 이 작업은 완료 상태를 다시 확인하고 inbox의 불변 키로 재처리한다. 장소·주체가 없는 합성 Silver는 미분류를 확인하는 통합 검증에 쓴다.

```sh
.data/spark-dev/.venv/bin/python -B -m pytest -q tests/test_events.py
```

| 개념 | 코드에서 관찰하는 지점 |
|---|---|
| Dense Embedding·벡터 공간 | 문서의 연속 실수 좌표는 같은 모델·revision·전처리 및 실행 모드 안에서 비교한다. 합성 Fixture는 별도 모델과 차원으로 표시한다. |
| L2 Norm·내적·Cosine Similarity | `Document`가 `sqrt(sum(x_i²))` 길이를 검사한다. 단위로 맞춘 두 벡터의 내적은 코사인이 된다. `cosine`은 설치된 NumPy의 `dot`을 쓸 수 있고 표준 라이브러리 경로도 제공한다. 같은 Fixture에서 두 경로의 게시 해시를 대조한다. |
| Centroid·증분 군집화 | `rebuild`가 최신 리비전만 남겨 평균 벡터를 다시 단위 정규화한다. 기존 카탈로그에 새 관측을 추가하면서 현재 중심과 원래 anchor 모두를 검사한다. 신설 후보에는 그룹의 모든 구성원과 짝으로 비교해 연결 고리만으로 군집이 확대되는 것을 줄인다. |
| 임계값·품질 | 임계값은 초기 Fixture의 경계값을 재현할 수 있게 명시한다. 검증된 장소·주체·시각 증거를 함께 확인하고, 실데이터에서 정밀도·재현율, 미분류율, 군집 분할 사례를 측정한 뒤 운영 값을 선택한다. 현재 완전 비교의 비용은 후보 수가 커질수록 증가한다. |
| 사건 ID·문서 ID | 사건은 고정 anchor로부터 발급되고, 여러 문서 리비전이 소속된다. 새 리비전이 들어오면 같은 문서의 기존 기여를 교체한다. 시계열·산업 연관은 후속 잡에서 사건 ID를 참조한다. |
| Streaming·Batch와 일관성 | `CatalogStore.ingest`는 한 세대를 읽고 관측을 게시한다. `publish`만 카탈로그 포인터를 갱신한다. 포인터 교체 직전의 주입 장애, 동시에 새 세대가 게시될 때의 스냅샷, 이전 정상 세대 복구를 테스트한다. |

이미 설치된 Mac ARM64의 NumPy 2.5.5에서도 코사인 및 카탈로그 테스트를 실행했다. 후보로 기록한 NumPy 2.5.2를 분석 환경에 새로 설치하는 작업은 별도 승인 범위다. 기존 Spark Python 3.12에서는 표준 라이브러리 경로로 실행한다.
