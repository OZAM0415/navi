# A01 Topic HTTP 재현과 A02 전달

## 합성 루프백 재현

A01은 [ADR 0010](adr/0010-topic-http-api.md) 및 [HTTP 계약](../contracts/api/topic_v1.md)에 따라 활성 mock 프로필 한 개를 읽는다. Backend는 S01·G01·Silver와 선택한 I01·F01 경로를 기존 권한으로 읽는다. Spark 작업은 게시 단계에서 실행한다. A01 검증에는 이전 S01에서 게시한 합성 결과와 로컬 Mock AI를 사용했다.

아래 명령은 A01 worktree 루트에서 실행한다. `nabi_runtime`은 기존 런타임이 있는 .data의 절대 경로다. 첫 명령은 Mac의 기존 합성 S01 및 Event 결과를 사용한다. 공개 예제와 스키마를 다시 캡처할 때는 별도의 임시 출력 경로를 사용한다.

```bash
: "${nabi_runtime:?기존 런타임의 .data 절대 경로를 지정하세요}"
nabi_capture="$(mktemp -d /tmp/nabi-topic-http.XXXXXX)"
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
  "$nabi_runtime/backend-dev/.venv/bin/python" -B -m api.tests.verify_topic_fixture_http \
  --fixture "$nabi_runtime/topic-serving-mac.dqPBux/run" \
  --event-fixture "$nabi_runtime/backend-e2e.JExGeB" \
  --output "$nabi_capture" --repetitions 40
```

루프백 검증기는 S01 Fixture의 메타데이터에서 활성 G01과 I01·F01의 정확한 경로를 읽어 임시 `NABI_API_TOPIC_PROFILE` 설정과 공간 JSON을 만든다. 실제 Backend 설정 로더로 앱을 시작한다. Uvicorn 두 개가 임의의 루프백 포트에서 Backend와 Mock AI를 제공한다. 목록, 상세, 시계열의 null, 문서의 정확한 리비전, 연결 없는 Event, 산업 그래프와 검색 결과를 요청한다. F01 결과를 같은 질의 벡터로 직접 읽어 점수와 순위를 대조한다. Event의 모든 기존 OpenAPI 경로와 스키마 투영을 저장 스냅샷과 비교한다. 같은 프로세스의 Event 목록·검색도 호출한다.

Linux 검증에는 기존 `nabi-backend:0.1.0` 이미지의 패키지와 현재 worktree 소스를 사용한다. 컨테이너 내부 루프백만 열고, 기존 Silver 절대 경로가 유지되도록 합성 결과를 `/nabi/data`에 마운트한다. 컨테이너와 입력의 읽기 전용 여부, UID/GID, PySpark 미탑재를 스크립트가 먼저 확인한다. 임시 설정은 /tmp에 둔다. 별도 프로필로 실행할 때는 `space`와 `policy`도 설정에 지정한 경로에서 읽기 전용으로 제공한다.

```bash
docker run --rm --platform linux/arm64 --pull=never --network none \
  --read-only --user 10001:10001 --cap-drop ALL \
  --security-opt no-new-privileges --tmpfs /tmp \
  --mount "type=bind,source=$PWD,target=/workspace,readonly" \
  --mount "type=bind,source=$nabi_runtime/topic-serving-linux.fcYblA/data,target=/nabi/data,readonly" \
  --mount "type=bind,source=$nabi_runtime/backend-e2e.JExGeB,target=/nabi/event,readonly" \
  nabi-backend:0.1.0 python -B -m api.tests.verify_topic_fixture_http \
  --fixture /nabi/data/run --event-fixture /nabi/event --linux-read-only --repetitions 40
```

