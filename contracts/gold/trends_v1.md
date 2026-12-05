# Gold 사건 시계열 v1

## 입력 스냅샷과 시간

Batch는 Silver v1의 확정 디렉터리 중 `metrics.json`의 처리 시각이 분석 기준 시각 이하인 목록을 고정한다. 계보에서 분석 기준 시각 이하의 최신 관측을 선택하고 문서 ID마다 한 리비전만 사용한다. 같은 문서가 내용 수정 뒤 이전 리비전으로 돌아오면 마지막 관측을 따른다. 사건 카탈로그는 실행 시점의 정상 세대 한 개를 고정하고, 그 세대의 `(doc_id, revision_id)`가 Silver의 최신 행과 일치할 때만 날짜별로 집계한다. 이전 날짜도 해당 카탈로그로 재구성되므로 실제 과거 시점 재현에는 그 시점의 카탈로그와 관측 스냅샷을 함께 보관해야 한다. [Silver v1](../silver/bronze_to_silver_v1.md) · [사건 카탈로그 v1](../events/catalog_v1.md)

- `event_time`은 출처가 보증한 사건 발생 시각, `published_at`은 확인된 게시 시각, `collected_at`은 수집 관측 시각, `processed_at`은 Silver 처리 시각이다. 시간축의 값이 비었으면 행을 다른 시각으로 대체하지 않는다. `ApproveDate`를 읽어 해석하는 변환은 없다.
- `time_basis`는 `event_time`, `published_at`, `collected_at` 중 하나다. 발생 시각은 `source_event_time` 근거만 사용한다. `collected_at`은 관측 계수와 시계열을 출력하고 과거 기준선은 `observation_only`로 표시한다.
- UTC epoch에서 창 크기의 정수 배수로 `[window_start, window_end)`를 정한다. `analysis_as_of - allowed_lateness_seconds`를 내림한 닫힌 경계 전까지만 게시한다. report·baseline·persistence 창 수와 지연·최소 표본은 설정이다.
- 원천 창의 완료 증거는 분석 입력과 별도로 전달한다. 실험용 NDJSON 행은 `source`, UTC offset을 포함한 정렬된 `window_start`, 동일한 `time_basis`, `coverage_kind: synthetic_complete`, `complete: true`와 비어 있지 않은 `evidence_ref`를 요구한다. 설정한 모든 출처가 관측됐을 때 창을 완료로 본다. 완료 증거가 충돌하면 미완료를 우선한다. 빈 파일 또는 누락 창은 관측 미확인 상태다. 현재 실행은 합성 `mock`에 한한다.

## 출력

| Parquet | 주요 필드 |
|---|---|
| `events` | `event_id`, 상태, 대표 문서·리비전, 최초·최종 관측, 카탈로그의 문서 수 |
| `event_windows` | `event_id`, `event_window_id`, 창 경계, 고유 문서·관측 출처·완료 출처 수, 마지막 언급, 기준선 평균·건수·유효 창 수 및 상태, 지속 관측 수, 점수 요소 5개, 종합 점수, 신뢰도, 분석 상태 |
| `event_window_sources` | 같은 창 ID와 `source`, 원천 완료 상태·참조, 원천별 관측 언급과 평가 가능한 집계, 해당 원천의 창 내 전체 문서 수와 보정 비율 |

모든 테이블은 `dataset`, `time_basis`, `analysis_as_of`, `catalog_generation`, `generation_id`, `algorithm_version`, `scoring_version`, `settings_id`를 기록한다. `event_window_id`는 사건 ID·시간축·UTC 시작 epoch·창 크기의 해시다. 가중치 변경은 다른 분석 설정과 Gold 네임스페이스를 사용한다. 한국은행 거래 관계와 의미 기반 산업 관련성은 이 점수의 입력으로 사용하지 않는다.

## `trend-v1` 계산

`n`은 해당 창의 고유 문서 수, `m`은 분석 창 앞의 적격 창 평균, `q`는 양의 성장 평활화 상수다. 창을 선택하는 데 필요한 최소 과거 창 수와 양의 기준선 최소 문서 수는 별도 설정이다. 사건의 첫 날짜 근거 이전이나 완료 증거가 없는 창은 기준선에서 제외한다. 완료 근거가 있는 창이 기준 개수를 충족하고 해당 사건 문서가 0건일 때 `observed_zero`를 부여한다. 값이 부족하면 `insufficient_baseline`으로 표시하며, 계산된 부분 평균은 근거 확인용으로 남긴다.

| 구성 | 기본 가중치 | 정규화 |
|---|---:|---|
| 절대 언급량 | 40% | `min(1, log1p(n) / log1p(volume_cap))` |
| 증가 추세 | 25% | `0.5 + 0.5 × clip((n-m)/(m+q), -1, 1)`. 양의 유효 기준선이면 원래 증가율도 보존한다. 확인된 0 기준선의 원래 증가율은 결측이며 평활 점수는 계산한다. |
| 출처 다양성 | 15% | 출처별 `그 사건 문서 / 그 출처의 전체 적격 문서`를 확률로 정규화한 뒤 Shannon 엔트로피를 `log(설정 출처 수)`로 나눈다. 복수 출처 범위 중 한 출처에서만 확인된 경우 0이다. 단일 출처 구성과 0언급에서는 다양성 점수가 결측이다. |
| 지속성 | 10% | 현재를 포함해 설정한 최근 창에서 언급이 있었던 창의 비율. 필요한 창을 모두 관측했을 때 계산한다. |
| 최신성 | 10% | `(마지막 언급 epoch − 창 시작 epoch) / 창 크기`. 언급이 있는 완료 창에서 계산한다. |

각 요소는 0~1이고 가중치 합은 1이다. 양의 가중치를 가진 요소 중 결측이 있으면 종합 점수는 `null`이다. 점수는 `100 × 가중합`으로 계산하고 신뢰도는 `현재 출처 완료 비율 × 기준선 창 충족 비율 × (관측·기준선 문서 수 / (관측·기준선 문서 수 + q))`로 별도 기록한다. 신뢰도는 점수에 곱하지 않는다. 같은 설정·시간축·출처 집합과 유사한 기준선 충족률에서 비교한다. 상태와 유효 창 수를 함께 표시한다. 현재 공식은 합성 실험 기준이다.

## 세대 게시

`<gold-root>/v1/<settings-id>/generations/<generation>/`에 세 Parquet와 `generation.json`을 게시한다. 분석 시각, 시간축 설정, 카탈로그 세대, Silver 스냅샷과 coverage 해시, 버전 조합이 동일하면 같은 세대 ID를 쓴다. Silver 입력은 불변 게시 규약을 전제로 하고 스냅샷 ID는 선택된 배치와 바인딩·지표에 근거한다. Spark가 읽는 원천 완료 근거는 `<gold-root>/.coverage/`에 내용 해시로 고정한다.

단일 Batch 작성자는 같은 파일시스템의 staging에 모두 쓰고 각각의 `_SUCCESS`를 확인해 디렉터리를 이름 변경한다. `current.json` 포인터를 교체한 세대만 최신으로 읽힌다. 이전 세대가 포인터에 남으므로 새 세대가 완전하지 않거나 포인터 게시 전에 실패하면 정상 세대를 읽는다. 늦게 재실행한 오래된 분석 시각으로 최신 포인터를 되돌리지 않는다. Gold에는 사건 중심 집계만 게시하며 기존 Silver와 AI Pending 포맷은 유지한다.
