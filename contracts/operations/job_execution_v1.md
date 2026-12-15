# NABI 독립 Job 실행 v1

Cron, 수동 실행, 향후 실행 관리 도구는 같은 Job CLI를 사용한다. Spark·FAISS·Collector의 분석과 게시 규칙은 각 런타임의 기존 CLI가 적용한다. [실행기](../../jobs/operations_runner.py) · [소스 범위](../../docs/adr/0016-source-scoped-private-analysis.md) · [Serving 계약](../serving/topic_v1.md)

## 실행 경계

```bash
python -B -m jobs.operations_runner --config "$NABI_OPERATIONS_CONFIG" collect
python -B -m jobs.operations_runner --config "$NABI_OPERATIONS_CONFIG" process
python -B -m jobs.operations_runner --config "$NABI_OPERATIONS_CONFIG" index
python -B -m jobs.operations_runner --config "$NABI_OPERATIONS_CONFIG" status
```

수집과 분석은 독립적이다. `process`는 Spark Client의 전경 실행을 순차적으로 관리하고, `index`는 고정 Parquet 증거와 교환 포맷을 같은 세대의 FAISS로 게시한다. 선택 기능의 정확 참조가 아직 없을 때 S01은 기존 부분 제공 정책을 적용한다. 각 실행 경로의 `--job`으로 단일 Job을 선택할 수 있다. 기존 CLI를 직접 실행하는 경우에도 동일한 활성 경로를 사용하는 자동 작업의 중복을 피하고 기존 작성자 잠금과 세대 검사를 준수한다.

Cron은 호스트 시계가 아니라 컨테이너의 UTC로 고정된 실행 간격을 사용한다. 수집이 중단된 시간의 과거 외부 API 구간을 자동으로 보충하지 않는다. 다음 실행에 이미 존재하는 Bronze와 체크포인트, Pending 및 분석 입력을 다시 대조한다.

## 논리 실행과 시도

| 필드 | 의미 |
| --- | --- |
| `dataset`, `lane`, `job` | 실제·합성 데이터 분리와 기존 런타임 경계 |
| `input_ref` | 작업이 선택한 불변 입력 참조 또는 세대·소스 범위·논리 구간을 조합한 지문 |
| `run_id` | 데이터셋, 실행 경로, Job, 입력 참조의 안정적인 SHA-256 |
| `attempt_id`, `attempt` | 실행을 실제 시작한 고유 시도와 횟수. 손상된 기존 산출물을 복구할 때 새 시도를 기록한다. |
| `started_at`, `finished_at`, `elapsed_seconds` | UTC 실행 시각과 경과 시간 |
| `status`, `reason`, `exit_code` | 실행 상태와 진단용 이유 코드, Job 종료 코드 |
| `retryable`, `next_attempt_at` | 재시도 허용 여부와 UTC의 이른 실행 가능 시각 |
| `receipt` | 검증된 산출물 참조 또는 집계. 승격된 물리·논리 세대 검증에 사용하며 영속 파일에만 기록한다. |

실행 경로는 `<state_root>/v1/<dataset>/<lane>`에 잠금을 생성한다. 자동과 수동 CLI가 같은 파일 잠금을 사용한다. 비정상 종료로 실행기가 먼저 사라져도 전경 자식 프로세스에 전달된 파일 디스크립터가 잠금을 유지한다. Spark의 등록된 앱은 Driver의 별도 준비 검사에서 대조한다. 다른 배포 프로젝트에서 같은 데이터 디렉터리에 동시에 Writer를 두지 않는다.

Job별 `latest.json`, `last-success.json`, 논리 입력별 `inputs/*.json`, 시도별 `attempts/*.json`을 남긴다. `running` 기록을 동기화한 뒤 전경 프로세스를 시작한다. 최종 상태는 동기화한 JSON을 원자적으로 교체한다. 기존 상태가 성공이어도 동일 입력의 산출물을 검증할 수 있어야 재사용한다. 시도 도중 중단됐거나 게시 뒤 종료 코드 기록에 실패했으면 산출물을 먼저 확인한다. 기존 결과를 검증한 경우 새 실행 없이 완료를 복원한다. 외부 수집 시도의 결과가 모호하면 자동으로 같은 외부 요청을 재발행하지 않는다.

