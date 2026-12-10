# A02 Topic 대시보드 실행과 검증

Mock의 기본 주소 `/`는 Event 대시보드다. 0.0.2 일반 실제 모드는 `/topics`로 이동하며 Event 대시보드는 `/event-dashboard`에 있다. Topic ID를 선택해 UTC 시계열과 정확한 문서 리비전, Event 연결 및 산업 관계를 살펴볼 수 있다. **Topic 의미 검색**은 문서와 Topic 대상을 제공한다. 실행 전용 DEMO 빌드와 기본 빌드의 합성 차단을 확인한다. [화면 계약](../contracts/ui/topic_dashboard_v1.md) · [ADR 0011](adr/0011-topic-dashboard.md)

## 합성 브라우저 재현

기존 의존성이 준비된 Node.js 22와 Backend Python을 사용한다. 프로젝트 루트에서 실행한다. 아래 런타임과 Fixture 변수는 이미 검증한 로컬 디렉터리를 가리킨다. 다른 위치에서 준비했다면 변수에 해당 경로를 지정한다. Chrome CDP는 로컬 전용 주소 `127.0.0.1:9225`에서 실행한다. [A01 합성 준비](TOPIC_API.md#합성-루프백-재현) · [기존 Chrome 검증](../web/README.md#docker-및-실제-브라우저)

```bash
export NABI_A02_RUNTIME="$PWD/.data"
export NABI_A02_TOPIC="$NABI_A02_RUNTIME/topic-serving-mac.dqPBux/run"
export NABI_A02_EVENT="$NABI_A02_RUNTIME/backend-e2e.JExGeB"
export NABI_A02_RESULTS="$(mktemp -d "$NABI_A02_RUNTIME/topic-dashboard.XXXXXX")"
export NABI_CHROME_DEBUG_URL=http://127.0.0.1:9225

npm --prefix web run contracts
npm --prefix web test
VITE_ALLOW_DEMO=true npm --prefix web run build

"$NABI_A02_RUNTIME/backend-dev/.venv/bin/python" -B -m api.tests.verify_topic_dashboard_http \
  --fixture "$NABI_A02_TOPIC" --event-fixture "$NABI_A02_EVENT" -- sh -eu -c '
    PORT=18735 node web/serve.mjs &
    frontend=$!
    trap "kill $frontend" EXIT
    for attempt in 1 2 3 4 5 6 7 8 9 10; do
      curl -fsS http://127.0.0.1:18735/healthz >/dev/null 2>&1 && break
      sleep 1
    done
    node web/scripts/topic-browser-smoke.mjs http://127.0.0.1:18735 "$NABI_A02_RESULTS/static" http
    node web/scripts/topic-browser-smoke.mjs http://127.0.0.1:18735 "$NABI_A02_RESULTS/controlled" controlled
  '
```

Vite 재현에서는 같은 서버 준비 명령의 자식 프로세스로 `npm --prefix web run dev -- --port 18735 --strictPort`를 실행하고 HTTP와 제어 브라우저 시나리오를 반복한다. 시작 확인은 `/topics`의 HTML GET으로 한다. 별도 출력 디렉터리에 `VITE_ALLOW_DEMO=false npm --prefix web run build -- --outDir "$NABI_A02_RESULTS/no-demo/dist"`를 실행하고 `web/serve.mjs`와 `web/api-proxy.mjs`를 그 상위에 복사하면 기존 빌드를 보존하면서 기본 차단을 확인할 수 있다. 차단 빌드에는 `no-demo` 모드를 사용한다.

Linux ARM64에서 확인한 조건은 기존 `nabi-backend:0.1.0` 패키지와 `nabi-web:0.1.0`의 Node.js 22.20.0을 재사용하는 것이다. 정적 파일은 위에서 빌드한 동일 브라우저 번들을 읽는다. 기존 저장물의 Silver 절대 경로를 유지하고 Backend와 프록시를 컨테이너 내부 루프백에 띄운다. 루트 파일시스템, 소스, 합성 입력은 읽기 전용이며 임시 설정과 보고서는 /tmp를 사용한다. [A01 Linux 프로필과 권한](TOPIC_API.md#합성-루프백-재현)

```bash
export NABI_A02_NODE="$NABI_A02_RESULTS/node-linux"
docker run --rm --pull=never --platform linux/arm64 --network none \
  --entrypoint /bin/cat nabi-web:0.1.0 /usr/local/bin/node > "$NABI_A02_NODE"
chmod 755 "$NABI_A02_NODE"

docker run --rm --platform linux/arm64 --pull=never --network none \
  --read-only --user 10001:10001 --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs /tmp:mode=1777 \
  --mount "type=bind,source=$PWD,target=/workspace,readonly" \
  --mount "type=bind,source=$NABI_A02_RUNTIME/topic-serving-linux.fcYblA/data,target=/nabi/data,readonly" \
  --mount "type=bind,source=$NABI_A02_EVENT,target=/nabi/event,readonly" \
  --mount "type=bind,source=$NABI_A02_NODE,target=/usr/local/bin/node,readonly" \
  nabi-backend:0.1.0 python -B -m api.tests.verify_topic_dashboard_http \
  --fixture /nabi/data/run --event-fixture /nabi/event -- sh -eu -c '
    PORT=18735 node web/serve.mjs &
    frontend=$!
    trap "kill $frontend" EXIT
    node --input-type=module -e "
      for (let i = 0; i < 30; i++) {
        try { if ((await fetch(\"http://127.0.0.1:18735/healthz\")).ok) process.exit(0) } catch {}
        await new Promise(resolve => setTimeout(resolve, 100))
      }
      process.exit(1)
    "
    node web/scripts/topic-browser-smoke.mjs http://127.0.0.1:18735 /tmp/topic-dashboard http-only
    cat /tmp/topic-dashboard/topic-http-only.json
  '
```

## 검증 결과

| 범위 | 실행 결과 |
| --- | --- |
| Python | 485개 통과. Collector·Spark·S01 305개, Backend·분석·AI 180개다. 별도 집중 회귀 108개에서 A01 77개, Event HTTP 18개, S01 복구 13개가 통과했다. 최종 회귀 실패와 skip은 0개다. PySpark UDF와 OpenTelemetry의 기존 경고를 확인했다. |
| Vue 계약·빌드 | 33개 통과. Event 생성 타입은 기준 커밋과 바이트 단위로 동일하다. Topic은 저장 HTTP 14개, 잘못된 DTO, oneOf, v1·v2 기대 참조를 확인했다. Vue 타입 검사와 DEMO 활성·기본 정적 빌드를 통과했다. |
| Mac ARM64 실제 합성 HTTP | Vite 및 빌드 정적 서버에서 루프백 FastAPI·Mock AI에 연결했다. Topic 7개, 검색 두 대상과 빈 결과, 409·404·413·422, 동일 출처 및 no-store, 기존 Event 조회·검색을 확인했다. Vite Chrome은 실제 응답 110개 검사와 제어 54개 검사를 통과했다. |
| Mac ARM64 Chrome 실제 합성 응답 | 정적 Chrome 159.0.8154.58의 110개 검사에서 목록·상세·문서·미연결 Event·산업 1/2홉·의미 검색·기존 Event 홈과 상세를 검증했다. 1440×1000, 768×900, 390×844에서 가로 넘침, 키보드 초점·Esc, 모바일 터치 링크와 접근성 이름을 확인했다. 기본 빌드의 Topic 3경로는 합성 HTTP 요청을 시작하지 않았다. 브라우저 예외와 콘솔 오류는 없었으며 Vite 개발 모드의 Vue Flow 옵션 API 사용 중단 예고를 확인했다. 기존 Event 브라우저 스크립트도 별도로 통과했다. |
| Mac ARM64 제어 브라우저 | 정적 Chrome 제어 검사 54개에서 v1 논리 참조, v2 동일 논리·다른 물리에서 409, 연속 충돌의 수동 복구, 목록에서 상세를 열기 직전 물리 게시물 교체, 검색 자동 재제출 방지, 늦은 필터 응답, 30초 콜백의 동일 게시물 권리 갱신, I01·임베딩 장애 격리, 정확한 Event Catalog의 성공·불일치를 검증했다. 이 경계 사례는 탭의 응답이나 타이머를 제어했다. |
| Linux ARM64 실제 합성 HTTP | 읽기 전용 UID/GID 10001과 PySpark 미설치를 검사했다. 기존 이미지의 Node와 실제 A01 Fixture를 사용해 동일 출처 정적 프록시의 Topic 7개와 기존 Event 조회·검색을 확인했다. |

실제 출처와 AI, 운영 AMD64, 전체 웹 이미지의 무캐시 빌드, Linux 브라우저, 장시간 동시 요청과 대규모 게시·보관은 이번 증거에 포함되지 않는다. 기존 P0 판정을 유지한다.

## 브라우저 성능

Mac ARM64 정적 빌드, 1440×1000, 로컬 Chrome 159, Topic 1개·소속 문서 3개·분석 창 1개의 기존 v1 합성 Fixture를 사용했다. 브라우저 목록 첫 실행 전에 캐시를 비웠다. 사전 HTTP 계약 확인으로 Backend는 이미 실행 중이고 일부 경로를 읽은 상태다. 웜의 5개 표본은 같은 탭과 프로세스를 재사용했다. HTTP 응답은 모두 no-store다. 아래 요청 수와 CDP 전송 바이트는 작업별 Topic API 응답 기준이다. 정적 JS/CSS와 Event 상태 요청은 제외한다.

| 작업 | 표본 | API 수·전송 바이트 | 전체 표시 p50 / p95 ms | API 왕복 p50 / p95 ms | 마지막 응답 후 표시 p50 / p95 ms |
| --- | ---: | ---: | ---: | --- | ---: |
| 브라우저 캐시 초기 목록 | 1 | 1 · 2,240 B | 109.35 / 109.35 | 33.1 / 33.1 | 18.6 / 18.6 |
| 웜 목록 | 5 | 1 · 2,240 B | 65.74 / 66.86 | 31.4 / 33.2 | 24.4 / 25.1 |
| 목록에서 상세 시계열까지 | 5 | 2 · 5,359 B | 146.31 / 188.76 | 개요 63.1 / 64.6, 시계열 63.0 / 63.1 | 8.6 / 45.4 |
| 첫 산업 1홉 | 1 | 1 · 65,207 B | 195.67 / 195.67 | 163.0 / 163.0 | 31.7 / 31.7 |
| 웜 산업 1홉 | 5 | 1 · 65,207 B | 189.59 / 197.67 | 170.3 / 184.5 | 17.8 / 24.6 |
| 첫 산업 2홉 | 1 | 1 · 301,093 B | 236.93 / 236.93 | 196.9 / 196.9 | 38.4 / 38.4 |
| 웜 산업 2홉 | 5 | 1 · 301,093 B | 201.95 / 236.08 | 178.6 / 199.0 | 22.5 / 43.1 |
| Topic 검색 제출 | 5 | 1 · 1,293 B | 97.12 / 99.09 | 73.5 / 74.7 | 21.3 / 22.3 |
| 문서 검색 제출 | 5 | 1 · 2,596 B | 97.73 / 98.14 | 72.9 / 73.7 | 21.5 / 22.5 |

API 왕복은 Resource Timing의 요청 시작부터 수신 완료까지다. 표시 비용은 마지막 Topic 응답 도착에서 검사 대상 DOM을 확인한 시점까지다. 이 값에는 최대 약 45ms의 CDP 확인 간격, 파싱과 스키마 검증, Vue 업데이트가 포함된다. 실제 픽셀 페인트와 별도의 라이브러리 CPU 프로파일은 측정하지 않았다. 검색은 기준 GET이 끝난 뒤 제출 시점부터 기록했다. 단일 표본의 p50과 p95는 같은 관측값이다. A01 내부·직접 HTTP 성능은 별도 측정이다. [A01 성능](TOPIC_API.md#성능)

## 화면 캡처

정적 Mac 빌드의 실제 합성 HTTP 응답을 캡처했다. 별도 검증에서 만든 v2 충돌 캡처는 제어 브라우저의 결과다.

- [Topic 목록 · 1440×1000](images/topic-list-desktop.png)
- [Topic 상세와 UTC 시계열 · 1440×1000](images/topic-detail-desktop.png)
- [무방향 매핑과 공식 거래 전체 화면 · 1440×1000](images/topic-industries-fullscreen.png)
- [산업 탐색 · 390×844](images/topic-industries-mobile.png)
- [문서 검색의 순위와 리비전 · 390×844](images/topic-search-mobile.png)

## A02 최종 독립 검토 재실행

후보 `8918b59`에서 기존 합성 게시물과 Mock AI를 사용했다. Mac ARM64의 정적 서버와 Vite에서 각각 실제 응답 110개 및 응답 제어 54개를 확인했다. 기본 빌드의 DEMO 차단 7개, 기존 Event 브라우저 54개, Linux ARM64의 읽기 전용 합성 HTTP 경로를 검증했다. 485개 Python, 108개 집중, 33개 Vue 회귀의 실패·skip은 0개다. 합본 OpenAPI와 기존 API·S01 계약의 변경은 없다. [결함별 판정](DEVELOPMENT_STATUS.md#a02-최종-독립-수용-검토)

### 추가 브라우저 재현

1. **검색 범위**. Topic 상세의 관련 문서에서 「이 Topic 내 문서 검색」을 연다. Mock 문서 검색의 실제 HTTP 응답을 탭에서 잠시 보류한다. 상단 「Topic 의미 검색」을 눌러 `?topic=` 쿼리를 제거한 뒤 대기 중이던 응답을 넘긴다. 일반 검색 URL에서 이전 Topic ID 입력과 검색 결과 3건이 남고 요청 신호는 취소되지 않는다. 이 재현은 실제 합성 POST 200의 브라우저 도착 시점만 제어했다.
2. **전체 화면의 2홉 전환**. 산업 탭에서 1홉을 열어 중심을 `A`에서 `C01`로 바꾼다. 전체 화면을 연 다음 그 안에서 2홉을 누른다. 실제 합성 GET이 완료되면 2홉 그래프의 중심이 `A`로 돌아가고 대화상자가 닫힌다. 초점은 `BODY`로 이동한다. 응답을 제어하지 않았다.

설계 보드와 1440px 전체 화면 및 390px 캡처를 대조했다. Dark Navy·Orange, 탐색 영역, 원형 산업 노드, 확대 제어와 근거 패널은 승인된 방향을 따른다. Topic 매핑과 공식 거래를 나눠 표현하며 데이터에 없는 대표 제목, 관계 및 기사 날짜는 생성하지 않는다. 전체 화면에 처음 진입할 때 거래 중심이 캔버스의 가로 중앙에서 약 97px 왼쪽에 놓이는 점을 합성 Chrome에서 확인했다. [전체 화면 캡처](images/topic-industries-fullscreen.png)

### 성능 재측정

기존 1440×1000, Chrome 159, v1 소형 Fixture와 같은 조건에서 Mac 정적 서버를 다시 측정했다. 브라우저 캐시를 비운 목록의 첫 표시 시간은 99.21ms였고 API 왕복은 32.8ms, 수신 후 DOM 확인은 19.0ms였다. 첫 산업 1·2홉의 전체 표시 시간은 각각 234.82ms와 205.24ms였다. 첫 실행은 각 한 표본이며 Backend는 사전 합성 HTTP 검증을 거쳤다. 아래 항목은 작업당 다섯 번 재실행했다.

| 작업 | API 수 · CDP 전송 바이트 | 전체 표시 p50 / p95 ms | API 왕복 p50 / p95 ms | 수신 후 DOM 확인 p50 / p95 ms |
| --- | --- | --- | --- | --- |
| 웜 목록 | 1 · 2,240 B | 67.12 / 68.34 | 32.4 / 36.5 | 24.2 / 26.3 |
| 목록에서 상세 시계열 | 2 · 5,359 B | 189.36 / 189.98 | 개요 66.5 / 70.8, 시계열 66.9 / 76.4 | 10.5 / 44.8 |
| 웜 산업 1홉 | 1 · 65,207 B | 192.21 / 233.89 | 170.0 / 209.9 | 22.8 / 23.1 |
| 웜 산업 2홉 | 1 · 301,093 B | 236.14 / 281.78 | 211.1 / 257.5 | 24.2 / 38.0 |
| Topic 검색 | 1 · 1,293 B | 98.44 / 143.70 | 78.6 / 97.4 | 17.7 / 43.4 |
| 문서 검색 | 1 · 2,596 B | 97.54 / 98.23 | 75.7 / 83.4 | 19.0 / 20.4 |

화면 확인 간격과 소형 Fixture의 한계를 유지한다. 실데이터·실제 AI, 운영 AMD64, Linux 브라우저, 웹 전체 무캐시 이미지 빌드, 대규모 보관과 장시간 부하는 미검증이다.

## A02 P2-01 검색 범위 회귀

Topic 상세에서 해당 Topic의 문서 검색으로 이동한 뒤, 같은 탭에서 일반 검색을 열면 필터·결과·오류와 이전 뷰의 요청이 정리된다. 정규화한 쿼리의 Topic ID로 화면 상태를 구분한다. 새 화면은 목적지의 기대 참조로 기준 GET을 실행하며 검색 POST는 사용자 제출로 시작한다.

합성 프로필과 Chrome을 시작한 뒤 기존 스크립트의 독립 모드로 실행한다.

```bash
node web/scripts/topic-browser-smoke.mjs http://127.0.0.1:18735 "$NABI_A02_RESULTS/p2-01" p2-01
```

실제 Mock AI 검색의 HTTP 200 본문을 브라우저에서 보류한 사례에서 기준 `8918b59`는 일반 검색 이동 후 Topic 필터와 취소되지 않은 요청을 남겼다. 수정 후 같은 문서의 범위 변경으로 이전 요청이 취소됐고, 본문을 전달해도 결과는 표시되지 않았다. 새 일반 검색의 POST에는 `topic_id`가 없었다. 탭에서 응답을 제어하는 별도 사례에서는 일반→Topic A와 Topic A→B 이동, 이전 요청의 오류와 완료, 409 이후 새 기준 GET과 POST 자동 재제출 방지를 확인한다.

## A02 P2-02 산업 그래프 홉 회귀

합성 프로필과 Chrome을 시작한 뒤 다음 모드를 실행한다.

```bash
node web/scripts/topic-browser-smoke.mjs http://127.0.0.1:18735 "$NABI_A02_RESULTS/p2-02" p2-02
```

실제 산업 GET으로 기준 후보와 수정판을 대조했다. 기준 `8918b59`의 전체 화면에서 `C01`과 공급 방향을 고른 뒤 2홉을 선택하면 중심이 `A`로 돌아오고 대화상자가 닫혔다. 수정판은 실제 1→2→1홉 응답에서 같은 대화상자와 `C01`·방향·홉 제어 초점을 유지했다. Esc를 누르면 기존 전체 화면 열기 버튼으로 복귀했다.

탭에서 그래프 응답을 제어한 별도 사례에서는 대기 중 이전 노드·근거를 없애고, 사라진 노드의 초점을 현재 홉 버튼으로 옮겼다. 빠른 전환 뒤 오래된 응답은 무시했다. 새 응답에 중심이 없으면 게시된 대체 중심과 안내를 표시했다. I01 실패는 해당 근거를 비우고, 게시물 409와 공통 503은 기존 화면 묶음을 폐기했다.

### 두 P2의 통합 실행 결과

| 환경 | 실행 결과 |
| --- | --- |
| Python과 Web | 전체 Python 485개, Backend 집중 108개, Vue 34개 통과. Event HTTP 18개 및 S01 복구 13개는 집중 회귀에 포함한다. DEMO 활성·기본 빌드와 Vue 타입 검사도 통과했다. |
| Mac ARM64 실제 합성 HTTP | Vite와 정적 서버 각각 기존 실제 응답 110개 검사. 새 회귀는 실제 검색 HTTP 200의 브라우저 전달 지연과 실제 1→2→1홉을 확인했다. |
| Mac ARM64 제어 브라우저 | 두 서버 각각 기존 제어 54개 검사. 새 검색 범위 모드는 서버별 36개, 홉 모드는 서버별 28개 검사이며 각 모드는 앞선 실제 합성과 제어 응답을 모두 포함한다. 기본 DEMO 차단 7개와 기존 Event 브라우저 54개도 통과했다. |
| Linux ARM64 실제 합성 HTTP | 기존 Node·Backend 이미지를 재사용했다. 읽기 전용 UID/GID 10001과 PySpark 비의존을 확인하고 정적 프록시로 Topic 7개 경로, Event 조회·검색을 검증했다. |

새 라이브러리, A01 API와 S01 저장 계약 변경은 없다. 이전 P0 판정과 측정 기록은 유지한다. 전체 화면 가로 편차, 간선 직접 키보드 선택, Vue Flow 옵션 API 사용 중단 예고, DTO 달력 날짜 검증은 후속 범위에 남는다. 실제 데이터·AI, 운영 AMD64, Linux 브라우저, 전체 무캐시 이미지 빌드와 대규모·장시간 부하는 미검증이다.

## A02 갱신 후보 독립 재실행

직전 `8918b59`에서 기록한 Python 485개·Vue 33개·Backend 집중 108개와 기존 브라우저 회귀 통과는 당시 증거다. 동일 후보에서는 검색 범위 전환, 그래프 홉 전환의 P2 두 건을 별도로 재현했다. `efd1c56`에서 승인된 계약을 재검토하고 다음을 다시 실행했다.

| 실행 범위 | 갱신 후보 결과 |
| --- | --- |
| 전체 및 집중 회귀 | Python 485개(Collector·Spark·S01 305, Backend·분석·AI 180), 집중 회귀 108개(Event HTTP 18 및 S01 복구 13 포함), Vue 34개 통과. 실패·skip 0개. Vue 타입 검사와 두 정적 빌드, Event 및 Topic 생성 결과의 동등성을 확인했다. |
| Mac ARM64 실제 합성 HTTP | Vite 및 정적 서버 각각 110개 통과. 두 신규 모드의 실제 경로에서 지연한 검색 HTTP 200과 1→2→1홉 전환을 확인했다. |
| Mac ARM64 탭 제어 | Vite·정적 서버 각각 기존 54개 통과. 실제 HTTP와 제어 응답을 포함한 신규 검색 36개와 그래프 28개도 서버별로 통과했다. 기본 DEMO 차단 7개와 기존 Event 브라우저 54개가 통과했다. |
| Linux ARM64 실제 합성 HTTP | 읽기 전용 UID/GID 10001, PySpark 비설치, Node.js 22.20.0 기존 이미지 구성에서 동일 출처 정적 프록시의 Topic 7개와 기존 Event 조회·검색을 통과했다. |

### 추가 판정 증거 · 동일 게시물 대체 제공의 stale 표시

기존 `api.tests.topic_fixture.topic_fixture`로 만든 임시 v2 게시물만 사용하고 Chrome의 HTTP 응답은 변형하지 않았다. 다음 절차는 표준 브라우저 회귀와 별개다.

1. 정상 게시물 A의 상세와 시계열을 표시한다. 기준 응답은 `stale: false`다.
2. 동일 G01에 새 합성 게시물 B를 게시한 뒤 B의 코어 JSONL만 임시로 손상시킨다. A는 검증 가능한 이전 게시물로 남긴다.
3. 상세에서 산업 탭을 열어 A의 정확한 논리·물리 ID를 지정한 후속 GET을 실행한다. Backend와 Chrome에서 실제 응답 `200`과 동일 ID, `stale: true`를 관찰했다. 그래프가 표시됐으나 경고는 표시되지 않았다.
4. 「Topic 갱신」으로 기준 GET을 다시 실행하면 같은 게시물의 경고가 표시된다.

D02의 홉 전환 상태는 신규 회귀에서 유지된다. D04·D05에는 후속 응답의 대체 제공 상태를 표시하는 결함이 남아 있어 이번 갱신 후보를 보류한다. 기존 비차단 및 운영 미검증 범위는 유지한다. [최종 판정](DEVELOPMENT_STATUS.md#a02-갱신-후보-최종-수용-판정)

## A02 동일 게시물 stale 표시 회귀

화면의 `stale`은 현재 메타데이터와 내용에 쓰이는 기준 응답과 채택된 후속 응답으로 계산한다. 기준 또는 후속 응답의 대체 제공 상태가 남아 있는 동안 경고를 표시한다. 오래된 조각을 교체하거나 제거하면 경고를 다시 판단하며, 취소된 요청은 경고에 영향을 주지 않는다. 상세의 산업 전체 화면도 같은 경고를 표시한다. 기존 게시물 식별자, 기대 참조 및 검색 제출 방식은 유지한다.

### 실제 v2와 제어 브라우저 실행

Node 의존성과 로컬 Chrome CDP를 준비한 뒤, DEMO 활성 정적 빌드를 만든 worktree에서 실제 시험을 실행한다. 실행기는 임시 v2 Fixture와 루프백 서버를 준비한다. 변경 전 번들에는 빌드 당시의 `dist`와 프록시 파일이 있는 디렉터리의 `serve.mjs`를 `--frontend`로 전달한다.

```bash
"$NABI_A02_RUNTIME/backend-dev/.venv/bin/python" -B -m api.tests.verify_topic_stale_http \
  --port 18736 --output "$NABI_A02_RESULTS/stale-http"
```

A의 상세와 1홉을 먼저 표시한다. 기존 I01을 유지하면서 독립적인 F01 바인딩을 바꿔 같은 G01의 임시 게시물 B를 게시하고, B의 코어 JSONL에 실패를 주입한다. 기존 A의 정확한 논리·물리 ID를 보낸 2홉 GET은 `no-store`인 HTTP 200과 `stale: true`로 응답했다. `efd1c56` 기준판은 경고 단언에 실패했다. 수정판은 추가 기준 GET이나 409 없이 2홉과 경고를 함께 표시했다.

기존 합성 프로필과 Vite 또는 정적 서버에서 다음 제어 모드를 실행한다.

```bash
node web/scripts/topic-browser-smoke.mjs http://127.0.0.1:18735 "$NABI_A02_RESULTS/stale" stale
```

제어 모드는 목록 페이지와 상세 탭, 검색 제출의 같은 게시물 후속 응답을 탭 안에서 제어한다. 정상·대체 제공 상태가 함께 남은 경우, 응답 제거·교체, 정상과 stale로 바뀌는 전체 화면, 늦은 취소 응답과 409 이후 POST 횟수를 확인한다. 기준 갱신 이후 그래프 전체 화면 재진입도 검사한다.

| 범위 | 결과 |
| --- | --- |
| 전체 회귀 | Python 485개, Backend 집중 108개, Vue 37개 통과. 실패·skip 0개. Vue 타입 검사, DEMO 활성·기본 빌드가 통과했다. |
| Mac ARM64 | 정적 서버와 Vite 각각 기존 실제 HTTP 110개, 기존 제어 54개, 기존 P2 검색 36개·그래프 28개와 새 stale 제어 56개가 통과했다. 별도 실제 v2 수정판 6개, 기존 Event 브라우저 54개와 기본 DEMO 차단 7개가 통과했다. |
| Linux ARM64 | UID/GID 10001, 읽기 전용, PySpark 없는 기존 Backend와 정적 프록시에서 Topic·Event 합성 HTTP가 통과했다. |

A01 API·S01 계약과 P0 판정은 유지한다. 기존 비차단 항목 및 실제 데이터·AI, 운영 AMD64, Linux 브라우저, 전체 무캐시 이미지 빌드와 대규모·장시간 부하의 미검증 상태도 유지한다.

## A02 최종 후보 독립 재실행

최종 후보 `a2764d5`에서 기존 합성 Fixture, Mock AI와 기존 로컬 런타임으로 재실행했다. `efd1c56`의 검증 수치와 보류 판정은 상단의 갱신 후보 기록에 남긴다. 기존 성능 기록의 해석 범위는 해당 Fixture, 화면 및 캐시 조건으로 유지한다. [측정 조건](#브라우저-성능) · [최종 수용 판정](DEVELOPMENT_STATUS.md#a02-최종-독립-수용-판정)

| 환경 | 이번 독립 재실행 결과 |
| --- | --- |
| 전체 Python·Vue | Spark·Collector·공통 305개, Backend·분석·AI 180개, Vue 37개 통과. 실패·skip 0개. Vue 타입 검사와 DEMO 활성·기본 빌드도 통과했다. |
| Backend 집중 | 108개 통과. 기존 Event HTTP 18개와 S01 복구 회귀가 포함된다. 기존 Event와 Topic 생성 타입을 별도 임시 경로에서 다시 생성해 커밋된 산출물과 대조했다. |
| Mac ARM64 실제 합성 HTTP | Vite·정적 서버 각각 실제 응답 검사 110개 통과. 검색 범위와 그래프 홉의 실제 합성 응답 시나리오도 재실행했다. 별도의 정적 서버 v2 대체 제공 회귀 6개가 통과했다. |
| Mac ARM64 제어 브라우저 | Vite·정적 서버 각각 기존 제어 54개, 검색 범위 36개 및 그래프 홉 28개의 실응답·제어 혼합 회귀, 별도의 stale 제어 56개가 통과했다. Event 브라우저 54개와 기본 DEMO 차단 7개도 통과했다. |
| Linux ARM64 동일 출처 HTTP | 기존 로컬 이미지에서 UID/GID 10001, 읽기 전용 루트와 데이터 마운트, PySpark 비의존성을 확인했다. 정적 프록시의 Topic 7개, 검색 POST 제한과 오류, Event 조회·검색이 통과했다. |

실제 v2 회귀는 임시 Fixture에서 같은 G01의 B를 게시하고 B의 검증에 실패를 주입한 뒤, 기준 화면을 열었던 A의 정확한 논리·물리 ID로 2홉 GET 한 건을 확인한다. 보관된 `efd1c56` 빌드에서는 경고 표시 단언이 실패해 기존 결함을 재현했다. `a2764d5`에서는 `200`, `no-store`, 동일 ID 및 `stale: true`를 확인했고 추가 기준 GET 없이 그래프와 경고를 표시했다. 목록·검색의 경고 수명과 전체 화면 안 경고는 탭에서 응답을 제어해 별도로 확인했다. [v2 실행기](../api/tests/verify_topic_stale_http.py) · [브라우저 검사](../web/scripts/topic-browser-stale-http.mjs)

실제 데이터·AI, 운영 AMD64, Linux 브라우저, 전체 무캐시 이미지 빌드, 대규모 보관과 장시간 부하는 미검증이다. 기존 비차단 후속과 P0 판정을 유지한다.
