# 수집 실행·Coverage v1

기존 Bronze v1과 완료 JSON과 별개로 `collection-runs/v1/<dataset>/<source>/<collection_id>/<attempt_id>/`에 시작, 응답, 종료 마커를 기록한다. 시도 ID는 고유하며 같은 논리 수집을 재시도할 때 `collection_id`를 유지한다.

- 계획에는 데이터셋, 출처, 수집 범위, 시간 기준, `[window_start,window_end)`, 순방향/과거 조회를 기록한다. 1단계는 정확히 일치하는 하나의 합성 계획 구간을 검증한다.
- 응답 근거는 선언·반환·적격·고유 건수, 원천 완전성 근거, 응답 해시와 HTTP 상태(있는 경우), 예상 Bronze 해시와 파티션을 포함한다. 종료에는 신규 게시 건수를 남긴다. 확인되지 않은 수치는 `null`을 유지한다.
- 응답 근거를 먼저 확정한다. Bronze 게시 뒤 중단되면 기존 파일 및 완료 기록을 같은 시도와 대조해 복구한다. 완전한 빈 응답은 마커로 기록하며 빈 Bronze를 쓰지 않는다.
- Coverage는 선언·반환 불일치와 시간 범위 밖의 응답 등을 `partial`, 요청 실패를 `failed`, 예정 구간의 미실행을 `not_collected`, 근거 부족·충돌을 `unknown`으로 구분한다. 닫힌 구간의 검증된 원천 0·적격 0·정상 게시는 각각 `source_empty`, `filtered_empty`, `complete`다. 시간 축의 값이 필요한 행이 결측이거나 구간이 아직 열려 있으면 완료 판정을 보류한다. 같은 구간의 시도를 합산하지 않는다.
- 결과는 내용 해시 경로에 원자적으로 게시한다. 합성 검증 경로이며 기존 Gold의 `synthetic_complete`, 실제 기준선과 권리 상태를 유지한다.