Silver는 기존 Writer의 공유 잠금 아래 Spark 커밋·오프셋, 파일 소스 로그, 쿼리 ID와 Bronze·Silver 경로 연결을 확인한다. 커밋이 끝난 Silver 배치와 적격 Bronze 파일의 참조가 일치하면 첫 기동에서도 Spark를 제출하지 않고 완료를 등록한다. 배치가 만들어진 뒤 체크포인트 커밋이 남아 있으면 새 분석을 기다리며 Backend의 유효한 이전 게시물 조회는 계속된다.

Embedding 실행 참조는 실행 버전, 검증된 Silver, 설정된 분석 소스 범위, 모델과 도래한 재시도를 포함한다. 완료 증표는 후보별 처리 결과가 집계와 일치하고 잠금 안에서 기록한 상태 파일 지문이 현재 파일과 일치할 때 재사용한다. 이전 증표나 유실된 파일을 발견하면 같은 대기열을 대조하며 정확한 리비전·모델의 기존 완료 벡터는 재사용한다. Topic Input 이후 새 파생물의 경로는 `workspace/source-scope-v1`이다. [대기열 재평가와 검증](../../docs/REAL_PIPELINE_OPERATIONS.md#실제-문서-대기열과-완료-증표)

## 결과와 중단

| 코드 | 의미 |
| --- | --- |
| `0` | 완료 또는 검증된 결과의 건너뜀. 동일 실행 경로가 잠겨 있을 때도 새 Job 실행을 생략한다. |
| `75` | 일시적 실패 또는 대기 가능한 차단. 설정된 재시도 한도와 지수형 대기를 적용한다. |
| `78` | 승인·설정·입력 등 선행 조건 차단. 해당 조건이 충족되어야 다시 실행할 수 있다. 처리 데이터는 보존한다. |
| `124` | 실행 제한 시간 초과. 자식 프로세스 그룹에 종료 신호를 보낸다. |
| `143` | 종료 신호 처리 중 Job 중단. 실행 기록과 기존 산출물을 다음 실행에서 대조한다. |

기존 CLI에서 나온 다른 실패 코드는 `exit_code`에 남긴다. Job별로 일시적 실패로 선언한 코드만 재시도한다. 프로세스가 실패했어도 체크포인트와 정상 게시물은 기존 단계에서 판정한다. 실행기는 같은 PID 파일을 근거로 작업을 건너뛰거나 복구를 영구 차단하지 않는다. 프로세스 그룹에는 우선 SIGTERM을 전달하고 종료 유예 뒤 남은 자식에 SIGKILL을 보낸다.

Cron 종료는 설정 검사와 기동·정기 Job을 같은 단조 시계 기준에서 관리한다. 각 계층은 공통 마감의 잔여 시간으로 신호 전달, 자식 정리, 회수, 원장 작성을 수행한다. 이미 시작한 Job이 정상적으로 중단되면 원장에는 `interrupted / 143`이 남고, 확인된 그룹 종료만 Cron의 정상 종료로 이어진다. 제한 초과와 강제 종료는 `124`로 전달한다. 실행기가 응답하지 않으면 상위 Job 래퍼가 자신이 시작한 세션에서 살아 있는 그룹을 찾아 정리한다. Linux에서 신호를 보낼 때는 pidfd를 연 뒤 프로세스의 소속을 다시 확인한다. Job은 리더의 종료에 더해 관리하는 그룹의 종료까지 확인한다. 자식의 비정상 종료는 오류로 전달한다. 준비 검사 또는 실행 확정 전에 종료가 시작되면 해당 Job을 시작하거나 시도 예산을 사용하지 않는다. [Compose 시간 계약](../../infra/ops/README.md#기동과-복구)

구조화 로그와 `status` 명령은 상태 코드, 실행 ID, 시도 및 시각을 반환한다. 허용한 수치 지표와 형식을 검증한 세대·게시물 ID를 함께 표시한다. 파이프라인 실행기는 하위 프로세스의 원문과 환경을 로그에 전달하지 않는다. Job이 기재한 내부 산출물 참조는 실행 디렉터리의 제한된 파일에 보관한다. [실패·잠금 합성 검증](../../tests/test_operations_runner.py)
