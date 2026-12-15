# 불나방 NABI 프런트엔드

## 실행

Node.js 22.20.0과 npm 10.9.3을 사용했다. 정확한 전이 의존성은 `package-lock.json`에 고정한다. 작업은 `web/`의 전용 npm 환경에서 진행한다.

| 의존성 | 설치 버전 | 용도 |
|---|---|---|
| Vue | 3.5.47 | Composition API와 Single File Component |
| Vue Router | 4.6.5 | Vue 3.5 호환 History 라우팅. 외부 상태 저장소가 필요 없는 4 계열 |
| Vite, 공식 Vue 플러그인 | 8.4.1, 6.1.1 | 개발 서버와 정적 번들. 현행 Node 22.20.0은 요구 조건 22.12 이상을 충족 |
| Apache ECharts | 6.1.0 | 경량 등록 방식의 시계열 차트와 툴팁 |
| Vue Flow Core | 1.48.2 | Vue 3 호환 노드·간선 렌더링 및 확대·선택 |
| TypeScript, vue-tsc | 5.9.3, 3.4.0 | Vue 컴포넌트와 생성한 응답 타입 검사 |

라이브러리 용도와 버전을 배포 메타데이터에서 확인했다. [Vite](https://vite.dev/guide/) · [Vue Router 4.6.5](https://www.npmjs.com/package/vue-router/v/4.6.5) · [Vue Flow Core](https://www.npmjs.com/package/@vue-flow/core) · [Apache ECharts](https://www.npmjs.com/package/echarts/v/6.1.0)

로컬에서 Backend를 `127.0.0.1:18092`에 시작한 뒤 개발 화면을 실행한다. 다른 사설 Backend를 쓸 때 개발 서버의 업스트림은 `NABI_WEB_BACKEND_ORIGIN`으로 지정한다. `VITE_API_BASE_URL`을 비워 두면 개발과 운영 모두 브라우저의 동일 Origin으로 요청한다. [Backend 합성 세대 준비](../infra/backend/README.md)

```sh
cd web
npm ci
npm run contracts
npm test
npm run build
npm run dev -- --port 5173 --strictPort
```

## 설계 및 화면

프로젝트 루트의 `불나방 산업 영향 분석 플랫폼 UI 설계 보드.png`와 사용자 디자인 명세를 참고했다. `style.css`에 지정된 Dark Navy와 Orange, 216px 탐색 영역, 64px 헤더 및 12열 레이아웃을 구현했다. 1100px부터 사이드바를 줄이고 768px 이하에서는 패널을 세로로 배치한다. 폰트는 로컬 시스템 폰트 스택을 사용한다.

| 화면 | 표시 내용과 데이터 계약 |
|---|---|
| 대시보드 `/` | 관측·급상승 사건 수, 연결 산업 수, 사건별 시계열, 트렌드 순위, 산업 그래프와 최근 사건. 기간 버튼은 Backend가 지원하는 시계열 조회 범위에 적용한다. |
| 사건 탐색 `/events` | 상태·출처·산업 필터와 정렬, 오프셋 페이지네이션, 사건별 산업 관련성 |
| 사건 상세 `/events/:eventId` | 관측 시작·최근 시각, ECharts, 기준선·신뢰도·가중치, 게시된 그래프와 문서 계보 |
| 산업 관계 `/industry` | 선택 사건, 기본 1홉 및 2홉 전환, 방사형 Vue Flow, 중심 산업 변경, 거래 방향 필터, 셀·원본 근거 |
| 의미 검색 `/search` | 문서·사건·Top-K·산업·원천·사건 필터, 코사인 유사도, 근거와 사건 이동 |
| 데이터 출처 `/sources` | 실제·합성 표지, 수집 확인 구간·쿼터, 기준선 및 임베딩 이용 범위 |
| 시스템 상태 `/status` | 실제 모드는 Backend 응답, 양 Serving, 파이프라인 및 Job 원장을 표시한다. Mock은 기존 Event 준비 상태를 표시한다. |
| Topic 대시보드 `/topics` | 트렌드 기준 목록, 출처·산업 코드 필터, 정확한 게시물에 고정된 페이지 |
| Topic 후보 `/topics/candidates` | 별도 실험용 게시물의 문서 수, 그룹 내 최소·최대 코사인 유사도, 현재 표시 권리가 있는 기사 제목과 원문 링크 |
| Topic 상세 `/topics/:topicId` | UTC 시간창, 권리 적격 문서, 정확한 Event 연결, 지연 조회 산업 그래프 |
| Topic 의미 검색 `/topics/search` | Topic·문서 대상과 코사인 순위, 문서에 한정된 출처·Topic 필터 |

PNG의 숫자와 사건명은 예시다. 전체 고유 수집 문서 수와 순위의 점수 변화는 현행 API에 전역 수치가 없으므로 미제공 상태로 다뤘다. 산업 패널의 값은 의미 매핑 관련성이다. 공급·사용 관계와 금액은 공식 거래 기록으로 별도 표시한다. 합성 스냅샷에는 `DEMO DATA`를 표시하고 운영 빌드는 합성 스냅샷을 기본 차단한다. [OpenAPI 계약](../contracts/api/openapi.v1.json)

## 산업 네트워크

대시보드는 중심과 반환된 거래 금액 절댓값 상위 직접 이웃 최대 6개를 표시한다. 상세 화면에서는 기본 1홉으로 시작하고, 2홉에서는 공식 경로 중 연결된 중간 산업이 있는 경우 외곽에 표시한다. 상세는 안쪽과 바깥쪽에 각 최대 12개를 배치한다. 같은 산업에 직접 거래도 있으면 가장 짧은 홉에 배치한다. 조회 한도를 적용한 두 응답은 같은 Serving 세대에서 가져오고, 2홉을 표시할 때도 1홉 응답의 간선을 보존한다.

중심 변경과 산업 선택은 독립적이다. 선택하면 인접 거래와 원본 근거를 보여 주며 그 외 연결의 채도를 낮춘다. 양방향 거래는 서로 다른 곡선을 쓰고 화살표는 공급→사용 방향을 가리킨다. 선 굵기는 현재 표시된 거래의 절댓값 제곱근을 최댓값으로 정규화한다. 음수 거래는 노란 점쇄선, 간접 거래는 파란 점선으로 표시한다. 산업 관련성 수치는 상세 패널에 별도로 표시한다. 긴 이름은 두 줄과 툴팁을 사용한다. 상세 분석 화면의 전체 화면 대화상자는 Esc로 닫을 수 있고 닫힌 뒤 제어 버튼으로 초점이 돌아간다.

## 구성 학습과 장애 처리

- `App.vue`와 `main.ts`에서 Vue Router의 SPA 탐색, 공통 사이드바와 헤더를 확인할 수 있다. Vue 컴포넌트는 props로 계약에 맞는 데이터를 받고, 이벤트로 화면 선택을 전달한다.
- `data.ts`의 Composition API `ref`, `computed`, `watch`로 화면 상태를 분리했다. 공통 상태 조회는 30초마다 실행한다. 쿼리와 페이지 변경 시 `AbortController`로 기존 Fetch를 취소하고 화면에서 늦은 응답을 무시한다. 성공 응답에서 Serving 세대와 데이터셋을 비교하고 불일치하면 새 세대를 조회한다. 사건 조회에 여러 요청이 필요하면 동일 세대의 응답을 하나의 화면 상태로 적용한다.
- `scripts/contracts.mjs`는 실제 OpenAPI로 타입을 만든다. `api.ts`도 같은 OpenAPI에서 성공 응답 스키마를 검증한다. 요청 경로·시간 제한 및 서버 오류는 공통 클라이언트에서 처리한다. 데이터가 없거나 분석 기준선이 모자랄 때의 표시와 연결 실패, AI 검색 실패는 각 화면에서 구분한다.
- `TrendChart.vue`는 시간창의 원래 수치로 점과 선을 그린다. 게시되지 않은 구간과 계산할 수 없는 종합 점수는 `null`이며 관측 0건은 `0`이다. `IndustryGraph.vue`는 공식 산업 코드를 Node ID로 사용하고 공급→사용 Edge에 방향을 둔다. 선택한 Edge 세부는 음수 부호와 백만원 단위, 공식 자료의 셀을 유지한다.
- 운영 이미지는 Vite가 미리 만든 정적 파일을 Node 표준 HTTP 서버로 제공한다. 이 서버는 SPA 심층 링크를 `index.html`로 전달하고, 알려진 사용자 Backend 경로만 고정 업스트림으로 전달한다. `healthz`는 프런트엔드 프로세스를 확인한다. 사용자 접속 경계는 기존 사설 LAN·WireGuard 정책을 따른다.

## Docker 및 실제 브라우저

Backend 검증 fixture를 준비한 환경에서 같은 Compose 프로젝트로 실행한다. 운영 배포에서는 `NABI_WEB_ALLOW_DEMO` 기본값 `false`를 사용한다. 합성 검증에서만 승인된 `true` 빌드를 선택한다. 프런트엔드의 기본 게시 주소는 루프백 `127.0.0.1:18093`이다. [환경 예시](../infra/web/.env.example)

```sh
export NABI_WEB_ALLOW_DEMO=true
docker compose -f infra/backend/compose.yaml -f infra/backend/compose.verify.yaml -f infra/web/compose.yaml up -d --build --wait
```

로컬 Chrome의 디버깅 주소를 루프백으로 열고 아래 명령으로 화면과 스크린샷을 검증한다. 기본 주소는 `http://127.0.0.1:9225`다. 브라우저 검증에는 별도의 npm 도구를 추가하지 않았다. 페이지네이션과 Serving 세대 전환의 극단 사례는 검증 탭의 HTTP 응답만 제어했다. 정상 화면, 검색, 빈 결과, 장애·재시작은 실제 Backend와 Compose를 사용했다.

```sh
node web/scripts/browser-smoke.mjs http://127.0.0.1:18093 .data/frontend-screenshots
```

`browser-smoke.mjs`의 세 번째 인자 `graph-sparse`는 별도 합성 간선으로 2홉·음수·공급·사용 필터를 재현한다. `ai-down`, `backend-down`, `restarted`, `no-demo`로 각 상태를 따로 확인할 수 있다. 각각 테스트용 Mock AI 중단, Backend 중단, 프런트엔드 재시작, 기본 운영 빌드에 해당한다. [실행 결과와 스크린샷 목록](../docs/DEVELOPMENT_STATUS.md)

## Topic 화면

별도 Topic 생성기와 런타임 검증은 A01 합본 OpenAPI를 사용한다. 같은 출처 프록시는 Vite와 정적 Node 서버에서 경로·메서드 및 검색 본문 제한을 공유한다. Topic 화면 데이터는 데이터셋, 논리 ID와 물리 ID로 고정된다. 409 재시작과 30초 적격성 갱신은 이전 결과를 비우며, 검색은 사용자 제출이 필요하다. [화면 계약](../contracts/ui/topic_dashboard_v1.md)

로컬 D01 실제 미리보기는 일반 빌드 산출물을 `node web/serve.mjs --real-preview`로 실행한다. `127.0.0.1:18697`에서 전용 Backend `127.0.0.1:18696`으로 Topic 요청을 전달한다. 게시물이 준비될 때까지 미리보기와 품질 미검증 표지 아래에 게시물 없음 상태를 표시한다. [Backend 프로필과 실행 계약](../contracts/api/topic_v1.md#backend-프로필-설정)

기존 Event 화면과 함께 D01 검증용 실제 Topic을 열려면 일반 정적 서버에 `NABI_WEB_TOPIC_DATASET=real`을 지정한다. Backend에도 실제 루트를 설정해야 한다. 정적 서버는 실행 시 HTML에 모드를 지정하고 같은 출처로 API를 전달한다. GPU 질의 승인 뒤에만 `NABI_WEB_ENABLE_REAL_QUERY=1`을 추가한다. 이 설정은 검색 폼을 표시하며 실제 요청 승인과 모델 검증은 Backend 및 GPU API가 수행한다. [Topic 검증 화면 계약](../contracts/ui/topic_dashboard_v1.md)

Topic 후보는 자체 게시물 세대로 페이지를 고정한다. 게시물이 바뀌면 첫 페이지로 한 번 돌아간다. 30초 주기 갱신과 탭 복귀 시 최신 응답을 요청하며 조회를 시작할 때 이전 기사 표시를 비운다. 합성 단일 출처 후보와 표시가 허용된 제목·링크로 검증 서버를 준비한 뒤 `node web/scripts/topic-browser-smoke.mjs http://127.0.0.1:18093 .data/topic-candidate-browser candidates`를 실행한다. 이 검사는 실제 첫 HTTP 응답의 화면 표시와 이후 응답을 제어한 권리 제한 상황을 구분해 확인한다.

산업 탭은 1홉으로 시작한다. 홉을 바꾸면 이전 근거를 비우고 새 응답에서 중심을 다시 확인한다. 같은 게시물의 조회 동안 전체 화면과 홉 제어의 초점을 유지하며, 기존 중심을 표시할 수 없으면 대체 결과를 안내한다. Topic 매핑은 무방향이고 거래는 공식 공급→사용 방향과 부호가 있는 거래 금액을 유지한다. 좁은 화면은 표시 이웃을 홉별 6개까지 제한한다. 텍스트 근거와 조작은 그래프와 함께 제공한다. Mac·Linux 실행과 Chrome CDP의 실제 HTTP 및 제어 응답, 스크린샷, 성능 조건은 A02 문서에 있다. [Topic 검증](../docs/TOPIC_DASHBOARD.md)