두 환경에서 7개 Topic 경로, 정합한 상위 ID, 권한으로 제한한 DTO, 빈 검색, 404·409·413·422와 Event 스키마 동등성을 검증했다. Linux에서도 Event 스냅샷을 별도의 읽기 전용 경로에 마운트해 같은 프로세스의 기존 Event 목록·검색을 확인했다. 양쪽의 실제 S01 합성 게시물은 활성 v1을 사용하며, S01 v2 복구와 정확한 참조, 비어 있지 않은 Event 연결, 현재 표시·검색 권리 변경, 공통 실패와 선택 실패, 4개 슬롯 포화·복구는 별도의 합성 HTTP 회귀에서 검증한다. [HTTP 회귀](../api/tests/test_topic_http.py) · [검색 회귀](../api/tests/test_topic_search_http.py)

## 성능

Python 3.12.16의 소형 합성 결과로, Topic 1개·검색 문서 5개·소속 3개이며 Serving 18개 파일이 2,459,769 B다. 그래프에는 제한 전 2홉 간선 1,024개·경로 3,932개가 있다. HTTP 표는 목록 1건, 그래프 1홉과 노드/간선/경로 2/5/3 제한, 검색 문서 2건을 요청했다. 각 첫 요청을 한 번 기록하고 이후 40회 순차 요청의 p50/p95를 구했다. 콜드는 프로세스 내 대상 캐시의 첫 사용이며 OS 파일 캐시는 초기화하지 않았다. 그래프 측정 전에 산업 상태를 읽었고, 검색의 F01 캐시는 첫 문서 검색에서 열렸다. 두 실행은 준비된 Event 저장소를 함께 사용했다. Mac 호스트와 그 위의 네트워크 격리 Linux 컨테이너에서 측정 실행 시간이 일부 겹쳤다.

| 구간 (ms) | Mac ARM64 첫 / 웜 p50 / p95 | Linux ARM64 첫 / 웜 p50 / p95 |
| --- | --- | --- |
| HTTP 목록 | 73.318 / 33.791 / 39.581 | 124.793 / 88.723 / 121.918 |
| HTTP 산업 그래프 | 213.401 / 192.695 / 225.460 | 486.180 / 441.630 / 478.996 |
| HTTP 문서 검색 | 98.512 / 82.639 / 84.151 | 239.016 / 181.895 / 199.391 |

| 분리한 검증·계산 구간 (ms) | Mac p50 / p95 | Linux p50 / p95 |
| --- | --- | --- |
| S01 현재 권리·고정 입력 가드 | 2.555 / 2.734 | 4.768 / 4.944 |
| S01 정확한 고정 입력 읽기 | 1.907 / 2.067 | 3.582 / 3.818 |
| Serving 코어 파일 체크섬 | 0.251 / 0.642 | 1.714 / 3.672 |
| Serving 산업 파일 체크섬 | 1.131 / 1.190 | 1.792 / 2.530 |
| Mock 임베딩 HTTP | 1.159 / 1.263 | 0.941 / 1.024 |
| FAISS 단독 | 0.033 / 0.038 | 0.035 / 0.047 |
| 목록 JSON 인코딩 | 0.004 / 0.005 | 0.003 / 0.003 |
| 검색 JSON 인코딩 | 0.003 / 0.004 | 0.003 / 0.004 |
| S01 내부 웜 검색 | 20.195 / 20.666 | 45.756 / 48.432 |

