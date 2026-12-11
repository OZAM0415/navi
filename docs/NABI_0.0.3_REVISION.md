# NABI v0.0.3 프로젝트 조사와 변경 영향

2026-12-11 KST · 개발자 검토용 문서 개정. 이 보고서의 코드 근거는 v0.0.2 기준 트리에서 읽은 것이다. 실제 서버의 관측값은 개발자 보고 및 기존 장부를 인용한다. v0.0.3 동작과 수용 계획은 [분석 설계](NABI_0.0.3_ANALYSIS_DESIGN.md), [계약 개정안](../contracts/nabi_0.0.3_evolution.md), [Vertical Slice 계획](NABI_0.0.3_PLAN.md)에 있다.

## 조사 기준

| 항목 | 확인 결과 |
|---|---|
| Git 기준 | `main`, `origin/main`의 로컬 추적 ref, `feat/nabi-0.0.2`가 모두 `8cdbe111deec3743f28fd7ecd44936c751437e53`이다. 실행 변경은 `58a6aea` 사용자 등록, `762b74f` 후보, `88bd2bc` 실제 운영 홈·상태이며 `2c7677f`와 `8cdbe11`은 릴리스 문서 이력이다. 설치된 운영 이미지의 digest와 설정을 확인할 권한·증거는 이 조사에 포함되지 않았다. |
| 작업 트리 | 시작 시 main 추적 파일 및 인덱스 변경 0건, 미추적 사용자 파일 6개, 등록 worktree 16개다. S01 미커밋 문서 3개와 보호 목록 83개가 이전 체크섬과 일치한다. 같은 기준에서 분기한 `docs/nabi-0.0.3-revision` worktree에 검토 자료를 둔다. |
| 로컬 실행 근거 | 직전 `88bd2bc`의 장부에는 합성 실제 프로필에서 문서 3건·후보 1개·확정 Topic 0개, Event 미준비 상태의 HTTP·브라우저 및 685 Python, 44 Vue, 45 Chrome 검사와 읽기 전용 Linux ARM64 Backend 검증이 기록되어 있다. [직전 검증 기록](DEVELOPMENT_STATUS.md#2026-12-10-utc--002-실제-운영-홈과-시스템-상태) |
| 운영 관측 | 개발자는 v0.0.2 운영 배포, 실제 Topic HTTP 200, `dataset=real`과 유효 Serving 게시물, Event 미준비를 보고했다. 선행 실제 처리 보고에는 정책뉴스 136건·Bronze 12파일·Silver 중복과 격리 0건·A5000 BGE-M3 1,024차원 벡터 136개 생성 및 재사용·확정 Topic 0개·Pending 136건이 기록되어 있다. 해당 실행의 정확한 입력 세대·권리 스냅샷·시각 및 브라우저 화면은 D01에서 대조한다. [운영 인계](../infra/ops/RELEASE_0.0.2.md) · [실제 처리 보고](DEVELOPMENT_STATUS.md#2026-12-10-utc--nabi-002-topic-candidate와-컨테이너-실행-사용자) |
| 수집과 산업 원천 | D01a의 승인 표본 11건과 과거 메타데이터 125건, 프로젝트 과거 조회 34회 중 20회 사용·14회 잔여, 11월 24일 응답 불일치를 이력으로 유지한다. 2020년 실측 전국표의 로컬 원본 해시가 기존 보존 목록과 일치한다. 사용자 자료에 상품분류 XLSX·기준년 PDF가 존재한다. 두 자료의 발간 근거·각 코드의 정의와 대표 상품 범위·프로파일 생성 및 저장 권리는 별도 검토한다. 33개 상품 거래표 검증과 33개 실제 의미 벡터 게시의 증거는 각각 필요하다. [출처 등록부](SOURCE_REGISTRY.md) · [D01a 원천 검토](D01_SOURCE_READINESS.md) · [2020년 원천 계약](../contracts/industry/bok_2020_v1.md) |
| 후속 운영 보고 | 개발자는 실제 분석 입력 139건, Candidate, 33개 실제 산업 프로파일과 산업 벡터, FAISS 검색 및 S01 게시를 보고했다. 선행 136건 기록은 해당 실행의 이력이다. R01a는 기존 S01과 현재 표시 권리를 대조하고, I01은 실제 프로파일·벡터 참조의 재사용 가능성을 확인한다. |

## 현재 동작의 연결

1. 정책뉴스 Collector가 수집 완료·Coverage 근거와 Bronze를 남긴다. Spark는 정제·중복 제거·리비전·Pending을 관리한다. Runner와 Cron은 승인된 GPU 배치 및 고정 입력 기준 후속 Job을 실행한다. 문서 벡터를 재사용할 때도 dataset·모델·전처리·리비전·용도별 현재 권리를 확인한다. 실제 지원 공간은 BAAI/bge-m3 revision `5617a9f61b028005a4858fdac845db406aefb181`, `title-v1`, CUDA, 1,024차원 L2 단위 벡터다. [실제 운영 흐름](REAL_PIPELINE_OPERATIONS.md) · [임베딩 신원](../ai/contract.py)
2. Topic Input에서 분기한다. Catalog는 기존 중심과 신생 집단의 자격을 검증한다. 독립 Candidate 배치는 토픽 입력 전체에서 Complete-link로 두 문서 이상을 모아 전용 Manifest와 활성 포인터를 게시한다. G01은 Capture의 Catalog와 Input을 읽고, I01·F01은 정확한 G01을 소비한다. [Job 연결](../jobs/operations_pipeline.py) · [Candidate 저장 계약](../contracts/topics/candidates_v1.md) · [Gold 입력 고정](../jobs/batch/topic_gold_inputs.py)
3. S01은 G01 및 선택 기능을 검증해 읽기 모델을 게시한다. FastAPI는 한 요청에 같은 물리 게시물과 현재 권리를 확인한다. Vue는 동일 출처를 사용하며 다음 페이지와 상세에 기대 참조를 전한다. Candidate, Event, 운영 상태는 별도의 근거를 읽는다. [서빙 읽기 경계](../api/topic_serving.py) · [HTTP 계약](../contracts/api/topic_v1.md) · [웹 라우팅](../web/src/main.ts)

## 운영 문제와 코드 근거

| 개발자 관측 | 기준 트리에서 확인한 원인·상태 | D01 또는 Slice에서 확인할 증거 |
|---|---|---|
| 1. 실수집·임베딩 뒤 확정 Topic 0 | 유효 벡터와 G01·Serving 성공만으로 Topic 존재를 의미하지 않는다. Catalog `rebuild`가 발견 근거를 별도로 선별한다. 0개로 유효 게시가 가능하다. [Catalog Batch](../analysis/topic_batch.py) | 실제 초기 설정, Input·Catalog 세대, Pending 사유와 API의 총건수를 같은 캡처에서 대조한다. |
| 2. 유사 그룹이 독립 근거에서 탈락 | `TopicPolicy`는 `min_independent` 2 이상을 요구하고 저장소 실험 값은 3이다. 현재 유효한 `origin_ref`와 정규화 URL을 사용해 독립 근거를 묶는다. 제공처가 하나라는 사실과 독립 기원 수는 별개다. 기사 ID·부처명만으로 독립 근거가 성립하지 않는다. [탐지 정책](../analysis/topics.py) · [기원 근거](../analysis/topic_discovery.py) · [실험 설정](../analysis/topic_policy.synthetic.json) | 실제 `origin_ref`의 적격 분포 및 서로 구분되는 원천의 수를 추출하여 유사도·중복·예산 부족과 원인을 분리한다. |
| 3. Candidate가 하위 분석 미연결 | 후보는 기본 0.60의 별도 설정·두 문서 이상·자체 ID·Manifest를 사용한다. Gold는 Catalog 소속만 집계한다. I01·F01의 Topic 벡터는 그 카탈로그의 Centroid다. 후보의 수나 점수가 높아도 승격·조인이 발생할 경로가 없다. [후보 생성](../analysis/topic_candidates.py) · [Gold 집계](../jobs/batch/topic_trends.py) · [검색 입력](../jobs/batch/topic_search_inputs.py) | 동일 적격 벡터의 후보 그룹과 v0.0.3 Topic 소속의 대응을 표본으로 확인한다. 0.60은 비교 후보로 기록한다. |
| 4. Event가 주요 메뉴에 남음 | 일반 실제 모드의 `/`는 이미 `/topics`로 이동한다. `App.vue`는 Topic·후보·상태 링크 뒤에 Event 대시보드·탐색·산업·검색 링크를 이어 붙인다. Mock과 격리 미리보기는 다른 구성이다. [메뉴 구성](../web/src/App.vue) · [라우터](../web/src/main.ts) | 일반 실제 모드의 빌드와 메뉴 캡처를 대조한다. R04에서 Topic 탐색과 보조 Event를 분리한다. |
| 5. Event 미게시에서 여러 화면 결과 부재 | Event API/서빙과 Topic API/서빙을 독립 로딩한다. Topic 조회 200이어도 기존 Event 대시보드·이벤트 산업·이벤트 검색의 준비 요건은 충족되지 않을 수 있다. Topic의 I01·F01 및 실제 질의 승인도 독립 상태다. [Backend 조립과 설정](../api/app.py) · [Topic 서비스](../api/topic_service.py) | 화면별 실제 요청·응답의 라우트, dataset, 게시 ID, 기능 실패 코드를 확인한다. Event 미게시와 Topic 기능의 미승인·미게시를 구별한다. |
| 6. 수 시간 이슈를 조회하기 어려움 | Vue 날짜 필터는 일 단위 입력이며 HTTP 시각 필터는 이미 게시된 창 시작을 선택한다. 실제 Gold는 `collected_at`만 받고 운영 예시는 86,400초 버킷 하나를 보고한다. `pending_days=7`은 신규 발견에 쓰는 대기 기간이다. 이 값은 조회 범위에 쓰이지 않는다. [타임라인 화면](../web/src/pages/TopicDetail.vue) · [시각 범위](../api/topic_service.py) · [운영 점수 예시](../infra/ops/topic-scoring.example.json) | 실제 운영 버킷·수집 슬롯·원천 발행 시각의 신뢰도를 확인한다. 기존 과거 일자 데이터를 현재 한 번에 수집한 관측으로 시간대별 게시 추세를 만들 수 없다. |
| 7. Job 성공에서 분석 결과를 확인하기 어려움 | `/api/v1/operations/status`는 고정 Job의 최신·마지막 성공과 게시 메타데이터를 읽는다. 표본 기사·벡터·배정 비교·시간창 근거는 해당 상태 계약의 범위 밖이다. [상태 API](../api/operations_status.py) · [운영 API 계약](../contracts/api/operations_status_v1.md) | 같은 Job의 입력 지문 → 출력 Manifest → 상세 행 → 화면을 추적한다. 작업 성공, 데이터의 실제 값, 품질 검토를 각각 기록한다. |
| 8. 권리·운영 설정 부담 | Rights v1에서 출처와 문서·리비전 및 목적별 필드·효력 구간을 조합한다. 서버와 Job의 승인, 모델 공간과 프로필, I01·F01 설정도 별도다. 관리 단계의 중복 입력을 줄일 여지가 있다. [권리 판단](../analysis/source_rights.py) · [실제 운영 설정](../infra/ops/README.md) | 실제 빈번한 차단 사유와 설정 중복을 적격 범위에서 조사한다. 정책 프리셋 전개 전후 동일 권리 결정을 회귀한다. |
| 9. Job 오류 원인 부족 | Runner가 자식 stderr를 폐기하고 성공 stdout에서 제한된 구조화 근거를 읽는다. 상태 API는 정해진 코드와 카운트 중심으로 보여 준다. 기존 조치로 위험한 원문을 차단하며 진단 세부값에도 영향을 준다. [Runner](../jobs/operations_runner.py) · [상태 투영](../api/operations_status.py) | 대표 실패의 단계·종류·안전한 명령/재시도 안내가 충분한지 확인한다. 오류 원문 인입 없이 구조화 사유를 보강한다. |
| 10. 합성 통과와 실제 사용 가능의 간극 | 18/24 기록과 v0.0.2 합성 테스트는 이전 계약의 통합·예외 증거다. 실제 운영자의 입력 선택·브라우저 탐색·라벨 품질·지연은 다른 증거다. [개발 장부](DEVELOPMENT_STATUS.md) | 승인된 실제 샘플의 경로, 캡처, 화면에서 확인한 값·실패 상태, 개발자 판정을 Slice마다 남긴다. |

## 기존 마일스톤

| 기록 | 현재 처리 |
|---|---|
| H01~H12 · G01 · I01 · F01 · S01 · A01 · A02 | 기존 24개 기준 18/24 구현 및 합성 수용 통합 기록이다. 이전 커밋·수용 이력과 P0 10개 판정을 인계한다. |
| D01 | 원천 준비, 격리 실제 프로필, Cron과 운영 상태의 구현 및 실제 처리 보고가 있다. 정확한 배포/세대/권리·Coverage 대조, 실제 화면 증거, 산업 프로파일 및 운영 시각 근거가 남아 있다. |
| D02 | 승인된 실제 자료로 탐지·N:M·관계·랭킹·산업 품질을 평가한다. Lab과 라벨 수집은 R01부터 연결한다. 정식 성능 평가 대상과 절차를 분리한다. |
| O01~O04 | 기존 승인 범위의 자동화·배포·복원·운영 검증을 추적한다. O01 기초 코드는 통합됐다. 기준 문서는 O02~O04의 세부 명칭과 개별 상태를 고정하지 않아, [세부 계획](NABI_0.0.3_PLAN.md#운영-수용-o01o04)의 증거 배치는 제안으로 둔다. |
| R01~R05 | v0.0.3 개정 단계다. 세대별 검증과 개발자 화면 확인을 포함하는 단위로 진행한다. [로드맵](06_ROADMAP.md#v003-마일스톤) |

## 변경 영향

| 요구사항 | 기존 결정·ADR·설계 | 관련 계약·코드·검증 | 이행과 운영 영향 · 승인 |
|---|---|---|---|
| 단일 기사, 다중 소속, 관계·이력 | D02·D09, ADR 0004·0012. [기존 클러스터링](TOPIC_CLUSTERING_DESIGN.md) | [Catalog v1](../contracts/topics/catalog_v1.md) · [Candidate v1](../contracts/topics/candidates_v1.md) · [Batch](../analysis/topic_batch.py) · [할당](../tests/test_topic_assignment.py) · [기원 철회](../tests/test_topic_origin_rights.py) · [후보 테스트](../tests/test_topic_candidates.py) | v2 Catalog를 별도 생성하고 두 파생물을 기존 v1에서 보관한다. 기존 ID 대응·중복/병합 정책·소속 예산·임계값 승인. |
| 랭킹, 시간축·Coverage | D05·D10·D28, ADR 0005. [기존 Gold](TOPIC_GOLD.md) | [Gold v1](../contracts/gold/topic_trends_v1.md) · [Coverage](../contracts/input/collection_coverage_v1.md) · [점수식](../jobs/batch/scoring.py) · [집계 회귀](../tests/test_topic_gold_batch.py) | 기존 기준선과 비교하며 v2 창/랭킹 계약을 게시한다. 승인된 시각 의미·간격·공식·지연 비용 승인. 수집 프로필이나 기존 창의 변경은 별도 결정이다. |
| 산업 의미·공식 거래·문서/Topic 검색 | D11·D18, ADR 0006·0007. [I01](TOPIC_INDUSTRY.md) · [F01](TOPIC_SEARCH.md) | [산업 계약](../contracts/industry/topic_mapping_v1.md) · [FAISS 계약](../contracts/search/topic_faiss_v1.md) · [산업 코드](../analysis/topic_industry_mapping.py) · [FAISS 검사](../analysis/tests/test_topic_search.py) | 새 상위 캡처 기준 파생물 생성. 공식 표와 적격 벡터 재사용. 실제 프로파일, 산업 필터와 표시 기준, 이전 게시물 호환 승인. |
| Topic 통합 Serving·화면 | D02·D17·D26, ADR 0008~0012. [Serving](TOPIC_SERVING.md) · [HTTP](TOPIC_API.md) · [대시보드](TOPIC_DASHBOARD.md) | [서빙 v1](../contracts/serving/topic_v1.md) · [API v1](../contracts/api/topic_v1.md) · [UI v1](../contracts/ui/topic_dashboard_v1.md) · [응답 회귀](../tests/test_topic_serving_response.py) · [브라우저 검사](../web/scripts/topic-browser-smoke.mjs) | 기존 물리 포인터 규칙과 데이터 버전 구분. 별도 응답 스키마/웹 읽기 경로를 검증한다. 호환성·실제 노출 전환 승인. |
| 실제 품질 확인·Explorer·Lab | D19·D27·D28·D32, ADR 0004·0010. [기존 계획](TOPIC_IMPLEMENTATION_PLAN.md) | [AI 계약](../contracts/ai/embedding_v1.md) · [운영 상태 v1](../contracts/api/operations_status_v1.md) · [운영 검증](../api/tests/test_operations_status.py) · [HTTP 검증](../api/tests/test_topic_search_http.py) | 기존 데이터의 전수 재처리보다 읽기 투영과 별도 평가 저장소를 제안한다. 노출 필드·데이터셋 내보내기·평가 및 학습 이용 권리 승인. |
| 업로드·권리 설정·오류 근거 | D06·D13~D16·D27, ADR 0002·0003 및 운영 결정. [실행·복구](REAL_PIPELINE_OPERATIONS.md) | [Rights v1](../contracts/input/source_rights_v1.md) · [Job 계약](../contracts/operations/job_execution_v1.md) · [Runner 회귀](../tests/test_operations_runner.py) · [수집 복구](../tests/test_operations_collection_recovery.py) | 기존 Ledger·Cron을 재사용하고 관리 입력·안전한 진단을 추가한다. 자료/권리 사용, 업로드 경계·크기·보존·운영 설정 승인. |

## 데이터 이행과 복구

```mermaid
flowchart LR
    Raw["보존 · Bronze · Silver · 체크포인트"] --> Input["재검증 · Topic Input"]
    Embed["보존 · 적격 BGE-M3 문서 벡터"] --> Input
    Policy["새 Topic 정책"] --> Catalog["재생성 · Catalog와 관계"]
    Input --> Catalog
    Catalog --> Trend["재생성 · Gold 창과 랭킹"]
    Trend --> Mapping["재생성 · 매핑"]
    Trend --> Index["재생성 · 검색 교환본과 FAISS"]
    BOK["보존 · 공식 표와 적격 프로파일 벡터"] --> Mapping
    Trend --> Pub["새 Serving 읽기 모델"]
    Mapping -.->|선택 산업 결과| Pub
    Index -.->|선택 검색 결과| Pub
    Legacy["보존 · v0.0.2 게시물과 Ledger"] --> Rollback["기존 리더 · 적격성 검증 후 롤백"]
    Pub --> Canary["병렬 검증 · 정확한 새 참조"]
```

- **재사용 대상.** Bronze 원본·Silver 리비전과 체크포인트, 승인된 현재 문서·산업 벡터, 원천 2020년 거래표와 정규화 결과, Compose 운영 이미지·GPU 모델 캐시와 Job Ledger를 이어받는다. 기존 Candidate·Catalog·Gold·FAISS·Serving은 비교·재현·롤백에 사용한다. 재사용 전에 권리·필드·물리 무결성과 정확한 상위 참조를 확인한다.
- **정책별 갱신.** 생성·소속 변경은 Catalog부터, 랭킹·기간만 변경하면 바뀐 Gold와 그 상위 참조에 영향받는 I01·F01·S01을 새로 게시한다. I01과 F01은 정확한 G01에서 독립적으로 진행한다. 인덱스 재생성은 기존 검증 벡터로 수행할 수 있다. 출처 정책이나 리비전이 바뀐 경우 적격 목록부터 다시 대조한다. 모델 가중치나 전처리가 바뀌면 해당 공간의 기사·산업·질의 벡터, Anchor/Centroid, 검색·분석 세대를 함께 교체한다.
- **전환.** 격리 경로에서 새 writer가 독립 포인터를 만든 뒤 검증 reader가 개정 산출물을 읽는다. 기본 화면 전환 전 운영자와 실제 표본·권리·지연·409 및 이전 정상 세대 선택을 확인한다. S01 포인터/물리 게시물 v2는 이미 존재하는 저장 형식이며, 새 분석 데이터의 계약 버전과 별개의 축이다.
- **롤백.** 승인된 이미지·프로필·정확한 v0.0.2 게시물 조합을 한 단위로 되돌린다. 세대 교차 조인을 막고, 새 정책에서 철회된 근거는 이전 화면에도 현재 권리를 적용한다. 유효한 이전 세대가 없으면 준비 불가를 표시한다. 운영 전환과 복구는 별도 승인 대상으로 기록한다.

## 확인한 문서 범위

| 원천 | 검토 근거와 개정 위치 |
|---|---|
| 기본 문서 | [AGENTS](../AGENTS.md) · [README](../README.md) · [PRD](01_PRD.md) · [Architecture](02_ARCHITECTURE.md) · [데이터](03_DATA_SPEC.md) · [분석](04_ANALYSIS.md) · [API·UI](05_API_UI.md) · [로드맵](06_ROADMAP.md) · [Decisions](DECISIONS.md) · [장부](DEVELOPMENT_STATUS.md) |
| Topic과 Event | [방향](EVENT_TOPIC_DESIGN.md) · [클러스터링](TOPIC_CLUSTERING_DESIGN.md) · [구 구현 계획](TOPIC_IMPLEMENTATION_PLAN.md) · [탐지](TOPIC_DETECTION.md) · [Gold](TOPIC_GOLD.md) · [산업](TOPIC_INDUSTRY.md) · [검색](TOPIC_SEARCH.md) · [Serving](TOPIC_SERVING.md) · [API](TOPIC_API.md) · [대시보드](TOPIC_DASHBOARD.md) · [Event 탐지](EVENT_DETECTION.md) · [Event 산업](EVENT_INDUSTRY.md) · [Batch](SPARK_BATCH.md) · [FAISS 준비](FAISS_PREPARATION.md) |
| 원천·권리·운영 | [Rights·Coverage](RIGHTS_INPUT_V1.md) · [출처](SOURCE_REGISTRY.md) · [기관 문의 이력](POLICY_NEWS_INQUIRY.md) · [D01 미리보기](D01_REAL_PREVIEW.md) · [D01 준비](D01_SOURCE_READINESS.md) · [운영 전환](OPERATIONS_TRANSITION.md) · [실제 파이프라인](REAL_PIPELINE_OPERATIONS.md) · [운영 구성](../infra/ops/README.md) · [0.0.2 릴리스](../infra/ops/RELEASE_0.0.2.md) |
| ADR와 계약 | 기준의 [ADR 0002~0012](adr)와 [contracts 구성](../contracts)을 검토했다. 대체 관계는 [Decisions](DECISIONS.md#v003-개정-결정)에, v1 파일별 보존과 버전 후보는 [개정안](../contracts/nabi_0.0.3_evolution.md)에 기록한다. |

## 변경 문서와 검증

| 변경 묶음 | 목적 |
|---|---|
| `AGENTS.md`, `collectors/AGENTS.md`, `README.md` | 기존 main 디렉터리의 로컬 작업·검토, 기능별 실제 수용과 v0.0.2 운영·v0.0.3 설계의 제품 소개 |
| `docs/01_PRD.md` ~ `docs/06_ROADMAP.md` | 제품 범위, 목표 아키텍처 Mermaid, 데이터·분석·UI, 마일스톤 순서 및 수용 근거 |
| `DECISIONS.md`, `DEVELOPMENT_STATUS.md` | 확정 방향과 상세 승인 항목, 기존 검증·운영 보고와 현재 작업의 이력 |
| `EVENT_TOPIC_DESIGN.md`, `TOPIC_CLUSTERING_DESIGN.md`, `TOPIC_IMPLEMENTATION_PLAN.md` | 기존 발견 규칙·합성 검증과 새 목표의 적용 범위 명시 |
| 개정 보고서, `NABI_0.0.3_ANALYSIS_DESIGN.md`, `NABI_0.0.3_PLAN.md` | 운영 관측·코드 근거의 대조, 재사용/재생성 다이어그램, 상세 대안과 브랜치별 다음 작업 |
| ADR 0013~0015, `contracts/nabi_0.0.3_evolution.md` | 대체 범위, 신규 계약 후보와 병행 전환 |

참조 검사는 변경 문서의 로컬 링크·앵커, 신규 Mermaid 2개의 선언·연결·흐름, 추적·신규 Markdown의 `git diff --check`를 포함한다. 기존 기준선의 ADR과 계약 파일도 목록과 문서 경계로 대조했다. v0.0.3은 구현 목표, 기존 Event/Candidate 및 운영 문서는 해당 버전의 재현 근거로 연결했다. 이 검토의 실행·테스트 코드 및 기존 계약 형식 diff는 0이다. [작업 검증 기록](DEVELOPMENT_STATUS.md#2026-12-11-kst--nabi-v003-방향과-개발-계획-개정)

머메이드 렌더링, 회귀 재실행과 운영 데이터의 기능 수용은 이번 증거 범위 밖이다. 운영 이미지 digest·실제 설정, 보고된 실제 입력과 현재 S01 참조, 보유 산업 자료의 프로파일 이용 근거, 발행 시간축의 해상도는 D01과 해당 Slice에서 확인할 사항이다. 임계값과 랭킹 정책의 운영 값은 R01/R02/D02에서 실제 데이터로 평가한다.
