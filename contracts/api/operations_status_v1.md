# 실제 운영 상태 HTTP v1

`GET /api/v1/operations/status`는 실제 Topic 프로필을 선택한 일반 Backend에서만 200을 반환한다. Mock 및 격리 미리보기는 기존 상태 경로를 사용한다. 응답은 `Cache-Control: no-store`를 사용한다. 부분 증거 누락은 해당 항목에 반영한다.

응답에는 `dataset=real`, 조회 시각 `checked_at`, 고정 목록 `components`, Job별 `jobs`가 들어 있다. 구성 요소는 `name`, `state`, `evidence`, `reason`, `observed_at`을 갖는다. 알려진 수치는 `counts`에 포함한다. 가능한 게시물에는 `generation`, `publication`, `analysis_as_of`, `published_at`을 제공한다. 설정에 근거가 있는 Collector의 주기는 `schedule`이다. Job에는 원장 결과 `result`, 해석된 `state`, `reason`, `started_at`, `finished_at`, `last_success_at`, `elapsed_seconds`가 있다. 시각은 UTC다.

- 상태 값은 `healthy`, `running`, `pending`, `disabled`, `blocked`, `failed`, `unknown`이다. 증거 값은 `response`, `configuration`, `ledger`, `publication`, `probe`, `none`이다. 원장의 마지막 성공과 실행 중 기록은 해당 Job의 관측이다. Backend 응답, 산출물 게시 상태, GPU의 마지막 준비 점검은 각각 독립적으로 표시한다.
- 수치 0은 증거가 확인한 결과다. 누락된 키·시각·참조는 미확인이다. Bronze는 마지막 검증 수집 슬롯과 Silver에서 처리한 입력을 구분한다. Silver 집계는 마지막 검증 완료의 입력·새 리비전·중복·격리다. Embedding의 `counts`는 마지막 대기열 조정 결과를 사용한다. `legacy_queue_count`는 이전 Silver 표식 수이며 `embedded`, `already_embedded`, `already_failed`는 처리 결과다. 이전 원장의 권리 집계는 내부 기록에 보존한다. 전체 재시도 대기 또는 실패는 구성 요소 상태에서 표현하고 Job의 실행 결과는 그대로 제공한다.
- 실제 Topic의 활성 지표는 현재 G01 포인터와 S01 게시 Manifest가 일치할 때 표시한다. 산업·FAISS는 활성 게시물이 기록한 선택 기능과 해당 설정을 사용한다. 상태 조회는 테이블·인덱스 본문을 다시 읽지 않는다. 실제 결과와 기사 근거는 기존의 검증된 Topic/Candidate API에서 읽는다.
- 상태 조회는 실제 원장의 고정 Job 이름에 대한 `latest.json`, `last-success.json`, 배치 준비 점검 결과 및 정해진 게시 메타데이터만 읽는다. 요청에 경로를 지정할 수 없다. 공개 이유는 허용 목록에서 선택하며 원장 원문·명령·경로·인증 정보 및 분석 문서는 반환하지 않는다.