FAISS 적재·증거의 첫 검증은 별도의 S01 뷰에서 Mac 4.259 ms, Linux 9.978 ms였다. JSON 인코딩은 이미 검증한 DTO 값을 별도로 인코딩한 시간이다. 같은 HTTP 경과 안에서 검증·정렬·직렬화가 실행되며, 표의 분리 구간은 서로 겹칠 수 있다. 그래프의 한도는 전송량을 낮춘다. 현재 조회는 캡처할 테이블과 권리 파일을 여전히 확인하므로 이 수치는 전체 자료 규모나 운영 지연의 예측에 사용하기 어렵다. [S01 내부 측정 기록](TOPIC_SERVING.md#실측)

## A02 전달

A01 검증은 직접 FastAPI의 `/api/v1/topics`를 사용한다. 기존 Vue 동일 출처 프록시의 허용 목록은 Event용이다. A02의 같은 출처 연동은 Topic 경로와 검색 POST 전달을 함께 검증해야 한다. [기존 프록시](../web/serve.mjs)

- 화면은 첫 응답의 `serving_generation`과 `serving_publication`을 데이터 묶음 전체에 유지한다. v1의 물리 ID는 null이며 쿼리에서는 생략한다. 같은 논리 ID라도 물리 사본이 바뀌면 409가 발생한다. 오래된 묶음을 폐기하고 첫 페이지부터 다시 요청한다.
- 빈 목록·관측 0·미확인 null·503·`stale`을 각각 표시한다. `features` 안에 키가 없는 기능은 그 요청에서 평가하지 않았다. 상세의 `industry: null`은 같은 응답의 산업 상태를 함께 확인한다.
- Event 연결에는 정확한 `event_generation`과 `event_id`가 있다. Event 상세의 `catalog_generation`이 달라지면 현재 Event 화면을 그 연결의 정확한 상세로 표시할 수 없다. 표시 가능한 근거가 없어도 연결은 보존된다.
- 문서 표시 필드는 null일 수 있다. Topic 대표 제목과 문서별 날짜는 제공 계약에 없다. 그래프의 노드·간선·경로와 `truncated`를 사용하며 거래액은 부호 있는 백만원으로 표시한다. 검색은 반환된 순위·점수를 그대로 사용한다.
- [합본 OpenAPI](../contracts/api/openapi.topic.v1.json)와 [루프백 HTTP 예제](../contracts/api/topic_examples/http.json)를 소비 계약으로 사용한다. 기존 Vue의 Event 스냅샷은 별도로 유지한다.

기존 P0 판정을 유지한다. 승인된 실제 데이터와 실제 AI, 운영 AMD64, 대규모 보관과 장시간 동시 부하, 완전 무캐시 이미지 재빌드는 A01 합성 실행의 검증 범위 밖이다.

## 임베딩 float32 경계 검증

기존 합성 `peer()`의 임베딩 응답 벡터만 대체하고 실제 클라이언트 검증·S01·HTTP 경로를 실행한다. 첫 성분이 `1.00000996`인 벡터의 float32 norm은 `1.0000100135803223`이다. 첫 성분이 `0.99999001`인 벡터의 float32 norm은 `0.9999899864196777`이다. 나머지 성분은 0이다. 두 값은 AI 응답 검사에서 허용되지만 F01 float32의 절대 오차 `1e-5`를 넘는다. 기준 `29038c4`의 500은 수정판에서 `503 embedding_unavailable`로 바뀐다. 경계 안의 정상 벡터는 기존 F01 순위·점수를 유지한다.

```bash
: "${nabi_runtime:?기존 런타임의 .data 절대 경로를 지정하세요}"
PYTHONPATH="$PWD:$nabi_runtime/spark-dev/.venv/lib/python3.12/site-packages"   "$nabi_runtime/backend-dev/.venv/bin/python" -B -m pytest -q -p no:cacheprovider   api/tests/test_topic_search_http.py   -k 'float32_conversion or unexpected_error_after_valid_embedding'
```

네 번의 연속 검증 실패 뒤에도 일반 조회와 다음 정상 검색이 성공한다. 정상 임베딩 이후 인위적으로 발생시킨 내부 예외는 `500 internal_error`다. 정상 응답 루프백과 경계 검증을 Mac·Linux ARM64에서 실행했다. [검색 구현](../api/topic_search_service.py) · [HTTP 회귀](../api/tests/test_topic_search_http.py)

갱신 후보 `4cbb2c7`의 최종 수용 검증에서 두 ARM64 환경의 정상 루프백과 임베딩 응답 7개를 다시 확인했다. Mac에서 다시 캡처한 HTTP 예제 14개와 합본 OpenAPI는 저장 파일과 바이트 단위로 일치했다. [최종 판정](DEVELOPMENT_STATUS.md#a01-최종-수용-판정)
