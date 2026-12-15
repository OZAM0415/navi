# 개발 진행 장부

## DF03 정책뉴스 부제목

2026-12-15 KST · [Issue #3](https://github.com/OZAM0415/navi/issues/3) · **In Review** · `feat/df03-policy-news-collector` · 기준 `main` `d217fc828ccf5443210e0fff0852d7a959b22726`(DF02 포함). 운영 v0.0.3, P0 판정과 운영 기술 부채 #1을 유지한다. 로컬 구현·최종 검토·합성 검증을 마쳤다. 이번 승인은 로컬 커밋까지이며 원격 반영·병합·실제 원천 수용·운영 배포는 남아 있다.

- [공통 수집 경로](../collectors/nabi_collector/policy_news.py)와 [슬롯 정제](../collectors/nabi_collector/policy_subtitles.py)에 세 키를 추가했다. [Collector 안내](../collectors/README.md#df03-부제목-관측), [데이터 명세](03_DATA_SPEC.md), [등록부](SOURCE_REGISTRY.md#policy-news), [공통 계약](../contracts/silver/document_v2.md#정제와-품질), [DF02 검증 표](DF02_DOCUMENT_CONTRACT.md#회귀-검증-계획), [단계별 계획](NABI_0.0.4_PLAN.md), [로드맵](06_ROADMAP.md)과 [문서 색인](README.md)에 반영했다.
- T01~T03의 Collector 구간은 [단건·감사·운영 비교](../collectors/tests/test_policy_news.py)와 [Spark v1 시험](../tests/test_policy_news_silver.py)으로 검증했다. 기존 제목·필수 메타데이터, 승인·건수 검사와 문자열 payload를 유지했다. 임시 파일 게시 직전과 로그·오류·격리에서 금지 필드의 합성 표식을 검사했다.
- T16~T17의 [인계 입력](../tests/fixtures/policy_news_subtitles.json)은 미수집, 결측, 추가, 변경, 제거, 복원, 과거 미수집 재생, 부분 키다. Spark v1에서 유효 관측 8건 중 새 리비전 1건, 중복 7건, 계보 8건, 임베딩 대기 1건이었다. 별도 ID 불일치 2건은 모두 격리됐다. 확장 해시는 예시 검산만 했다. DF05의 최신 선택·과거 재생 방어와 실제 v2 배치는 미검증이다.
- [운영 복구](../tests/test_operations_collection_recovery.py)에서 구·신 슬롯은 추가 요청 없이 원본 바이트를 재사용했다. 응답 확인 후 게시 전 중단은 자동 재요청을 막고, 게시 후 중단은 승인·실물 검증 후 복구한다. 원천 0·적격 0, 승인 만료, 호출 예산과 불완전 증거를 구분했다. 단건 CLI에서 두 번째 기사의 슬롯 해석이 실패하면 첫 기사까지 포함한 임시 파일을 정리하고 완료를 남기지 않음을 확인했다. 원장·저장기·Spark 코드는 유지했다.

최초 회귀에서 Python 727개, Vue 47개가 통과했다. 최종 검토에서 XML 요소 양쪽의 문자열이 잘못된 엔티티를 만들거나 HTML 비표시 영역이 일찍 끝나는 경우, CDATA에 인코딩한 비교식이 거부되는 경우를 재현했다. XML 텍스트 단위로 문자 참조를 처리하고 HTML 비표시 요소의 종료와 잔여 태그 검사를 보완했다. 회귀 10건을 추가한 뒤 다시 실행한 결과는 아래와 같다.

Mac ARM64 로컬 합성 실행. 저장소 루트 기준으로 각 환경의 Python과 기존 pytest 경로를 사용했다. pytest 공통 옵션은 `-B -m pytest -q -rs -p no:cacheprovider --tb=short`, 자동 플러그인 로드는 끄고 실행했다. PySpark 4.1.4, JDK 17, Python 3.12, `local[2]`, 루프백, 테스트별 임시 경로를 사용했다.

| 명령 | 결과 |
|---|---|
| `.data/spark-dev/.venv/bin/python -B -m pytest -q -rs -p no:cacheprovider --tb=short collectors/tests tests` | 509 통과, Spark UDF 경고 4건 |
| `.data/backend-dev/.venv/bin/python -B -m pytest -q -rs -p no:cacheprovider --tb=short api/tests analysis/tests` | 188 통과, OpenTelemetry 경고 1건 |
| `.data/ai-dev/.venv/bin/python -B -m pytest -q -rs -p no:cacheprovider --tb=short ai/tests` | 40 통과 |
| `npm --prefix web test` | 47 통과 |
| `cd collectors && python3 -B -m pytest -q -rs -p no:cacheprovider --tb=short tests --ignore=tests/test_spark_bronze.py` | Python 3.14 추가 확인 62 통과, 중복 집계 제외 |

최종 회귀 Python 737개, Vue 47개 통과. 실패·skip 0개. 로컬에 대조할 정책뉴스 XML 표본이 없어 실제 부제목 형태와 정제 결과, 저장·분석 이용 범위를 확인하지 못했다. 운영 Collector 실행도 미검증이다. 신규 API 호출, GPU·VM 실행, 과거 재수집과 운영 전환은 진행하지 않았다.

로컬 커밋은 기능·검증·문서 `feat(collector): collect policy news subtitles`와 [루트 지침](../AGENTS.md)·[Collector 지침](../collectors/AGENTS.md)·PR 양식(`.github/pull_request_template.md`)을 다루는 `docs: standardize issue and pull request workflow`로 분리한다. 둘 다 `Refs #3`으로 연결하고 Issue 종료는 보류한다.

## 2026-12-15 KST · DF02 설계 확정과 문서 커밋

`docs/df02-document-contract` · 기준 `main`의 `b68a0bbc8b5345cf4c852076250608b486340959` · 운영 릴리스 v0.0.3 유지. 아래 검토 이력의 상태는 각 검토 시점 기준이다.

- [DF01](DF01_GAL_PROFILING.md)은 원천 프로파일링에 한해 **Completed**, [DF02](DF02_DOCUMENT_CONTRACT.md)는 설계·문서화·검토·개발자 승인에 한해 **Completed**다. [DF03~DF08](NABI_0.0.4_PLAN.md)은 **Planned**다. 기존 P0 판정, 운영 기술 부채와 GitHub Issue #1의 처리 상태는 변경하지 않았다.
- [ADR 0017](adr/0017-document-contract.md) **Accepted**. 기존 Bronze 봉투, Silver v2와 독립 체크포인트, 문서·개정 키 호환 및 기존 제목 임베딩을 [공통 계약](../contracts/silver/document_v2.md)에 반영했다. 부제목은 Collector에서 슬롯별로 정제하고 Silver에서 LF로 결합한다. 미확인 변경 정보는 제외하며 GAL 운영 수집은 비활성이다.
- 공식 Markdown 21개(기존 15개와 신규 6개)에 설계·계획·출처·의사결정·장부와 아래 README 및 상세 흐름 개선을 함께 담았다. 커밋 메시지는 `docs: establish v0.0.4 data foundation and DF02 document contract`다.
- `git status`, `git worktree list`, `git diff --check`와 신규 문서 공백 검사, Python 상대 링크·앵커·민감정보 패턴 검사 및 합성 JSON·12개 필드 해시·임베딩 키 검산을 수행했다. 로컬 Chrome으로 Mermaid 13개를 다시 렌더링했다. 기존 README 실행 예시 4개와 화면 경로 6개를 보존했다.
- 새 수집기·Silver v2 구현, 데이터 이행, 애플리케이션 전체 회귀와 운영 검증은 수행하지 않았다. 다음 작업은 [DF03](NABI_0.0.4_PLAN.md#df03--정책-뉴스-collector-확장)에서 부제목 미수집과 제거를 구분할 증거 및 원천 필드 허용 범위를 확인하는 것이다. 착수는 별도 요청에 따른다.

## 2026-12-15 KST · DF02 추가 검토 — README와 분석 흐름

기준은 `main`의 `b68a0bbc8b5345cf4c852076250608b486340959`다. 이전 그림은 실제 입력과 검증 참조, 별도 Event MVP와 후속 계획을 함께 보여 주어 처리 순서를 구별하기 어려웠다. [README](../README.md#다단계-분석-파이프라인)에 v0.0.3의 핵심 흐름을 남기고 선택 기능은 점선으로 구분했다.

- [물리 배치와 문서 처리](02_ARCHITECTURE.md#v003-운영-기준), [Topic](TOPIC_CLUSTERING_DESIGN.md#v003-분류-경로), [Event](EVENT_DETECTION.md#event-mvp-데이터-흐름), [Gold](TOPIC_GOLD.md#관측량과-점수), [산업](TOPIC_INDUSTRY.md), [검색](TOPIC_SEARCH.md), [Serving](TOPIC_SERVING.md)을 각각의 입력과 출력으로 설명했다. v0.0.4 목표도는 운영 구성과 분리했다.
- [실행 코드](../jobs/operations_pipeline.py)와 [Runner](../jobs/operations_runner.py)를 대조해 [자동 배치 순서](../infra/README.md#v003-자동-배치와-복구)와 [운영 검증](REAL_PIPELINE_OPERATIONS.md)을 정리했다. Candidate와 v1 Catalog는 같은 Input을 읽는다. CPU 색인과 Serving 게시는 독립 작업이다.
- 로컬 Chrome과 기존 Mermaid 확장으로 흐름도 12개와 시퀀스 1개를 SVG로 렌더링했다. README 핵심 그림의 노드·연결은 37·66개에서 13·14개로 바뀌었다. 같은 900px 폭에서 최소 글자 크기는 약 3.9px에서 16px로 커졌다. 화면에서 한글과 화살표 배치를 확인했고, 기존 실행 예시 4개와 화면 경로 6개를 대조했다.
- `git status`, `git diff --check`, Python 상대 링크·앵커 검사와 합성 해시 예시 검산을 수행했다. GitHub 화면과 운영 VM의 실제 활성 설정은 확인하지 않았다. 애플리케이션·운영 설정·P0 판정은 유지했다. 커밋은 하지 않았으며 DF03 구현은 개발자 검토 이후 별도 작업이다.

## 2026-12-15 KST · DF02 최종 설계 검토

`main` · `b68a0bbc8b5345cf4c852076250608b486340959` · DF02 In Review · DF03 Planned. 아래 최초 검토안의 이력은 유지한다. 이번 검토는 문서 범위에서 통과했으며 개발자 최종 확인과 커밋은 별도다.

- 미커밋 Markdown 13개를 검토했다. [ADR 0017](adr/0017-document-contract.md)·[의사결정 원장](DECISIONS.md)·[아키텍처](02_ARCHITECTURE.md)에서 Bronze 봉투 유지, Silver v2와 독립 체크포인트 채택 및 운영 v1 보존을 구분했다. [DF01](DF01_GAL_PROFILING.md)의 5,380건은 설명문 필터 전 수치다.
- [출처 등록부](SOURCE_REGISTRY.md)·[문서 계약](../contracts/silver/document_v2.md)에 부제목 미수집과 제거, 원천 변경 정보의 보존 한계, 과거 재수집, GAL 적격 0건과 미확인·오류의 구분을 보완했다. [DF02](DF02_DOCUMENT_CONTRACT.md)에서 작업 루트 밖의 활성 프로필, 작성자 잠금, 키별 상태 재사용, Input 1,000행 상한과 후보 비교 예산을 검토했다.
- `git status`, `git rev-parse`, `git diff --check`와 신규 Markdown별 `git diff --no-index --check`를 확인했다. Python으로 상대 링크·앵커, JSON 3개, 기존 12개 필드의 해시와 확장 제안식을 검산했다. 합성 정책뉴스로 v1 `decode_bronze`의 기존 필드 동등성과 GAL 미등록 거부를 확인했다. 부제목 없음→추가→변경→제거에서 리비전과 `embedding_key`는 각각 세 종류였고 마지막 값은 최초와 같았다. 로컬 Chrome에서 Mermaid 5개가 SVG로 렌더링됐다.
- [DF03 착수 계획](NABI_0.0.4_PLAN.md#df03--정책-뉴스-collector-확장)에 공통 추출 지점·정제 책임안·합성 시험과 완료 조건을 기록했다. 다음 검토는 확장 수집기 식별 방식과 허용 필드다. T01~T20은 후속 구현 검증 계획이다. Spark 실행, 실수집, GPU·운영 검증과 데이터 이행은 하지 않았다. 기존 P0 판정 유지, 애플리케이션 변경·커밋·push 없음.

## 2026-12-15 KST · v0.0.4 Data Foundation 문서 검토안

기준은 `main`의 `b68a0bbc8b5345cf4c852076250608b486340959`이다. 조사 시작 시 로컬 `origin/main` 및 `v0.0.3` 태그 대상과 일치했다. [DF01](DF01_GAL_PROFILING.md)은 원천 프로파일링에 한해 Completed, [DF02](DF02_DOCUMENT_CONTRACT.md)는 In Review, [DF03~DF08](NABI_0.0.4_PLAN.md)은 Planned다.

- [목차](README.md), 루트 README, 아키텍처·명세·로드맵·출처 등록부·의사결정 원장·이 장부를 연결했다. [공통 문서 26개 필드](../contracts/silver/document_v2.md)와 [ADR 0017](adr/0017-document-contract.md)에 제안한 Silver v2 병행 경로는 미적용이다.
- `git status`, `git rev-parse`, `git diff --check`, `git ls-files`, `rg`와 Python 표준 라이브러리로 기준 소스·계약·테스트를 대조했다. 별도 실험의 보고서 두 개를 읽어 정상 파일 183개(캐시 2개 포함), 392,733건과 96개 구간을 확인했다. 한국어 적격 교집합은 미확인이다.
- 문서의 상대 링크·앵커, 합성 JSON과 기존 필드 순서의 세 해시를 검사했다. 로컬 Chrome에서 기존 Mermaid 확장으로 루트 README와 아키텍처의 흐름도 5개를 렌더링했다. SVG 검사에서 스타일 정의를 오류로 세던 조건을 바로잡고 실제 노드와 간선을 확인했다.
- 외부 원천 호출·실제 데이터 이행·Spark 및 GPU 실행·웹 기능 검증은 수행하지 않았다. T01~T15는 후속 계획이며 기존 P0 판정은 유지한다. 커밋·push 없이 검토용으로 남긴다. 다음 단계는 필드·키·소스별 이용 범위와 전환안 검토 후 DF03 착수 여부를 결정하는 것이다.

## 2026-12-12 KST · 0.0.3 최종 검토와 배포 인계

기준은 `main`의 `99f93bfa70107c07f5b530515d2ae23d1bd49cdb`, `origin/main`의 `8cdbe111deec3743f28fd7ecd44936c751437e53`과 기존 미커밋 R01b·실제 분석 변경이다. 일반 실제 처리에서 `policy-news`의 Bronze·최신 Silver·대기열·BGE-M3 공간·Topic Input을 대조했다. 고정 G01에 I01과 F01을 연결하는 S01 및 이전 프로필의 호환성을 확인했다. v2 singleton은 기존 Input을 참조하는 별도 게시다. [새 배포와 복구 절차](../infra/ops/RELEASE_0.0.3.md)

- 준비 상태만 성공한 GPU에서 실제 문서 토큰이 거부돼도 Runner가 작업을 시작할 수 있었다. 기존 HTTP 계약의 빈 배치로 문서 인증을 확인한 뒤에만 시작한다. 잘못된 자격 증명에서는 추론, 새 문서 상태 및 Runner 시도를 만들지 않는다. [전송 경계](../contracts/ai/embedding_v1.md)
- 과거 Spark 원천 로그 일부를 보관하지 않은 경우 수동 후속 Job이 정상 Silver 완료 증표를 재사용하지 못했다. 수동 작업도 동일 Bronze 지문의 성공 증표를 읽고 현재 체크포인트·Silver를 다시 대조한다. 손상된 Silver는 차단을 유지한다. 두 재현은 수정 전에 실패했다. [증표 대조](../jobs/operations_pipeline.py)
- Mac ARM64에서 `python -B -m pytest -q -rs -p no:cacheprovider --tb=short`로 Collector·Spark·운영 474개, Backend·분석 188개, AI 40개, 합계 **702개**가 통과했다. 기존 경고 4건, 실패·skip 0건이다. Vue `npm --prefix web test` 47개, 타입 검사, 기본·DEMO 정적 빌드, `bash infra/ops/check_compose.sh` 두 설정, HTTP 예제 15개, Event OpenAPI·합본 OpenAPI·생성 타입 동등성을 재검증했다. 기존 Chrome 96개는 이전 검증 증거다.
- `tests.real_preview_scenario` 및 `tests.operations_scenario`를 새 합성 경로에서 재실행했다. 실제 형식의 합성 기사 3건으로 v1 확정 Topic 1개, v2 Topic 3개, I01, F01 조회와 HTTP 200을 확인했다. F01 교환본과 검증 증거 유실 복구, 현재 S01 참조와 무변경 Job 8개 재사용을 확인했다. 분석표는 기존 한국은행 2020년 원본이며 프로파일 텍스트와 추론은 합성이다.
- 배포 문서의 읽기 전용 Spark 집계로 합성 최신 기사 3건과 대기열 3건이 모두 `policy-news`·`is_mock=false`임을 확인했다. 실제 Runner와 루프백 인코더의 시험에서 잘못된 문서 토큰은 시도와 추론 전에 차단됐고, 기존 변수명의 정상 토큰이 벡터 3건을 재사용했다. 상태 파일 한 건 유실 후 그 건만 추론했으며 Input은 3→2→3으로 갱신됐다. 무변경 완료 증표와 직전 활성 프로필도 확인했다.
- 제안 순서는 `fix(pipeline): run real analysis with configured source scope`, `feat(topics): publish and serve singleton topics`, `docs(ops): prepare the NABI 0.0.3 rollout`이다. Backend 이미지 포함 목록과 종단간 시나리오는 공통 부분과 v2 부분을 나눠 확인한다. 변경 파일·검증 로그는 로컬 `.data/final-release-review.8RG5mF/`에 있다. 보호 원본 83개, 사용자 파일 6개와 worktree 17개, S01 검토 변경분 3개를 대조했다. 작업은 미스테이징·미커밋 상태다. 운영 VM의 문서 분포·A5000·AMD64 이미지·배포·롤백은 미실행이며 기존 P0 판정을 유지한다.

## 2026-12-12 KST · 비공개 실제 분석의 소스 범위

기준은 기존 `main`의 `99f93bfa70107c07f5b530515d2ae23d1bd49cdb`, 미커밋 R01b와 아래 임베딩 복구 변경이다. 개발자는 원천의 이용 조건을 소스 선정 단계에서 관리하기로 결정했다. 수집 승인·인증·예산과 스키마, 최신 리비전, 모델 공간, 마운트 및 게시 계약을 유지한다. 일반 분석의 권리 파일, 문서·산업 임베딩의 권리 전송 가드와 저장 재검증, 정책 갱신 기반 재실행, `delivery_blocked_source_rights` 상태 표시를 제거했다. [결정](adr/0016-source-scoped-private-analysis.md)

- `scoring.sources`에 지정한 실제 소스를 처리한다. Silver·임베딩 경로와 벡터는 재사용하고 `workspace/source-scope-v1`에 새 Input·Candidate·Catalog·Gold·검색·Serving을 게시한다. 이전 게시물은 이전 정책을 적용해 읽는다. R01b에는 공통 Input 및 Silver 검증 경로만 연결했다. 단일 기사 Topic 생성 규칙과 v1 확정 Topic 조건은 유지한다. [운영 적용과 롤백](../infra/ops/README.md#실제-문서-임베딩-대기열-복구)
- Mac ARM64에서 `python -B -m pytest -q -rs -p no:cacheprovider --tb=short`로 Collector·Spark·운영 472개, API·분석 187개, AI 40개, 합계 **699개**가 통과했다. 실패·skip은 0건이고 Python의 기존 경고는 4건이다. 폐기된 AI 권리 가드·재검사 시험은 실제 전송의 출처·리비전·모델·벡터 검증과 재시도 시험으로 바꿨다. `npm --prefix web test` **47개**, 타입 검사와 기본·DEMO 정적 빌드, `bash infra/ops/check_compose.sh` 두 구성, 기존 Topic·Event HTTP를 확인했다.
- 권리 파일 없이 `tests.real_preview_scenario`에서 실제 형식의 합성 문서 3건을 루프백 모델로 저장했다. 단일 출처의 유사 문서 후보 1개, 통제된 기원 증거가 있을 때 v1 확정 Topic 1개·소속 3건, 별도 R01b Topic 3개·소속 3건을 확인했다. 등록된 2020년 전국 산업연관표 원본과 합성 산업 프로파일 33개를 사용했다. 산업 매핑 3건, FAISS 문서 검색 3건, S01 게시 후 HTTP 200과 다른 게시 참조의 409를 확인했다. `tests.operations_scenario`에서 무변경 Job 8개 재사용, F01 교환본·Parquet 검증 증거 유실 복구, 이전 정상 게시물 보존을 확인했다.
- 실제 Runner와 합성 GPU endpoint를 연결한 격리 실행에서 기존 벡터 3건을 추가 전송 없이 재사용했다. 상태 파일 한 건을 격리한 뒤 해당 문서 한 건만 모델로 전송했고 나머지 두 파일의 해시는 같았다. Topic Input은 3건에서 2건으로 줄었다가 3건으로 복구됐고 최종 재실행은 `verified_completion`이었다. 과거 차단 표식은 일반 대기열에서 재평가했으며 새 정책 파일을 만들지 않았다.
- Chrome 기본 96개 항목과 소스 범위의 상태·산업 그래프·의미 검색 화면을 별도로 확인했다. 이전 실제 프로필의 제목 표시 및 URL 비공개 범위도 유지했다. HTTP 예제 15개, 기존 Event OpenAPI, 최신 합본 OpenAPI와 Event·Topic 생성 타입의 일치를 확인했다. Backend 허용 목록으로 준비한 컨텍스트에서 PySpark 없이 구·신 프로필을 읽었다. 검증 자료는 `.data/source-scope.1or8n9tk/`에 있다. 운영 VM의 161건과 실제 A5000, 새 AMD64 이미지 빌드, 운영 재실행·전환은 미실행이다. 기존 P0·마일스톤 판정을 유지하며, 검토 대상은 미스테이징·미커밋 상태다.

## 2026-12-12 KST · 실제 문서 임베딩 대기열과 완료 증표

기존 `main`의 R01a 커밋 `99f93bfa70107c07f5b530515d2ae23d1bd49cdb`와 미커밋 R01b를 기준으로 작업했다. 개발자는 Embedding의 `already_final=161`, `blocked_source_rights=161`, `delivery_blocked_source_rights=0`과 Topic Input의 `documents=161`, v1 Catalog의 `pending=161`을 보고했다. 배포 이미지의 소스와 운영 원장을 독립적으로 대조하는 실행은 남아 있다.

- 기존 소스의 합성 재현에서 예전 Silver 차단 표식 3개와 완료 벡터 3개가 함께 집계되고 Topic Input에 3개가 포함됐다. 이전 완료 검사에는 상태 파일이 빠져도 통과하는 경계가 있었다. 새 Silver는 검증한 실제 리비전을 `pending`으로 기록하고, Driver는 예전 표식을 현재 리비전에서 재평가한다. 소켓 쓰기와 반환 벡터 저장의 현재 권리 검사를 적용하며 기존 모델·리비전 키, 출처와 저장 계약을 재사용한다. [AI 저장 계약](../contracts/ai/embedding_v1.md#silver-pending과-재처리)
- `jobs.embedding_pending --dry-run`에서 전송 없이 과거 표식, 현재 정책 차단, 신규 대상, 기존 완료와 종결 실패를 확인한다. Runner는 버전이 있는 실행 참조, 결과 집계와 실제 임베딩 상태 지문을 검증한다. `jobs/batch`의 기존 Event 투영은 실제 대기열 표식을 전송·검색 권한으로 사용하지 않는다. `/status`는 현재 정책, 임베딩 상태, Topic 할당 상태를 각각 표시한다. [실행과 롤백](../infra/ops/README.md#실제-문서-임베딩-대기열-복구)
- Mac ARM64에서 `python -B -m pytest -q -rs -p no:cacheprovider --tb=short`로 `collectors/tests tests` 470개, `api/tests analysis/tests` 187개, `ai/tests` 41개가 통과했다. 합계 **698개**, Python 기존 경고 4개, 실패·skip 0개다. 최종 변경의 Spark·Pending·완료 집중 회귀 26개와 Vue `npm --prefix web test` 47개가 통과했다. 타입 검사와 기본·DEMO 정적 빌드, `bash infra/ops/check_compose.sh`의 두 설정도 확인했다.
- `tests.real_preview_scenario`에서 합성 실제 기사 3건을 Spark와 루프백 AI로 저장하고 재실행에서 3건을 재사용했다. 통제된 근거로 확정 Topic 1개, 소속 3개, 문서 검색 3건과 HTTP 200을 확인했다. 근거 철회도 차단했다. 실제 `jobs.operations_runner`와 루프백 인코더를 연결한 별도 시험은 정책 부재로 3건 차단, 정책 반영 후 3건 생성, 상태 파일 한 건 격리 후 재사용 2건과 복구 1건, 미변경 완료 재사용을 확인했다. `tests.operations_scenario`는 GPU 미준비 중 분석 진행, 후보 1개, 무변경 Job 8개 재사용, 검색 증거 유실 복구를 확인했다. 등록된 2020년 전국 산업연관표와 합성 프로파일로 I01 및 F01·S01 실제 게시를 검증했다. 기존 Event Spark 검색 교환본도 재생성해 적격 리비전만 남는 것을 확인했다.
- Chrome 루프백 실제 응답 검사 86건을 수행했다. 실제 프로필 운영 화면 19건, 새 임베딩 상태 6건, Topic·Event 조회 50건, 기본 DEMO 차단 11건이다. HTTP 응답 예제 15개와 기존 Event OpenAPI, Event·Topic 생성 타입 일치를 확인했다. Mock/실제 격리 시험에서 권리 미확인 실제 문서 3건은 전송 0회, Mock 문서 5건은 합성 요청 한 배치로 저장 후 재사용했다. 자료는 로컬 `.data/embedding-reconcile.EiaVAY/`에 있다. AMD64 이미지 빌드·배포, A5000, 운영 원장과 실제 게시물 대조는 미실행이다. v1 Catalog의 조건, 기존 P0와 마일스톤 판정을 유지한다. 검토 대상은 미커밋이며 R01b 변경과 범위를 구분한다.

## 2026-12-11 KST · R01b 단일 기사 Topic

기준은 기존 `main`의 R01a 커밋 `99f93bfa70107c07f5b530515d2ae23d1bd49cdb`다. R01a는 개발자가 실제 운영 화면에서 기사 목록을 확인했다. 운영 게시물의 전체 페이지 순회와 Silver 리비전 대조는 미완료다. R01b 구현은 개발자 검토를 위해 미커밋 상태로 제공한다.

- 적격 Topic Input의 고정 리비전마다 Topic 하나를 생성하고 그 벡터를 Anchor와 Centroid에 사용한다. ID는 데이터셋·출처·기사 ID로 고정한다. v2 Catalog, 소속 집계와 정확한 Silver 표시 투영을 한 게시물로 확정한다. 기존 v1 Catalog·Candidate, R01a 및 Event 계약을 검증했다. [계약](../contracts/topics/catalog_v2.md)
- Mac ARM64에서 Python **694개**와 Vue **47개**, 타입 검사, 정적 빌드 및 두 Compose 설정 검사가 통과했다. 최종 회귀의 실패·skip은 0개이며 Python의 기존 경고는 4개다. 최초 R01b 집중 테스트는 구현 전 세 사례의 실패를 확인한 뒤 같은 테스트로 통과를 확인했다.
- Spark 단발 배치는 실제 프로필 형식의 합성 Input 3건을 재사용해 Topic 3개와 소속 3건을 게시했다. 전 Topic의 Anchor·Centroid를 원래 벡터와 비교했다. 재실행 시 논리·물리 ID가 같았고 `reused: true`였다. 로컬 HTTP로 목록·상세, 게시물 불일치 409, 같은 리비전의 R01a 기사 목록과 v1 확정 Topic을 확인했다. Chrome 검사 **11건**과 합성 화면 캡처는 로컬 `.data/r01b-validation.ByLHC4/`에 기록했다.
- 운영 검증에는 Spark·Backend·Web 이미지와 기존 실제 프로필이 필요하다. 개발자 단발 배치 이후 Web의 Catalog 버전 2를 선택한다. 운영 AMD64 이미지 실행과 실제 Topic·Silver 대조는 미실행이다. [운영 명령과 복귀 절차](../infra/ops/README.md#r01b-기사-기반-topic-확인)

## 2026-12-11 KST · R01a 수집 기사 탐색

기준 `8cdbe111deec3743f28fd7ecd44936c751437e53`에서 승인된 Markdown 21개를 `8c7be437deec58c53218c3c60e42bbdd9c83057c`로 확정했다. R01a는 기존 `main`에서 구현하고 `feat: add collected document explorer`로 기록한다.

- `GET /api/v1/topics/documents`와 `/pipeline/documents`를 연결했다. S01 문서 행과 `TopicPaging`, 현재 권리 최종 검증, Vue의 `useTopicView`와 기존 기사·페이지 컴포넌트를 재사용했다. Topic 소속과 독립적으로 출처·기사 ID·정확한 리비전·허용 제목과 링크를 조회한다. 화면은 게시물과 전체 건수를 표시하며, 페이지의 게시물이 바뀌면 첫 페이지로 돌아간다. [API 계약](../contracts/api/topic_v1.md#수집-기사-목록-r01a) · [화면 계약](../contracts/ui/topic_dashboard_v1.md)
- Mac ARM64 전체 Python **690개**, Vue **46개**가 통과했다. 실패·skip은 0개다. Python의 기존 경고는 4개다. `python -B -m pytest -q -rs -p no:cacheprovider --tb=short`에 `collectors/tests tests`, `api/tests analysis/tests`, `ai/tests`를 기존 런타임별로 전달했다. `npm --prefix web test`, `npm --prefix web run contracts`, `npm --prefix web run build`로 Vue, 타입 검사와 기본·DEMO 정적 빌드를 확인했다. 로컬 루프백에서 기사 목록 HTTP 예제를 추가하고 기존 14개 예제, Event OpenAPI와 생성 타입의 동등성을 확인했다.
- 실제 로컬 FastAPI·정적 프록시·Chrome에서 합성 기사 23건의 두 페이지를 검증했다. 신규 화면 18건 검사에는 제어 응답으로 확인한 409 재시작, 0건, 준비 실패와 잘못된 응답이 포함된다. 기존 합성 실제 프로필에서는 HTTP로 Topic 0개와 기사 3건을 확인하고 Chrome 4건 검사로 메뉴·기사 표시를 검증했다. 기본 빌드의 DEMO 차단 11건, 기존 Topic·Event HTTP 브라우저 50건 및 제어 브라우저 54건도 통과했다. 화면 캡처와 검사 결과는 로컬 `.data/r01a-validation.dahPHW/browser/`에 있다.
- 개발자가 실제 운영 웹의 `/pipeline/documents`에서 수집 기사 목록이 정상 표시되는 것을 확인했다. 실제 운영 게시물의 동일 세대에서 전체 페이지를 순회해 중복·누락과 총건수를 대조하는 검증, 표본의 출처·기사 ID·리비전·허용 제목·URL을 정확한 Silver 리비전과 대조하는 검증은 미완료다. [R01a 수용 계획](NABI_0.0.3_PLAN.md#r01a-작업-순서) · [운영 이미지와 기존 데이터 연결](../infra/ops/RELEASE_0.0.2.md)

## v0.0.3 개정 문서 최종 검토 반영과 로컬 작업 방식 변경

기준은 `8cdbe111deec3743f28fd7ecd44936c751437e53`이다. 독립 검토는 P0·P1을 발견하지 않았으며 P2 여섯 건과 P3 한 건을 기록했다. R01a의 기존 S01 읽기 범위·표시 권리 재사용, R02의 단일 기사·단일 출처 랭킹 및 최소 1시간 조회, R03의 I01/F01 독립 진행, 검증 자료 비밀값 보호와 용어 정정을 반영했다. 기존 18/24·P0 판정 및 v1 계약은 해당 이력과 계약으로 적용한다. [최종 Slice 계획](NABI_0.0.3_PLAN.md) · [계약 개정안](../contracts/nabi_0.0.3_evolution.md)

검토 대상은 기존 20개 개정 문서와 루트 규칙에 맞춘 Collector 하위 지침이다. 수정은 `docs/nabi-0.0.3-revision` worktree에서 준비하고 기존 `main` 디렉터리에 미커밋 문서로 제공한다. 이후 기본 작업은 기존 `main`에서 진행하고, 변경사항 검토·커밋·push·운영 배포를 별도 단계로 기록한다. [로컬 작업 규칙](../AGENTS.md#로컬-작업과-git)

## 2026-12-11 KST · NABI v0.0.3 방향과 개발 계획 개정

기준 `8cdbe111deec3743f28fd7ecd44936c751437e53`, 문서 작업 브랜치 `docs/nabi-0.0.3-revision`. 기존 18/24 통합 기록, 0.0.2 배포 지침 및 P0 판정을 인계했다. 개발자가 제공한 운영 관측을 기준 트리의 코드·계약·합성 검증 기록과 대조했다.

- 단일 기사 Topic 및 N:M 소속, 관계, 여러 시간 해상도의 관측·랭킹, Topic 중심 화면, Vertical Slice와 실제 화면 수용을 [D33~D38](DECISIONS.md#v003-개정-결정)에 기록했다. 0013~0015의 개정 방향 및 별도 계약 초안에 구현 전 승인 항목을 남겼다.
- R01의 실제 적격 기사 조회를 첫 연결로 제안한다. 같은 입출력의 singleton을 다음 Slice에서 확인하고, 소속·그래프·랭킹·산업·검색이 추가될 때 실데이터 조회와 평가 기능을 함께 수용한다. 기존 Candidate와 확정 Topic, Event 경로 및 실제 운영 상태는 기존 사례의 근거로 검토했다.
- [조사와 영향](NABI_0.0.3_REVISION.md) · [분석 설계](NABI_0.0.3_ANALYSIS_DESIGN.md) · [Vertical Slice 계획](NABI_0.0.3_PLAN.md) · [호환 계약 초안](../contracts/nabi_0.0.3_evolution.md)
- 로컬 Git diff와 검증 스크립트로 Markdown 20개, 로컬 링크·앵커 593개, 신규 Mermaid 2개의 선언·연결을 확인했다. 기존 기준의 JSON 계약·예제 8개를 파싱했다. 코드·테스트의 변경과 스테이징은 0건이다. 보호 목록 83개와 main 미추적 파일 6개의 해시, 기존 worktree 16개 및 S01 검토 문서 3개의 변경분을 다시 대조했다.
- 검증은 문서 구조 검사와 Git 대조다. 화면 렌더링, 애플리케이션 회귀 재실행 및 현장 품질 평가는 미실행이다.
- 현재 산출물은 검토할 미커밋 Markdown이다. 개발자 승인 후 문서 커밋과 R01a의 구현 착수를 별도로 판정한다.

## 2026-12-10 UTC · 0.0.2 실제 운영 홈과 시스템 상태

기준 `2c7677f4dd54601d14ca31767e3eda782c8334f7`, 작업 브랜치 `feat/nabi-0.0.2`. 구현 커밋은 `88bd2bc`다. 사용자가 보고한 운영 서버의 실제 Topic HTTP 200과 Event 미준비를 문제 조건으로 삼았다. 이번 수용 증거는 격리된 합성 프로필에서 얻었다.

| 검토 영역 | 상태와 조치 |
| --- | --- |
| 기존 완료 | 단일 출처 Candidate 배치·게시·조회, 기존 Confirmed 독립 기원, UID/GID 등록과 데이터 읽기 전용을 유지했다. Mock 홈과 격리 Real Preview의 흐름을 검증했다. |
| 부분 구현 | 실제 Topic API 선택과 검색 플래그는 있었지만 일반 실제 모드의 홈과 상태는 Event 기준이었다. `/`를 `/topics`로 연결하고 `/event-dashboard`를 남겼다. 확정 Topic과 후보를 구분하고 산업·검색에는 게시물 ID와 상태를 적용한다. |
| 추가 구현 | 상태 GET이 각 Job의 최신 결과와 마지막 성공을 구분한다. 수집 주기·Bronze 및 Silver 범위·Embedding·Catalog·후보·Gold·FAISS·양 Serving의 증거를 제공한다. 이전 GPU 확인과 현재 Job 기록을 별도로 표시한다. 누락·손상·다른 데이터셋의 레코드가 나머지 상태를 가리지 않는다. |
| 조회 경계 | 동일한 운영 JSON을 읽기 전용으로 연결한다. 고정 Job의 제한된 파일과 행 수가 고정된 게시 Manifest만 읽는다. 상태 조회에는 원천 API, Spark 또는 CUDA 작업이 필요하지 않다. 기존 콘텐츠 권리 검증과 P0 판정을 유지한다. |

### 실행 결과

- `python -B -m pytest -q -rs -p no:cacheprovider --tb=short collectors/tests tests analysis/tests ai/tests api/tests`로 Mac ARM64에서 **685개 통과**. 실패·skip 0개, 기존 경고 4개다. 신규 HTTP, 프록시 및 GPU 증거 테스트는 구현 전에 각각 경로 또는 증거 누락을 확인했다.
- `npm --prefix web run contracts`, `npm --prefix web test`, `npm --prefix web run build`, `bash infra/ops/check_compose.sh`를 통과했다. Vue **44개 통과**, 실패·skip 0개다. 합본 OpenAPI에 상태 GET만 추가했고 기존 Event 스냅샷과 생성 타입의 바이트 동등성을 확인했다.
- `python -B -m tests.real_preview_scenario "$SYNTHETIC_PREVIEW"`와 `python -B -m tests.operations_scenario "$SYNTHETIC_OPERATIONS" "$SYNTHETIC_PREVIEW"`에서 Spark·FAISS와 Backend를 사용했다. 분석 문서 3건, 후보 1개, 확정 Topic 0개, Event 미준비, Bronze/Silver 처리 입력 3건, 중복 0건, GPU 미확인, 무변경 Job 8개 재사용 및 F01 복구를 확인했다.
- `node web/scripts/topic-browser-smoke.mjs "$NABI_LOCAL_WEB_ORIGIN" "$NABI_BROWSER_RESULTS" operations`를 기본 정적 빌드와 합성 실제 프로필 두 개, 격리 미리보기, Mock에서 실행했다. Chrome 검사 **45개 통과**. 실제 운영 모드의 Topic·후보 및 상태를 확인하고 플랫폼에서 Event 상태 호출과 비활성 검색·산업 요청이 없는지 대조했다. 초기에 Chrome 검증 스크립트의 구문 및 요청 필터를 수정한 뒤 네 시나리오를 다시 통과했다. 표시 근거는 로컬 `.data/nabi-0.0.2-status.n663Uu/browser/`의 결과와 캡처에 있다.
- 로컬 Linux ARM64 Backend 이미지를 빌드했다. 네트워크 없는 컨테이너의 루프백에서 UID/GID `1000:1000`, PySpark 미설치, 상태 HTTP 200과 `no-store`, 읽기 전용 볼륨의 쓰기 거부를 확인했다. 기존 0.0.1 GPU 이미지와 모델 볼륨은 이 변경과 호환된다. 실제 AMD64 배포, 운영 원장 데이터의 수용, 실제 GPU 준비 응답은 배포 환경 검증으로 남는다.

[운영 API 계약](../contracts/api/operations_status_v1.md) · [현재 화면 계약](../contracts/ui/topic_dashboard_v1.md) · [운영 재현](REAL_PIPELINE_OPERATIONS.md#002-실제-운영-상태-확인) · [이미지와 교체](../infra/ops/RELEASE_0.0.2.md)

## 2026-12-10 UTC · NABI 0.0.2 Topic Candidate와 컨테이너 실행 사용자

작업 브랜치는 `feat/nabi-0.0.2`, 기준은 `e15dffb58e988db307509c934f679f9ace3bf742`다. 실행 사용자 수정 `58a6aea`와 후보 구현 `762b74f`를 분리했다. 기존 P0 수용 판정과 마일스톤 기록을 유지한다.

| 항목 | 결과 |
| --- | --- |
| 제공받은 0.0.1 운영 결과 | 정책뉴스 136건, Bronze JSONL 12개, Spark Silver 136건 15.115572초, 중복·격리 0건. A5000의 BGE-M3 CUDA 1,024차원 임베딩 136건 12.425345초와 벡터 136건 재사용. 단일 제공처의 Catalog는 Confirmed Topic 0개, Pending 136건이었다. 위 수치는 개발자의 기존 배포 보고다. 이번 작업에서 실제 원천과 GPU를 재실행하지 않았다. |
| 후보 설정 | 운영 관찰에서 9,180쌍의 코사인 범위는 0.1010~0.7678이었고 0.60에서 다중 문서 그룹 16개, 소속 문서 33건, 최대 3건이었다. 0.60은 초기 탐색 설정이다. 후보 설정을 Confirmed `discovery_min` 및 독립 기원 요건에서 분리했다. |
| 사용자 등록 | 네 데이터 이미지가 기본 `1000:1000`으로 `nabi` 사용자와 그룹을 빌드한다. 실행 시 설정·프로세스·NSS 정보를 먼저 대조한다. Linux ARM64에서 실제 이미지로 읽기 전용 루트와 /tmp, ID·NSS 조회, 입출력 권한, 잘못된 UID/GID·마운트·볼륨 ID 차단을 확인했다. Backend는 700/600 결과를 읽고 쓰기는 EROFS로 거부됐다. |
| ARM64 Spark | 임시 passwd/group 마운트 없이 Master와 Worker를 기동하고 Driver의 분산 Bronze → Silver 실행을 확인했다. 한 배치에서 현재 문서와 리비전 각각 2개, 합성 입력이 의도한 격리 5건을 검증했다. Java 사용자 이름은 `nabi`, 홈과 임시 디렉터리는 /tmp였다. |
| 대체 이미지 ID | Linux ARM64 Collector·Backend를 `24001:24002`로 빌드하고 실행했다. Collector의 UID 0 및 점유 GID 20 빌드를 거부했다. Backend 대체 ID의 별도 네트워크 차단 빌드는 의존성 캐시 키가 달라 실패했다. 기존 의존성 레이어를 재사용한 빌드와 런타임은 통과했다. |
| API·Web | Candidate는 별도 Spark Job, 게시물 및 조회 경로를 사용한다. 로컬 합성 실제 프로필에서 Confirmed 0개와 문서 3건의 후보 1개, 제목만 허용된 정책의 필드 제한, 권리 철회 시 차단, 변경 없는 Job 8개 재사용 및 F01 교환본 복구를 확인했다. 독립 검토에서 재현한 응답 도중의 권리 만료와 제목만 허용된 정책의 기사 누락을 수정하고 회귀했다. |
| 로컬 회귀 | Mac ARM64의 전체 pytest 678개 통과, 기존 경고 4개, 실패·skip 0개. UID 및 종료 집중 45개, 최종 후보·API 집중 18개가 통과했다. Vue 43개, 타입 검사, 정적 빌드, 두 Compose 설정 검사와 Event OpenAPI·생성 타입 바이트 동등성을 확인했다. |
| 브라우저·패키지 | Mac Chrome에서 실제 로컬 FastAPI와 정적 프록시를 통한 합성 후보 표시 8개, 기본 제품 빌드 DEMO 차단 9개가 통과했다. 권리 변경 화면은 제어 응답으로 확인했다. Linux ARM64에서 패키지 Backend가 PySpark 없이 후보 모듈을 열고 후보 미준비 503을 반환했다. 패키지 Web의 후보 route·GET 전달과 POST 차단을 확인했다. |
| 보존과 운영 범위 | 기존 원본 보호 목록 83개의 해시와 S01 검토 변경분을 대조했다. 기존 worktree 15개와 0.0.2 작업 트리를 함께 유지한다. 새 이미지의 실제 운영 AMD64 빌드·배포, 제공받은 136건의 후보 결과, 임계값 정확도는 별도 확인 범위다. |

로컬 재현은 `python -B -m pytest -q -rs -p no:cacheprovider --tb=short collectors/tests tests analysis/tests ai/tests api/tests`, `python -B -m tests.real_preview_scenario <새-합성-경로>`, `python -B -m tests.operations_scenario <새-실행-경로> <합성-경로>`, `npm --prefix web test`, `npm --prefix web run build`, `bash infra/ops/check_compose.sh`를 사용했다. Python 합성 실행에는 기존 Java 17, Spark 4.1.4, 로컬 2코어와 루프백을 사용했다. 브라우저 결과는 로컬 `.data/nabi-0.0.2-browser-validation/`에 있다. [실행 사용자와 Compose](../infra/ops/README.md) · [0.0.2 AMD64 빌드 및 교체](../infra/ops/RELEASE_0.0.2.md) · [Candidate 저장 계약](../contracts/topics/candidates_v1.md)

## 2026-12-06 UTC · Frontend 로컬 병합과 산업 그래프 개선

| 항목 | 실행 결과 |
|---|---|
| Git | `main`을 `2c6cf8f` → `92f9443`으로 fast-forward해 `bc03da2`와 `92f9443`을 반영했다. `fix/industry-graph-ux`의 기준은 `92f9443`이다. MVP 통합 검증은 같은 기준의 별도 `test/mvp-integration` 작업 트리에서 진행한다. |
| 병합 회귀 | Python 134개(Collector·Spark·산업·사건·Gold 75, AI·FAISS·Backend 59)와 기존 Vue 3개, Postman 저장 요청 5개·assertion 5개가 통과했다. FastAPI OpenTelemetry의 기존 사용 중단 예정 경고 1건이 있었다. Linux ARM64 Docker의 기존 Serving HTTP 직접 검증과 변경 전 Chrome 42개 검사도 통과했다. |
| 그래프 | 1·2홉 원형 배치, 공급·사용 필터, 중심 전환, 선택 및 간선 근거, 확대·이동·화면 맞춤, 전체 화면을 구현했다. 기존 Backend 계약과 Vue Flow를 재사용했다. 개별 금액과 부호, 원천 셀, 공급→사용 방향은 응답의 값을 유지했다. API 응답 한도와 화면에 표시하는 범위의 제외 개수를 따로 제공한다. |
| 개선 검증 | `npm test` 9개, `npm run build`, Linux ARM64 Docker 빌드·실행, 같은 Backend 응답을 사용한 Chrome 54개와 희소 합성 응답 9개 검사가 통과했다. 1920×1080, 1440×1000, 1280×800, 768×900, 390×844에서 대시보드 가로 넘침이 없었다. 산업 분석도 1440×1000·390×844에서 넘침이 없었다. |
| 디자인 및 근거 | 기존 시안의 네이비·주황색과 전체 화면 구성을 유지했다. 시안과 이전 구현의 노드 영역을 원형·방사형으로 바꾸고 대시보드는 최대 6개 직접 이웃만 표시한다. 동일 합성 사건/공식 거래 세대의 변경 전은 `.data/industry-graph-before.w5McWZ/industry-graph.png`, 변경 후는 `.data/industry-graph-gold.0X8fQ4/industry-graph.png`, 기본 1홉은 같은 폴더의 `industry-graph-1hop.png`다. 외곽·음수 거래 시나리오는 `.data/industry-graph-outer.LOsLxj/industry-graph-sparse-demo-2hop.png`에 합성으로 표시했다. |
| P0 영향 | P0-09의 합성 그래프 가독성과 접근성을 검증했다. P0-04의 공식 거래 근거 표시를 유지한다. 실제 사건·기준선·임베딩과 운영 AMD64 검증은 별도 수용 조건으로 남아 있다. |


## 2026-12-05 UTC · Backend 병합과 Vue 산업 대시보드

| 항목 | 실행 결과 |
|---|---|
| 병합 및 브랜치 | 작업 트리에서 제공된 PNG와 `handoff/`를 확인했다. 로컬 `main`을 `0ee3955`에서 `2c6cf8f`로 fast-forward해 승인된 `458f502`·`2c6cf8f`를 반영했다. `feat/frontend-dashboard` 기준은 `2c6cf8f`, 구현 커밋은 `bc03da2` (`feat(web): build incident intelligence dashboard`)다. |
| Backend 회귀 | 병합 직후 Collector·Spark Docker 75개, AI HTTP 24개, FAISS 17개, Backend HTTP 18개로 **134개 통과**. Postman 5요청·5검증 통과. Backend 재시작 후 `b47cfa7d…` 세대를 읽고, Mock AI 중지 시 `/events`, `/trends`, `/industries`, `/ready`는 200, 검색은 503인 것을 확인했다. |
| 개발 버전 | macOS ARM64 Node 22.20.0/npm 10.9.3, Vue 3.5.47, Vue Router 4.6.5, Vite 8.4.1와 Vue 플러그인 6.1.1, ECharts 6.1.0, Vue Flow 1.48.2, TypeScript 5.9.3와 vue-tsc 3.4.0. 사용자 승인 후 전용 설치와 lock 생성, `npm test` 3개 및 타입 검사·운영 번들이 통과했다. [선정·실행](../web/README.md) |
| 실제 화면 | 종합 대시보드, 사건 탐색·상세, 산업 관계 분석, 의미 검색, 데이터 출처·시스템 상태, 없는 경로의 화면을 구현했다. PNG 시안의 네이비·주황색, 216px 탐색 영역, 64px 헤더와 12열을 사용했다. 고유 수집 문서 수의 전역 합계와 순위의 점수 변화 값은 API에 없어 추정하지 않는다. 산업 의미 관련성과 실제 공급→사용 거래를 별도 표시한다. |
| Chrome 검증 | Linux ARM64 Docker 웹에서 실제 Backend·Mock AI로 **일반 검사 42건**이 통과했다. 런타임 예외와 가로 오버플로 없이 1920×1080, 1440×1000, 1280×800, 768×900, 390×844를 확인했다. 시계열·근거, 그래프 노드·간선 선택, 필터, 빈 검색, 존재하지 않는 사건·경로, 키보드 포커스 및 SPA 새로고침을 확인했다. 두 페이지 응답과 세대 변경은 브라우저 검증 탭에서 별도로 제어했다. |
| 웹 장애와 복구 | 실제 Compose Mock AI 중지 시 검색에 장애를 표시했고 일반 사건 조회는 계속됐다. Backend 중지 시 연결 오류를 표시했다. 프런트엔드 재시작 후 심층 링크와 분석 세대·차트가 복구됐다. 기본 운영 빌드는 연결된 Backend가 합성 세대만 제공할 때 실제 분석 없음 상태를 표시했다. |
| 스크린샷 | `.data/frontend-screenshots.wq1C9X/`에 PNG 15개와 `browser-normal.log`가 있다. `dashboard-1440x1000.png`, `event-detail.png`, `industry-graph.png`, `semantic-search.png`, `dashboard-390x844.png` 및 장애·재시작·운영 합성 차단 화면을 기록했다. |
| 운영 검증과 호출 예산 | 정책뉴스 승인 34회 중 20회 사용·14회 잔여와 추가 호출 중단을 유지한다. 실제 기준선과 `ApproveDate` 시간 의미, 임베딩 권리, 전용 A5000 BGE-M3, Windows VMware Linux AMD64 운영 검증이 남아 있다. 현행 화면 증거는 합성 사건과 기존 Mock AI, 한국은행 공식 거래표다. |
| 누적 시간 | 17:29 UTC부터 약 35분 작업했다. 이전 약 3시간 06분을 포함한 누계는 약 **3시간 41분**이다. |

### P0 현황

| ID | 상태 |
|---|---|
| P0-01 | 로컬 ARM64에서 Spark·Backend·Vue·Mock AI Compose 확인. 운영 VMware AMD64 검증 대기. |
| P0-02 | 정책뉴스 실수집 증거 보유. 추가 조회는 제공기관 설명 대기. |
| P0-03 | 합성 Bronze→Silver 증분 및 재시작 멱등성 확인. |
| P0-04 | 실제 공식 거래표의 경로·셀·금액을 화면까지 표시했다. 실제 기준선과 BGE-M3 산업 매핑 대기. |
| P0-05 | NABI 전용 A5000 추론과 실제 사건 분류·자료 권리 확인 대기. |
| P0-06 | 합성 시계열에서 점수·기준선·신뢰도·결측 표시 확인. 실제 트렌드 검증 대기. |
| P0-07 | 합성 FAISS 검색과 출처·문서·사건 근거 표시 확인. 실제 BGE-M3 질의 검증 대기. |
| P0-08 | 합성 Serving의 12개 사용자 API와 Vue HTTP 연결 확인. 실제 분석 데이터 연동 대기. |
| P0-09 | 주요 Vue 화면·그래프·검색·반응형·오류 상태의 합성 검증 완료. 승인된 실제 분석 세대 화면 검증 대기. |
| P0-10 | Linux ARM64의 브라우저·Backend·Mock AI 장애 및 재시작 복구 확인. 운영 종단간 복구 대기. |

다음은 `feat/frontend-dashboard`의 로컬 병합 검토와 전체 파이프라인 통합 검증이다. 실제 데이터와 배포 증거, 장비 재시작 복구를 기능 확대보다 우선한다. [Vue 코드로 보는 실행과 검증](../web/README.md)

## 2026-12-06 UTC · Mac ARM64에서 MVP 파이프라인 통합 검증

로컬 `main`은 `2c6cf8f` → `92f9443` fast-forward로 Frontend 두 커밋을 반영했다. 병합 후 Python 고유 회귀 134개, Vue 3개, Postman 5요청·5검증과 기존 Chrome 42개를 통과했다. 통합 작업의 기준 커밋은 `92f9443`, 브랜치는 `test/mvp-integration`이다. 정식 검증은 Linux ARM64 Docker 프로젝트 `nabi-mvp-qoptbe`에서 시행했고 전체 실행의 종료 코드는 0이다.

| 검증 | 실측과 판정 |
|---|---|
| 최초 및 증분 | Collector가 최초 2건과 다음 3건의 Bronze를 게시했다. 같은 수집 ID는 완료 기록을 사용했다. 반복 원천 1건과 리비전 변경 1건을 입력으로 주어 Silver 고유 문서가 **2→3**, 리비전 **2→4**, 계보 행 **2→5**가 됐다. 중복 원천은 계보에 남았고 조회 문서는 최신 리비전 한 개로 유지됐다. |
| 임베딩과 사건 | 실제 로컬 Mock HTTP에서 1,024차원 임베딩 2→4개를 처리했다. 완료된 키 네 개를 다음 실행에서 재사용했다. 시험용 장소와 주체는 Collector 원천의 합성 payload에서 추적했다. 최초 두 문서는 Batch가 사건으로 생성했고 다음 두 리비전은 해당 사건에 할당했다. 최초와 증분 이후 사건 ID는 `evt-ba5f1b53…`로 일치했다. |
| Gold 및 산업 | 기본 가중치에서 단일 출처의 다양성 정보가 부족해 종합 점수는 `null`이다. 트렌드 창의 관측·볼륨 값은 1→2건으로 계산됐다. 별도의 기존 두 출처 합성 HTTP 검증에서 종합 점수 54.283756을 확인했다. 산업 연결의 공식 증거는 2020년 생산자가격 BOK `A → C01`, `E7`, 38,265,702백만원이다. 사건 매핑 프로필은 같은 Mock HTTP로 만든 합성 대조 벡터다. |
| FAISS와 Serving | 동일 Mock 벡터는 FAISS에 하나의 벡터로 저장됐고 서로 다른 문서 근거 2→3건을 검색으로 조회했다. Silver·카탈로그·Gold·산업·FAISS·Serving 참조가 증분에서 각각 바뀌었고, 같은 입력의 Gold·FAISS·Serving은 이미 있는 세대를 재사용했다. Serving `54689a7e…` → `81af2c79…` 전환 전후 확인 당시의 API 데이터와 세대 헤더가 일치했다. |
| 브라우저 | 새 페이지 요청 없이 같은 사건 URL에서 근거 문서가 2→3개로 갱신됐다. Chrome 런타임 예외와 1440×1000 가로 넘침은 관찰되지 않았다. Backend 연결 중단 시 화면이 오류를 표시했고 전체 재시작 뒤 동일 세대의 심층 링크·시계열·근거가 복구됐다. |
| 격리와 재실행 | `bash infra/spark/verify_mvp.sh`에 기존 공식 XLSX의 절대 경로와 Chrome 주소를 전달했다. 첫 실행에서 확인된 설정별 Gold 경로와 `/sources` 배열 검증을 스크립트에 반영하고 새 격리 경로에서 끝까지 다시 검증했다. Linux ARM64 Docker 실행 중 1회 관측 메모리는 Master 254 MiB, Worker 872 MiB, Driver 133 MiB, Mock AI 35 MiB, Backend 61 MiB, Vue 22 MiB였다. 이 수치는 운영 최대 자원 기준으로 사용하지 않는다. |

**장애와 복구**. Collector 실패 시 게시 0건이었다. 200ms HTTP 제한을 넘긴 테스트 응답은 두 키가 재시도 상태에 남았고 다음 소비 실행이 복구했다. Silver 게시 후 체크포인트 commit이 없던 배치에서 Driver를 재시작하자 게시 세대를 재사용하고 commit을 완료했다(13초). Mock AI 중단 시 일반 사건 조회는 200, 의미 검색은 503이었다. 대기 두 건이 재호출로 완료됐다(22초). Gold와 FAISS 부분 쓰기, 이전 산업 세대를 참조한 Serving 게시를 거절했고 각 정상 세대를 유지했다. Backend 재시작은 7초, 전체 서비스 중지 후 기동과 Silver·API 대조는 21초였다. 전체 재시작의 API 증거 JSON은 증분 직후와 바이트 단위로 같았다. 시간은 Mac 수행 단계 기준이다.

증거 경로는 통합 작업 트리 `.data/mvp-e2e.QopTBe/`의 `one-lineage.log`, `two-lineage.log`, `restart-lineage.log`, `one-http.json`, `two-http.json`, `vue-generations.json`, `vue-initial.png`, `vue-incremental.png`, `backend-unavailable.png`, `restarted-detail.png`다. 표준 실행과 운영 VM에서 개발자가 수행할 명령은 배포 문서에 있다. [검증·운영 실행 가이드](../infra/README.md)

| P0 | 확인된 증거와 남은 조건 |
|---|---|
| 01 | ARM64 로컬 Compose 서비스 6개 기동. VMware Linux AMD64의 기동·health 확인이 남아 있다. |
| 02 | 기존 승인 정책뉴스 실수집과 Bronze 증거가 있다. 호출 20/34회, 14회 잔여이며 범위 확인 전 추가 호출이 중지되어 있다. |
| 03 | 같은 합성 Collector의 두 파일, Silver 두 배치, 체크포인트 및 재시작 처리를 확인했다. 운영 VM에서 별도 재현한다. |
| 04 | 합성 기준창과 공식 BOK 연결의 금액·단위·원본 셀을 확인했다. 정책뉴스의 실제 과거 기준선과 실제 산업 매핑이 남아 있다. |
| 05 | Mock HTTP 벡터 4개와 일치하는 사건 ID를 확인했다. 이후 개발자의 A5000 CUDA 연산은 확인됐고 NABI BGE-M3 로딩·실제 임베딩·사건 분류가 남아 있다. |
| 06 | 합성 점수 요소와 단일 출처의 `null`, 별도 두 출처 테스트의 종합 점수를 확인했다. 실제 기준선이 필요하다. |
| 07 | 정확 검색·최신 문서 근거 3건과 인덱스 복구를 확인했다. BGE-M3 실제 질의가 필요하다. |
| 08 | 동일 합성 Gold/FAISS·Serving·Backend 참조를 HTTP에서 대조했다. 권리를 확인한 실제 Gold 연동이 필요하다. |
| 09 | Vue 동일 페이지 자동 갱신, 시계열, 거래·문서 근거, 합성 표지와 장애 화면을 확인했다. 실제 분석 세대 표시가 필요하다. |
| 10 | ARM64에서 Collector·Spark·Pending·Gold·FAISS·Serving·Backend·Vue 복구를 검증했다. 실제 운영 VM 강제 재시작 후 같은 검증이 남아 있다. |

정책뉴스의 `ApproveDate` 의미와 시간대, 0건과 누락의 구분, 건수 불일치, 권리 확인이 남아 있다. `insufficient_baseline`과 `blocked_source_rights`를 유지한다. 현재까지 기록된 이전 누계 약 3시간 41분에 병합·그래프·통합 검증 세션 약 50분을 더해 약 **4시간 31분**이다. 다음 작업은 로컬 브랜치 병합 검토, 승인된 운영 파일 배포와 실제 장비에서의 증거 수집이다.

## 2026-12-05 UTC · FAISS·정책뉴스 진단 병합과 사용자 Backend

| 항목 | 실행 결과 |
|---|---|
| Git | `faa9d63`에서 `8137d1e`·`feae443`을 fast-forward했다. 정책뉴스 진단 `94ef3e3`은 이력을 보존한 병합 `0ee3955`로 반영했다. `feat/backend-api`의 기준은 `0ee3955`, 기능 커밋은 `458f502` (`feat(api): serve versioned analytics and semantic search`)다. |
| 전체 회귀 | 병합 직후 Docker 75·Mac AI 24·FAISS 17로 **고유 116개 통과**. 최종 Backend HTTP 18개를 포함해 고유 134개가 통과했다. Linux ARM64 Docker의 실제 HTTP와 Postman 저장 요청 5개·assertion 5개도 통과했다. 기존 FastAPI의 OpenTelemetry import에서 사용 중단 예정 경고 1건을 관찰했다. 자동 원격 텔레메트리는 비활성화했다. |
| 주요 복구 재현 | Silver Driver 재시작 이후 고유 문서 4·리비전 5·격리 5 및 ID 보존을 확인했다. Gold 부분 Parquet 쓰기 실패 후 정상 세대 유지, 산업 Gold 33노드·1,024간선·3,932경로와 동일 세대 재사용, FAISS 체크섬 손상·부분 게시 후 재구축을 검증했다. `.data/spark-standalone/verify-silver.i0wIa5/`, `.data/backend-gold.I7XNLe/`, `.data/backend-industry.NMWT2g/`에 실행 결과가 있다. |
| 실행 환경 | Backend 전용 CPython 3.12.16, FastAPI 0.165.1, Uvicorn 0.52.4, FAISS CPU 1.14.3, NumPy 2.5.2. 필수 전이 의존성은 잠금 목록에 있다. Mac과 Linux ARM64 이미지 `nabi-backend:0.1.0`에서 `pip check` 통과. Collector·Spark·AI 실행 환경은 독립적으로 유지했다. [실행 절차](../infra/backend/README.md) |
| Serving 세대 | Spark가 최신 Silver, 사건 카탈로그, 트렌드 Gold, 산업 Gold와 정확히 참조가 일치하는 FAISS 게시를 고정해 JSONL·manifest로 게시했다. `b47cfa7d…`의 합성 HTTP 증거에는 창 건수 1→2, 기준선 부족 시 `null`, 실제 BOK `A → C01`의 `E7`·38,265,702백만원과 그래프 제한, 검색의 `b/v2` 근거가 있다. 로더는 체크섬·세대·권리·그래프 연결을 검증한다. |
| 동시성·장애 | 새 세대가 활성화되는 동안 이미 시작한 검색 응답은 이전 세대·제목·세대 헤더를 유지했다. 부분 게시·세대 불일치·FAISS 권리 불일치·체크섬 손상을 거절하고 이전 정상 상태로 읽었다. Docker 재시작 후 같은 분석 세대를 사용했고, Mock AI 중지 때 사건·트렌드·산업·Ready는 200, 검색은 `semantic_embedding_unavailable` 503이었다. |
| API 및 실측 | 12개 경로의 OpenAPI, 공통 세대 헤더, 페이지네이션·정렬·필터와 오류, 프런트엔드용 실제 응답 예시를 기록했다. Linux ARM64 Docker 순차 각 40회 기준 일반 조회 p50/p95 **1.316/2.406ms**, Mock AI 포함 의미 검색 **2.672/3.888ms**다. `.data/backend-e2e.JExGeB/http-final/` 및 `postman-final.txt`에 원래 결과가 있다. [OpenAPI](../contracts/api/openapi.v1.json) · [응답 예시](../contracts/api/examples) |
| 실제 입력 대기 | 정책뉴스 실호출 원장은 4+16회로 그대로다. 승인 최대 34회 중 14회 잔여. 정책뉴스 `insufficient_baseline`·`blocked_source_rights`, 11월 24일 응답 불일치 미해결을 유지한다. RTX A5000 운영 서버 및 Linux AMD64 VM의 NABI 실제 운영 검증은 남아 있다. |
| 누적 시간 | 16:45 UTC부터 약 24분 계측했다. 이전 누계 약 2시간 42분을 포함해 약 **3시간 06분**이다. |

### P0 현황

| ID | 상태 |
|---|---|
| P0-01 | 로컬 Linux ARM64 Spark·Backend·Mock AI Compose 확인. 운영 AMD64 VM 검증 대기. |
| P0-02 | 정책뉴스 승인 실수집 증거 확보. 추가 호출은 제공기관 확인 대기. |
| P0-03 | 로컬 Silver 증분·재시작·입력 없는 재실행과 문서 ID 보존 확인. |
| P0-04 | 실측 거래표의 방향·근거를 Backend까지 연결했다. 실제 과거 기준선과 BGE-M3 산업 매핑 검증 대기. |
| P0-05 | NABI 전용 A5000 임베딩, 실제 사건 분류 및 자료 권리 확인 대기. |
| P0-06 | 합성 트렌드 점수와 결측·기준선 상태를 API에 제공했다. 실제 트렌드 산출 대기. |
| P0-07 | 합성 FAISS 검색의 세대·정확 순위·권리 필터·근거와 재구축을 확인했다. 실제 검색 검증 대기. |
| P0-08 | 합성 Gold·산업·FAISS를 사용자 API로 검증했다. 승인된 실제 분석 데이터 연동 대기. |
| P0-09 | Vue가 사용할 경로·OpenAPI·응답 예시를 마련했다. Vue 구현 대기. |
| P0-10 | Silver·Gold·FAISS·Backend의 로컬 복구와 장애 격리를 확인했다. 운영 환경 종단간 복구 대기. |

`feat/backend-api`의 로컬 병합을 검토한다. 다음은 `feat/frontend-dashboard`에서 승인된 Vue·ECharts·Vue Flow 의존성으로 사건 목록·시계열·산업 그래프·근거 검색을 연결하는 작업이다. [Backend 실행과 운영](../infra/backend/README.md)

## 2026-12-05 UTC · 정책뉴스·산업 매핑 병합과 FAISS 정확 검색

| 항목 | 검증 결과 |
|---|---|
| 승인 병합 | `main`의 `7317658`에서 정책뉴스 `82a0683`으로 fast-forward했다. 산업 매핑 `b9af75c`·`3b4db66`은 기존 이력을 보존해 `faa9d63`으로 병합했다. 진행 장부와 출처 등록부의 두 브랜치 기록을 확인했다. 후속 브랜치 두 개는 `faa9d63`에서 시작했다. |
| 전체 회귀 | 병합 직후 Linux ARM64 Docker 72개와 Mac AI 24개로 **고유 96개 통과**했다. Collector 모듈 수집 경로는 `PYTHONPATH=/workspace:/workspace/collectors`로 보정했다. 검색 전용 pytest **17개**, 정책뉴스 진단 신규 **3개**도 통과했다. 진단 변경을 포함한 Docker 회귀는 75개였다. 두 후속 브랜치까지 검증한 고유 pytest는 **116개**, 실패·skip은 최종 실행 기준 0건이다. |
| 게시·복구 | `.data/batch-gold-merged.6SeZEa/`에서 최근 창 1→2건, 기준선 1, 점수 54.283756, 같은 Gold 세대 재사용과 부분 쓰기 후 이전 세대 보존을 재현했다. `.data/spark-standalone/verify-silver.tdCZI9/`에서 Driver 재시작 후 Silver 배치 2개·문서 4개·리비전 5개·격리 5개를 확인했다. 입력이 없는 재실행에서도 건수와 ID가 일치했다. |
| 산업 Gold | `.data/industry-gold-merged.7io2CP/`에서 실제 한국은행 원본과 합성 사건의 노드 33개, 고유 간선 1,024개, 1~2홉 경로 3,932개, 음수 간선 9개를 재현했다. 원본 셀·백만원·공급→사용 방향, Gold·카탈로그 참조와 동일 분석 세대 재사용을 확인했다. 실제 BGE-M3 사건 매핑은 미검증이다. |
| 정책뉴스 현재 상태 | 승인 34회 중 20회 실행 및 14회 잔여. 11월 7~23일 응답, 원천 응답 0건 6일, 제1유형 고유 메타데이터 125건을 유지한다. 11월 24일 불일치의 선언·반환 건수는 미기록이다. 11월 25일~12월 4일은 미호출이며 이번 단계의 실제 추가 호출은 0회다. `insufficient_baseline`, `blocked_source_rights`를 유지한다. [원천 근거](SOURCE_REGISTRY.md#2026-12-05-utc--승인된-정책뉴스-과거-조회) |
| 정책뉴스 진단 | `fix/policy-news-audit`의 `94ef3e3`에서 요청 범위, HTTP 상태·응답 SHA-256, 선언·반환·제1유형·고유 건수, 신규 게시·기존 완료 수 및 실패 이유를 기록하게 했다. 합성 정책뉴스 테스트 19개를 통과했다. 기존 원장은 읽기 전용으로 확인했다. 제공기관 문의 초안은 해당 브랜치의 `docs/POLICY_NEWS_INQUIRY.md`에 있다. |
| FAISS 실행 환경 | `feat/faiss-index`의 `8137d1e`. CPython 3.12.16, FAISS CPU 1.14.3, NumPy 2.5.2, packaging 26.4. Mac ARM64 가상환경과 Linux ARM64 이미지 `nabi-search:1.14.3` 모두 `pip check`·import·검색 게시를 검증했다. AMD64 wheel을 확인했고 Windows VMware Linux AMD64 운영 실행은 남아 있다. |
| Spark→FAISS 통합 | `.data/search-e2e.e38SiM/`에서 최신 `a/v1`, `b/v2` 및 사건 한 건을 게시했다. 잘못된 모델·권리 차단 문서를 제외했다. 코사인 `1.0`, `0.8`과 원천 필터 결과 `b/v2`가 Mac·Linux ARM64에서 일치했고 동일 검색 세대 `fd53edc5…`를 생성했다. Mac에서 Linux 게시본을 로드했다. 손상 파일·부분 게시 실패·이전 정상 세대 복구는 단위 테스트로 확인했다. [검색 계약](../contracts/search/faiss_v1.md) |
| 실측 | Mac ARM64 단일 스레드, 1,024차원 float32, Top-10, 규모당 40질의. 1천·1만·10만 벡터의 p50은 0.084·0.544·5.397ms, p95는 0.089·0.592·6.410ms였다. 10만 벡터는 빌드 1.597초, 약 179질의/초, 프로세스 최대 RSS 약 1,702 MiB, 게시 파일 약 409 MiB였다. [전체 측정과 재현 명령](../infra/search/README.md#측정) |
| 누적 시간 | 16:12 UTC부터 약 25분 계측했다. 이전 약 2시간 17분을 포함한 누계는 약 **2시간 42분**이다. |

Spark가 준비한 최신 리비전의 벡터를 FAISS가 한 번에 게시한다. 메타데이터 필터를 후보 선택에 적용한 후 L2 정규화 벡터의 내적으로 순위를 매긴다. 동률 경계는 해당 점수의 후보를 모두 읽어 ID 순으로 확정한다. 의미 검색 호출은 승인된 내부 AI 계약을 사용하며, 임베딩 장애는 의미 검색의 `SemanticUnavailable`로 전달한다. 조회 API는 다음 작업에서 연결한다.

### 현재 P0

| ID | 상태 |
|---|---|
| P0-01 | 로컬 Linux ARM64 Spark·FAISS 실행 검증. Windows VMware Linux AMD64 운영 Compose 미검증. |
| P0-02 | 정책뉴스 실제 수집 근거 확보. 출처 조사 추가 호출은 응답 범위 확인 대기. |
| P0-03 | 로컬 Silver 증분·멱등 재실행·재시작 후 ID 보존 확인. |
| P0-04 | 실제 산업 거래표 연결과 합성 사건 매핑을 검증했다. 실제 기준선과 실제 사건 매핑 대기. |
| P0-05 | NABI 전용 A5000 임베딩·실제 사건 할당 및 출처 권리 확인 대기. |
| P0-06 | 합성 Gold 점수와 기준선·부분 게시 복구를 확인했다. 실제 트렌드 점수 검증 대기. |
| P0-07 | 합성 FAISS 정확 검색·근거·재구축·세대 일치 완료. 승인된 실제 자료의 질의 및 근거 검색 검증 대기. |
| P0-08 | 사용자용 FastAPI를 Gold·산업·검색에 연동할 단계다. |
| P0-09 | Vue에서 실제 사건과 산업 네트워크 표시 대기. |
| P0-10 | 로컬 Silver·Gold·FAISS 복구 확인. 운영 환경에서 재시작 종단간 검증 대기. |

`feat/faiss-index`와 `fix/policy-news-audit`는 로컬 병합 승인 대기다. 다음 브랜치는 `feat/backend-api`다. `/api/v1/`에서 사건 목록·시계열·점수 근거·산업 관계를 공통 분석 세대로 읽고, 의미 검색 상태는 내부 AI 장애와 독립적으로 노출하는 계약을 확정한다. [API 연동 준비](05_API_UI.md)

## 2026-12-05 UTC · Batch 병합, 정책뉴스 과거 조회, 사건·산업 분석

| 항목 | 검증 결과 |
|---|---|
| 로컬 Git | `main`을 `d9a88f3`에서 `7317658`로 fast-forward해 승인된 `f41335d`·`7317658`을 반영했다. 같은 `7317658`에서 `feat/policy-news-history`의 `82a0683`과 `feat/event-industry-mapping`의 `b9af75c`를 각각 작업했다. 원격은 `OZAM0415/navi`다. 두 후속 브랜치는 로컬 병합 승인 대기다. |
| 합친 회귀 | Linux ARM64 Docker의 Collector·Spark·산업·사건·Gold 58개와 Mac AI 24개로 **중복 없이 82개 통과**했다. 후속 산업 브랜치의 Docker 68개는 기존 58개와 신규 산업 10개이며, 정책뉴스 브랜치의 16개는 기존 12개와 신규 4개다. 세 브랜치의 결과에서 고유 pytest 사례는 96개다. 실패·skip 0건이다. |
| Gold 재현 | 합성 사건의 최근 두 창 고유 문서 수 1→2, 기준선 1, 종합 점수 54.283756을 확인했다. `.data/batch-gold.nJ932u/`에서 같은 세대 재사용과 부분 Parquet 쓰기 실패 후 이전 포인터 유지를 재현했다. 로컬 Standalone은 첫 시도의 Master healthcheck에서 중단됐고, 이후 Master·Worker 상태가 정상인 것을 확인한 뒤 다시 제출해 Executor 2개와 3개 Parquet의 `_SUCCESS`를 확인했다. Standalone 로그와 산출물은 `.data/spark-standalone/verify-gold-merge.xQWmr8/`에 있다. |
| 실제 정책뉴스 | 최초 조회 4회와 본 수집 16회를 사용했다. 11-24의 `totalCount`와 반환 레코드 수 불일치에서 중단했다. 11-07~23의 17일(원천 응답 0건 6일 포함)에서 제1유형 고유 ID 125건을 Bronze v1 파일 11개에 게시했다. 이전 두 표본과 겹친 ID는 0개다. 새 Silver 리비전 125개, 격리·중복 0개와 `blocked_source_rights` 125개를 네트워크 차단 Docker로 확인했다. 날짜별 수치·호출 원장·제공기관 질의는 `feat/policy-news-history`의 `docs/SOURCE_REGISTRY.md`에 있다. |
| 실제 기준선과 권리 | `ApproveDate` 원천 값은 초 단위이며 UTC offset이 없다. 공식 API의 정확한 게시 정의와 범위·완전성 증거가 없어 `insufficient_baseline`을 유지한다. 기존 실표본과 새 데이터의 임베딩은 제공기관의 고정 모델 추론·저장·분류·검색·표시 조건 확인을 기다린다. 모델 추가 학습은 MVP 범위 밖이다. |
| 산업 Gold | 추세 Gold와 정확히 해당 카탈로그를 고정했다. 합성 매핑으로 공식 상품분류 `A`·`C01`에 연결하고 한국은행 실측 원본으로 1~2홉 경로 3,932개, 간선 1,024개, 노드 33개를 게시했다. 모든 간선의 방향·백만원 단위·셀 및 음수 9건 보존을 확인했다. 같은 입력에서 분석 세대가 재사용됐다. [산업 Gold 계약](../contracts/industry/event_mapping_v1.md) · [재현](EVENT_INDUSTRY.md) |
| AI 운영 호스트 | 개발자 확인 기준 Ubuntu 24.04.5 LTS, x86_64/Xen, 8 vCPU, RAM 24GB, RTX A5000 24,564 MiB, Driver 595.91.07, Docker 29.9.2, Compose v5.6.1, Toolkit 1.20.1. 기존 GPU 컨테이너·LLM 사용 경험과 NABI 전용 BGE-M3 검증을 별개로 관리한다. [AI 배포 문서](../infra/ai/README.md) |
| 검색 준비 | `faiss-cpu==1.14.3`, `numpy==2.5.2`, CPython 3.12 후보의 Mac ARM64·Linux AMD64 wheel을 확인했다. `IndexFlatIP`, 영속 ID 매핑, Parquet 재구축, Gold 세대 연결과 검증 절차를 정리했다. 설치와 실행은 승인 대기다. [검색 설계](FAISS_PREPARATION.md) |
| 계측 시간 | 첫 작업 구간 약 27분, 일시 중단 뒤 재개 작업 약 8분을 더해 약 35분이다. 앞선 1시간 41분 32초를 포함한 누계는 약 **2시간 17분**이다. 중단 시간은 제외했다. |

### 재현과 학습

- 기존 Spark 이미지에서 `python -B -m pytest -q -rs -p no:cacheprovider collectors/tests tests`를 실행한다. [Gold 재현 스크립트](SPARK_BATCH.md)의 Docker 마운트에 `collectors/`를 더한다. AI는 Mac `.data/ai-dev/.venv/bin/python`에서 기존 Spark 환경의 `site-packages`를 `sys.path` 끝에 붙여 `pytest -q -rs -p no:cacheprovider ai/tests`를 실행했다. AI 환경의 의존성은 그대로 유지했다.
- [Gold 실습](SPARK_BATCH.md)의 `tests.spark_gold_scenario`와 [산업 실습](EVENT_INDUSTRY.md)의 `tests.spark_industry_scenario`가 게시·재실행·원본 셀 검증을 재현한다. Spark는 Gold와 카탈로그의 사건 ID가 일치하는지 확인한 뒤 사건을 공식 상품코드로 조인한다. 내적은 의미 관련성을, 공급 행에서 사용 열로 이어진 각 셀은 관측 거래를 설명한다. 관련성 점수는 기존 트렌드 점수 계산에 반영하지 않는다.
- 과거 정책뉴스의 호출 원장을 먼저 검토한다. 이력 조사 CLI는 실제 API를 호출한다. 본 수집의 중단 조건이 해소되기 전에는 기존 원장과 게시 결과 또는 합성 단위 테스트로 검증한다. 로컬 원장은 `.data/policy-news-history/2026-12-05/calls.jsonl`이다.

### 현재 P0

| ID | 상태 |
|---|---|
| P0-01 | Linux ARM64 로컬 Standalone 상태·실행 확인. Windows VMware Linux AMD64 운영 Compose 및 핵심 서비스 상태 미검증. |
| P0-02 | 승인된 정책뉴스 실수집 근거 확보. 기존 11건과 별도의 과거 파일 11개·메타데이터 125건을 확인했다. |
| P0-03 | 로컬 증분·재시작·체크포인트 확인. 이번 과거 표본의 Bronze→Silver 정제도 확인했다. |
| P0-04 | 실제 공식 표의 계보·방향·단위·1~2홉과 합성 사건 매핑을 확인했다. 실제 과거 기준선·실제 사건 매핑 미완료. |
| P0-05 | Mock HTTP·합성 사건 증거 유지. NABI 전용 A5000 추론, 실제 문서 벡터와 사건 할당 미검증. |
| P0-06 | 합성 Gold 트렌드 구성·기준선 처리·복구 확인. 실제 트렌드 점수 검증 대기. |
| P0-07 | FAISS 후보와 세대 설계 확인. 라이브러리 승인, 인덱스와 실제 근거 검색 대기. |
| P0-08 | Gold·인덱스 기반 조회 API 연동 대기. |
| P0-09 | Vue 대시보드·산업 그래프에서 실제 사건 표시 대기. |
| P0-10 | 로컬 입력·체크포인트·Gold 게시 복구 확인. 운영 재시작 종단간 검증 대기. |

다음 작업은 두 후속 브랜치의 병합 검토, 제공기관의 날짜·권리 확인, 개발자가 실행하는 NABI GPU 검증이다. `feat/faiss-index`는 산업 Gold 병합과 검색 전용 의존성 승인 후 시작한다.

## 2026-12-05 UTC · AI·사건 통합 및 Spark Batch Gold

| 항목 | 검증 결과 |
|---|---|
| 승인 병합 | `test/ai-http-verification`의 `495b017`을 먼저 fast-forward했다. 분기된 사건 브랜치 `1f4be2f`·`1b3c591`은 이력을 보존한 병합 `d9a88f3`로 반영했다. `feat/spark-batch`의 기준은 `d9a88f3`이고 기능 커밋은 `f41335d` (`feat(batch): score event trends and publish gold generations`)다. |
| 회귀와 기존 연동 | 병합 직후 기존 32·AI 24·사건 22로 **78개 통과**. 실제 Uvicorn과 Postman 로컬 HTTP 요청 4개도 통과했다. Spark Mock 임베딩 리비전 5개에 대응하는 고유 문서 4개는 문맥 근거 부족으로 재실행에서도 미분류였다. Batch 이후 최종 Spark·Collector·산업표·사건·Gold pytest는 **58개 통과**로, 기존 54개에 새 Gold 4개를 더한 결과다. |
| Gold 구현 | 확정 Silver 최신 리비전, 사건 카탈로그, 원천 완료 근거를 고정해 시간창·출처별 분산 집계를 계산했다. `event_time`, `published_at`, `collected_at`, `processed_at`을 구분하며, 관측 시각 분석에는 과거 기준선을 만들지 않는다. 가중치 40/25/15/10/10과 저표본 평활화, 결측 상태, 별도 신뢰도를 반영했다. [Gold 계약](../contracts/gold/trends_v1.md) |
| 점수 검증 | 합성 1→10의 원래 증가율은 500→700보다 크지만 후자가 종합 점수에서 앞섰다. 감소, 확인된 0·미확인 기준선, 불완전한 원천, 단일·복수 원천, 지속성, 가중치 변경을 검증했다. |
| Gold 게시 | Linux ARM64 Docker 통합에서 최신 두 창 문서 수 1→2, 기준선 1을 확인했다. 같은 입력은 같은 세대를 재사용했고 부분 Parquet 쓰기 실패 후 이전 세대가 유지됐다. `.data/batch-gold.L59GCA/`에 산출물·계획이 있다. 로컬 Standalone에서 Executor 2개를 등록해 세 Parquet의 완료를 확인했다. `.data/spark-standalone/verify-gold.auz0S1/`에 로그와 확정 세대가 있다. |
| 원천과 남은 증거 | 네트워크 차단 집계에서 실수집 11건의 사건 지역·발생 시각·게시 시각이 모두 비어 있고 권리 차단 11건이 유지됐다. 후보 사건 추출, 신규 4회 확인과 과거 28일 수집 예산을 조사했다. 실 API 신규 호출·새 출처 데이터 다운로드 및 실제 기준선·A5000은 미실행이다. [원천 조사](SOURCE_REGISTRY.md#2026-12-05-utc--사건-근거와-과거-구간-조사) |
| 계측 시간 | 12:51:15~13:08:21 UTC 기준 17분 06초. 앞선 계측을 합한 누계는 약 **1시간 41분 32초**다. |

`HashAggregate`는 사건·시간창·출처별 데이터를 합산한다. `Exchange`에서 같은 키의 레코드를 같은 파티션으로 이동시키고 `Window`에서 시간 순서에 맞춰 과거 기준선과 최근 지속성을 계산한다. 실행 재현과 운영에서 추가로 측정해야 할 지점은 [Spark Batch 실습](SPARK_BATCH.md)에 있다.

### Batch 이후 P0

| ID | 상태 |
|---|---|
| P0-01 | 로컬 Linux ARM64 Standalone 사용 확인. 운영 Windows VMware Linux AMD64·GPU 서비스 상태 대기. |
| P0-02 | 이전 단일 날짜 정책뉴스 실수집 11건 근거 유지. |
| P0-03 | 로컬 Silver 증분·재시작·체크포인트 증거 유지. |
| P0-04 | 산업연관표 구조·직접 관계·2홉 및 합성 Spark 기준선 확보. 실제 과거 기준선과 실제 사건·산업 연결 대기. |
| P0-05 | 합성 사건·Mock HTTP 검증. 실제 A5000 추론, 실제 문서 벡터·사건 ID 및 뉴스 이용 범위 대기. |
| P0-06 | 합성 데이터에서 정규화·저표본 보정·5요소·결측·버전·Gold 확인. 실제 트렌드 산출 근거 대기. |
| P0-07 · 08 · 09 | FAISS, 실제 조회 API, Vue UI 미구현. |
| P0-10 | 로컬 Collector·Silver·카탈로그 및 Gold 게시 실패 복구 확인. 운영 환경 종단간 복구 대기. |

`feat/spark-batch`의 로컬 병합과 실출처 추가 호출은 별도 승인 대상이다. 다음은 정책뉴스의 시각·권리와 과거 응답 범위 확인, 사건 주체·장소의 근거 규칙 검토, Gold의 산업·서빙 경로 연결이다.

## 2026-12-05 UTC · Spark Batch 병합과 정책뉴스 과거 조회

- 승인 커밋 `f41335d`·`7317658`을 로컬 `main`에 fast-forward했다. 국내 Collector·Spark·산업·사건·Gold **58개**, 별도의 AI **24개**로 중복 없이 **82개 통과**했다. 합성 Gold 1→2건, 동일 세대 재사용과 부분 쓰기 실패 전 세대 보존을 재현했다. 산출물은 `.data/batch-gold.nJ932u/`에 있다.
- `feat/policy-news-history`의 출발점은 `7317658`이다. 4회 사전 검증을 통과했고, 본 수집 16번째이자 전체 20번째 호출에서 11-24 전체 건수 불일치가 발생해 멈췄다. 11-07~23 정상 17일(공급자가 0건으로 반환한 6일 포함)의 제1유형 125건을 기존 Bronze v1으로 게시했다. [날짜별 응답과 권리 확인 항목](SOURCE_REGISTRY.md#2026-12-05-utc--승인된-정책뉴스-과거-조회)
- 외부 네트워크가 없는 Spark에서 새 Silver 리비전 125개, 중복·격리 0개 및 `blocked_source_rights` 125개를 확인했다. 결과는 `.data/policy-news-history/silver-audit.meFQwG/`에 있다. 정책뉴스 단위·이력 조사 테스트 16개가 통과했다(기존 12개, 신규 4개). 실시간 28일 관측 증거와 실제 게시·발생 시각을 확보할 때까지 `insufficient_baseline`이다. P0-04·06의 실데이터 조건과 P0-05의 권리·GPU 검증은 미완료다. 추가 호출에는 범위 불일치 원인의 확인이 필요하다.

## 2026-12-05 UTC · AI HTTP와 Dev 컨테이너 검증

| 항목 | 결과 |
|---|---|
| Git | 승인된 `69c2d22`, `6b0c915`를 로컬 `main`에 fast-forward했다. HTTP 검증과 준비 상태 수정은 `test/ai-http-verification`에 분리했다. 기존 회귀·산업표 **32개 통과**. |
| Mac 런타임 | `.data/ai-dev/.venv`의 Python 3.12.16에 FastAPI 0.165.1, Uvicorn 0.52.4, 필수 전이 의존성만 설치했다. `pip check` 통과. 기존 Pytest를 읽기 전용으로 사용했으며 Collector/Spark 환경의 패키지는 바뀌지 않았다. |
| 실제 HTTP | **24개 통과 · 0 skip**. 이전 Skip 경로를 포함해 준비 중 `/health` 200과 `/ready`·추론 요청 503, 준비 후 단일·배치, 계약 오류, 실제 소켓 타임아웃과 429, 재시도 시각, 중단 상태 복구 및 리비전별 멱등 저장을 확인했다. [실제 Uvicorn 테스트](../ai/tests/test_live_http.py) |
| Dev Docker | Mac의 Linux ARM64에서 `nabi-ai-dev:0.1.0` 이미지 실제 빌드·컨테이너 Healthy·재시작 후 단일/배치 재검증·`pip check` 통과. 검증 이미지 ID `sha256:e713db43a8ba27cb3692a5df643ee1753abddea39382c140ee48ed0b708c8430`. Postman 저장형 로컬 검증 4개 요청·4개 assertion 통과. |
| 운영 호스트 | 개발자 제공 Ubuntu 24.04.5 LTS x86_64, 4 vCPU, RAM 7.7 GiB, RTX A5000 24,564 MiB, Driver 595.91.07, 드라이버 CUDA 13.2, Docker 29.9.2, Compose 5.6.1, Toolkit 1.20.1. CUDA 12.8 하위 호환 조건을 확인했다. GPU 컨테이너 빌드·장치 접근·모델 준비·실제 추론은 아직 미검증이다. [공유할 배포 증거](../infra/ai/README.md#배포-후-공유할-증거) |

Mac/Dev에서 공통으로 확인한 전이 패키지는 annotated-doc 0.0.7, annotated-types 0.8.0, anyio 4.16.0, click 8.5.1, h11 0.16.0, idna 3.21, opentelemetry-api 1.46.1, pydantic 2.14.4, pydantic-core 2.50.5, starlette 1.10.0, typing-extensions 4.16.0, typing-inspection 0.4.5다. 모형 패키지와 가중치는 이 환경에 설치하지 않았다.

Mac에서는 `.data/ai-dev/.venv/bin/python -m pip check`로 충돌을 확인했다. pytest는 Spark의 기존 site-packages 경로를 임시로 `sys.path` 끝에 추가해 AI 전용 Python에서 실행했다. `docker compose --profile dev build ai-dev`, `up -d --no-build --wait ai-dev`, `restart ai-dev`와 로컬 Postman 컬렉션으로 컨테이너 증거를 재현할 수 있다. [Dev와 GPU 검증 명령](../infra/ai/README.md)

P0-05는 A5000의 실제 추론·문서 벡터·사건 분류 검증 대기 상태다. 정책뉴스 11개는 `blocked_source_rights`를 유지한다. 다음 작업은 기존 AI API 계약에서 독립적인 합성 사건 알고리즘 구현이다.

## 2026-12-05 UTC · Streaming 병합과 AI Dense 추론 개발

| 항목 | 확인 결과 |
|---|---|
| Git | 승인된 `043c295`를 `77e3321`의 로컬 `main`에 fast-forward했다. `feat/ai-inference` 기준은 `043c295`이며 AI 기능 커밋은 `69c2d22` (`feat(ai): add dense embeddings and durable pending delivery`)다. 원격 `OZAM0415/navi` 설정과 기존 이력을 보존했다. |
| 병합 회귀 | Linux ARM64 Docker에서 **32개 통과**. 기존 Collector 27·Spark 2 및 산업표 3개다. `bash infra/spark/verify_silver.sh`에서 합성 12건 중 고유 문서 4·리비전 5·중복 2·격리 5와 Driver 장애 후 재사용을 재현했다. 병합 직후 산출물은 `.data/spark-standalone/verify-silver.GYP1eV/`이고, AI 코드를 Driver에 마운트한 뒤 다시 수행한 결과는 `verify-silver.TCU5Fr/`에 있다. |
| 서비스 | BGE-M3 CLS Dense, 1,024차원, L2 정규화, 512토큰 상한, 명시적 CPU/CUDA/Mock 모드, 상태·배치 API를 구현했다. 요청 응답은 문서 리비전과 고정 모델·전처리 버전을 보존한다. 초기 본문·항목·동시성 제한과 재시도는 [API 계약](../contracts/ai/embedding_v1.md)에 있다. |
| Mac 테스트 | AI 핵심과 루프백 HTTP 테스트 **22개 통과 · 1개 skip**. 단일/배치, 문서 ID 매핑, 오류 입력, 영벡터와 비유한값, 서버 타임아웃과 실행 중 슬롯 보존, HTTP 429/연결 타임아웃, 재시도 및 중복 저장 방지 확인. FastAPI ASGI 경로 테스트는 웹 의존성 설치 승인 대기로 skip했다. |
| Spark 연동 | Linux ARM64 Docker의 Spark Driver에서 별도 HTTP 테스트 서비스에 합성 리비전 5개를 한 번 전송하고 결과 5개를 영속화했다. 다음 실행은 `already_final` 5개, 전체 HTTP 요청 1개다. 실제 정책뉴스 Pending 11개는 `blocked_source_rights` 그대로이며 실데이터 경로 요청은 0건이다. |
| 배포·의존성 | Mac 개발·Ubuntu A5000 운영·VM 데이터 처리 역할을 [ADR](adr/0003-ai-deployment-boundary.md)에 반영했다. Python 3.12.16, PyTorch 2.11.0+cu128, CUDA 12.8, Transformers 5.12.1, NumPy 2.5.2, Hugging Face Hub 1.5.0, FastAPI 0.165.1, Uvicorn 0.52.4와 BGE-M3 revision 고정이 후보 기준이다. `docker compose config --quiet` 통과. 신규 패키지 설치, 모델 다운로드, Mac 실제 CPU 추론과 Dev/GPU 이미지 빌드·실행은 미실행이다. Ubuntu 장비와 실제 A5000 검증은 개발자 작업이다. [배포·검증 가이드](../infra/ai/README.md) |
| 계측 시간 | 병합·초기 검증 11:40:00~11:40:59 UTC와 재개·최종 검증 11:43:03~11:59:26 UTC를 합해 17분 22초다. 직전 기록을 더한 계측 누계는 약 **1시간 12분 20초**다. 중지 구간과 미계측 시간은 제외했다. |

### Spark와 HTTP 재현

AI pytest는 Mac Python 3.12.16과 기존 pytest만 사용했다. 이를 위해 기존 가상환경의 의존성을 변경하지 않았다. 아래 통합 명령은 외부 네트워크를 연결하지 않은 기존 Spark 이미지에서 테스트 HTTP 서버와 실제 Spark 소비자를 실행한다.

```sh
.data/spark-dev/.venv/bin/python -B -m pytest -q -rs -p no:cacheprovider ai/tests
docker run --rm --network none --workdir /workspace \
  --env PYTHONPATH=/workspace \
  --env 'PYSPARK_SUBMIT_ARGS=--master local[2] --conf spark.ui.enabled=false --conf spark.sql.shuffle.partitions=2 pyspark-shell' \
  --mount "type=bind,source=$PWD/ai,target=/workspace/ai,readonly" \
  --mount "type=bind,source=$PWD/jobs,target=/workspace/jobs,readonly" \
  --mount "type=bind,source=$PWD/.data/spark-standalone/verify-silver.GYP1eV/silver,target=/fixtures/mock,readonly" \
  --mount "type=bind,source=$PWD/.data/spark-dev/verify-real-silver.y5xpqB/silver,target=/fixtures/real,readonly" \
  nabi-spark-dev:4.1.4 python -B -m ai.tests.spark_scenario /fixtures/mock /fixtures/real /tmp/nabi-embedding-state
```

토큰 입력에서 첫 CLS 표현을 얻고 길이를 1로 정규화한다. 같은 문서 리비전과 모델 버전에는 동일한 키를 생성한다. 배치에 대한 HTTP 응답이 유실되면 계산 자체는 반복될 수 있으며, 결과가 게시된 키는 다시 전송하지 않는다. 영속 상태는 Spark 체크포인트와 분리한다. [동작 원리와 재현 절차](../infra/ai/README.md#코드로-배우는-추론-흐름)

### 현행 P0와 후속 작업

| ID | 상태와 남은 증거 |
|---|---|
| P0-01 | Linux ARM64의 Spark Compose 확인. Ubuntu AI와 Windows VMware Linux AMD64 운영 검증 대기. |
| P0-02 | 승인된 실제 출처의 신규 Bronze 11건 증거 확보. |
| P0-03 | ARM64 운영 Silver 잡의 증분 처리와 재시작 확인. Windows VMware Linux AMD64 검증 대기. |
| P0-04 | 한국은행 2020년 33×33 표와 2홉 거래 조회 확인. 실제 과거 집계·사건과 산업 매핑 대기. |
| P0-05 | Mock 5건과 실제 Pending 11건 차단 확인. A5000 실제 처리, 문서 벡터, 사건 ID 및 정책뉴스 이용 범위 확인 대기. |
| P0-06 · 07 · 08 · 09 | 사건 점수, FAISS, 실제 조회 API 및 UI 미구현. |
| P0-10 | Collector·Silver 복구와 AI 소비자 재시도·멱등 상태 확인. 운영 VM과 GPU를 포함한 종단간 검증 대기. |

다음은 승인된 웹 의존성을 쓰는 Mac Dev 컨테이너 검증과 개발자가 수행하는 A5000 점검·배포다. 정책뉴스 임베딩 권리와 모델 검증 후, `feat/event-detection`에서 사건 할당과 Silver 임베딩 소비를 연결한다. 실제 과거 시각 근거를 확보하면 `feat/spark-batch`를 이어간다.

## 2026-12-05 UTC · 사건 할당과 카탈로그

| 항목 | 검증 결과 |
|---|---|
| Git | `main`에 승인된 AI 커밋 `69c2d22`·`6b0c915`를 fast-forward했다. `test/ai-http-verification`의 `495b017`에 모델 로딩 상태 수정·HTTP 검증·배포 증거를 분리했다. `feat/event-detection`은 승인된 `main`의 `6b0c915`에서 분기했으며 사건 기능 커밋은 `1f4be2f` (`feat(events): assign documents and publish catalog generations`)다. |
| AI 검증 요약 | Mac 전용 FastAPI 0.165.1·Uvicorn 0.52.4 설치 및 `pip check` 통과. AI 24개 통과, 기존 Skip 해소. Linux ARM64 Dev 이미지를 빌드해 컨테이너 기동·재시작 후 Mock 단일·배치를 확인했다. Postman 로컬 4개 assertion 통과. 운영 호스트의 RTX A5000 24,564 MiB와 Driver 595.91.07은 개발자 출력으로 확인했다. GPU 컨테이너가 CUDA 12.8로 실제 연산하는 증거는 대기 중이다. |
| 사건 알고리즘 | 명시적 공간·리비전을 검증하고 코사인, 장소·주체·시각에 근거해 기존 사건을 잠정 할당한다. 미분류의 신규 후보와 centroid 갱신은 Batch만 맡는다. 반복 관측, 최신 리비전, 현재·이전 정상 세대, 동시 실행 중 스냅샷 고정을 검증했다. [카탈로그 계약](../contracts/events/catalog_v1.md) |
| 합성 Fixture | 첫 Batch에서 사건 1개·할당 2개·미분류 1개, 다음 Batch에서 사건 2개·할당 4개·미분류 0개였다. 재실행에서 새 세대가 게시되지 않았고 기존 사건 ID를 유지했다. 임계값 0.8·0.85·24시간은 실험용이다. |
| Spark 통합 | Linux ARM64 Spark에서 실제 Mock Dev API로 합성 임베딩 리비전 5개를 생성했다. Streaming에 모두 게시하고 Batch는 고유 문서 4개를 미분류로 남겼다. Silver에 검증된 장소·주체 ID가 아직 없다. 재실행의 `already_seen`은 5개였고 카탈로그 세대가 유지됐다. 네트워크 차단 별도 검증에서 실제 정책뉴스 Pending 11개의 권리 차단을 다시 확인했다. |
| 회귀 | 기존 32개와 사건 22개가 Linux ARM64 Docker에서 **54개 통과**. 사건 22개는 Mac Python 3.12의 표준 라이브러리 경로와 기존 NumPy 2.5.5가 있는 Mac Python 3.14 환경에서 각각 통과했다. 분석용 신규 패키지 설치는 없다. |
| 계측 시간 | 12:32:30~12:44:36 UTC 기준 약 12분 06초. 직전 계측 기록을 포함한 누계는 약 **1시간 24분 26초**다. |

재현 명령은 [사건 Fixture 및 Spark 입력](EVENT_DETECTION.md)에 있다. 새 관측은 Streaming inbox에 불변 파일로 먼저 게시한다. Batch는 이전 카탈로그·최신 리비전·미분류 관측을 읽고 현재 포인터만 최종 단계에서 교체한다. 이 구조에서 포인터 교체 직전 장애와 재실행을 검증했다.

P0-02는 실제 수집 증거를 확보했다. P0-01·03·10은 로컬 Compose·Silver·사건 카탈로그 및 HTTP 복구 근거가 있고 운영 AMD64와 종단간 검증이 남았다. P0-04는 공식 산업표 검증을 끝냈으며 실제 과거 기준선과 사건·산업 연결은 대기다. P0-05는 합성 사건 ID와 Mock 연동을 확인했으며 A5000 실추론·실제 벡터·사건 분류와 권리 확인은 미완료다. P0-06·07·08·09는 미구현이다. 두 작업 브랜치는 별도 승인 뒤 통합한다. 다음 분석 브랜치는 신뢰할 수 있는 발생·게시 시각과 과거 표본이 확보된 후 시작하는 `feat/spark-batch`다.

## 2026-12-05 UTC · 통합 병합과 Bronze → Silver

| 항목 | 확인 결과 |
|---|---|
| 로컬 병합 | 승인 순서대로 Standalone `be0b6d1`을 fast-forward하고, 분기된 Collector `919373b`·`bfe3a74`는 병합 커밋 `da42f34`, 산업표 `e80ca87`은 `77e3321`로 반영했다. 순차 병합에 수동 충돌은 없었고 이 문서와 출처 등록부의 세 브랜치 기록을 확인했다. 현재 작업은 `feat/spark-streaming`, 기준은 `main`의 `77e3321`이다. |
| 통합 회귀 | `main` 병합 직후와 기능 브랜치에서 Linux ARM64 Docker로 기존 29개(Collector 27·Spark 2)와 산업표 3개를 실행해 각각 **32개 통과**를 확인했다. 실패·skip·미실행은 각각 0개다. 기존 Standalone 스모크도 Batch 2건과 Streaming 2→2→0건, 정상 Worker 및 Master UI를 다시 확인했다. |
| 운영 잡 | `jobs/streaming/bronze_to_silver.py`가 기존 Bronze v1을 읽고 문서·계보·격리·Pending Parquet 및 배치 지표를 게시한다. 60초 기본 트리거로 실행한 같은 Driver에서 첫 배치 후 두 번째 입력이 11:09:00 UTC에 처리됐다. 복구 검증은 AvailableNow로 실행했다. [Silver 계약](../contracts/silver/bronze_to_silver_v1.md) |
| 합성 증분 | Linux ARM64 Standalone 첫 배치는 입력 8, 신규 리비전 2, 중복 1, 격리 5였다. 두 번째 배치는 입력 4, 신규 리비전 3, 중복 1, 격리 0이었다. 서로 다른 파일의 동일 문서, 갱신한 문서, 오류를 정정해 새 파일로 게시한 문서를 각각 확인했다. 격리 이유는 잘못된 JSON·버전 타입·원천 ID 누락·데이터셋 혼용·UTC offset 누락이다. |
| 장애 복구 | 두 번째 Silver 배치가 게시된 뒤 Spark 커밋 기록 직전에 오류를 주입했다. 다른 Silver 출력에서 동일 체크포인트를 열면 거절됐다. Driver 재시작 후 원래 출력과 체크포인트의 조합에서는 `silver_batch_reused` 및 `commits/1` 생성을 확인했다. 신규 입력 없는 재실행에서도 고유 문서 ID 4개, Parquet 리비전 5개, Pending 5개를 유지했다. 배치와 검증 JSON은 `.data/spark-standalone/verify-silver.pQ8LeD/`에 있다. |
| 기존 실수집 표본 | Collector 검증 브랜치에서 새로 수집했던 정책뉴스 11건을 macOS ARM64 Spark에서 정제했다. Silver 고유 ID 11개, 중복·격리 0개, `blocked_source_rights` Pending 11개, 임베딩 0개였다. 이 실행은 저장된 Bronze 파일만 사용했다. 이전 checkout의 참고 11건과 신규 ID가 겹치지 않았고 Collector 동일 수집 ID 재실행이 확인됐다. 실수집의 근거와 조건은 [출처 등록부](SOURCE_REGISTRY.md#2026-12-05-utc--정책뉴스-개발계정-실표본)에 있다. |
| AI 준비 | 리비전별 Pending, 배치 요청·응답, 모델·전처리 버전, 멱등 키·재시도 규칙을 정의했다. 합성 시나리오에서 추론 서버 연결 없이 정제와 Pending 게시를 확인했다. 실제 GPU 호출, HTTP 장애 복귀, 임베딩·사건 ID는 미실행이다. [AI 계약 초안](../contracts/ai/embedding_v1.md) |
| 산업표·환경 | 전국 2020년 실측 생산자가격 통합대분류 33×33·1,089셀 변환 및 직접·최대 2홉 거래 조회를 통합했다. Spark/PySpark 4.1.4, OpenJDK 17.0.21.1, Spark Python 3.12.16, Collector Python 3.14.7을 사용한다. 실수집 파일의 정기 수집·시간 근거, 운영 Linux AMD64 및 종단간 복구는 후속이다. |
| 계측 시간 | 08:34:10~08:41:40 및 11:01:10~11:12:12 UTC의 착수·검증 구간은 약 **18분 32초**다. 직전 계측 36분 26초를 더하면 약 **54분 58초**다. 두 작업 사이의 대기와 미계측 이전 세션은 합산하지 않았다. |

### 재현 명령과 학습

```sh
git merge-base --is-ancestor be0b6d1 main
git merge-base --is-ancestor bfe3a74 main
git merge-base --is-ancestor e80ca87 main
docker compose -f infra/spark/compose.yaml config --quiet
bash infra/spark/verify_silver.sh
NABI_COLLECTOR_PYTHON=../bulnabang/collectors/.venv/bin/python bash infra/spark/verify_standalone.sh

docker run --rm --network none --workdir /workspace \
  --env PYTHONPATH=/workspace/collectors:/workspace \
  --mount "type=bind,source=$PWD/collectors,target=/workspace/collectors,readonly" \
  --mount "type=bind,source=$PWD/analysis,target=/workspace/analysis,readonly" \
  --mount "type=bind,source=$PWD/tests,target=/workspace/tests,readonly" \
  nabi-spark-dev:4.1.4 python -B -m pytest -q -rs -p no:cacheprovider collectors/tests tests
```

Bronze의 증분 발견은 Spark 파일 체크포인트에서 확인한다. 문서의 중복 여부는 배치 내 순위와 확정된 리비전의 Parquet 이력에서 판정한다. 확정 배치의 계보를 읽어 한 문서의 마지막 수집 관측을 복원한다. 외부 임베딩 API는 별도 소비자의 멱등 키와 영속 완료 상태를 사용하도록 설계했다. [코드와 재현 실습](../infra/spark/README.md#bronze--silver-운영-잡)

실수집 검증은 macOS Spark 가상환경에서 `python -B -m jobs.streaming.bronze_to_silver`를 `--bronze-root .data/collector-validation/policy-news/bronze/v1 --dataset real --available-now` 및 별도 `--silver-root`, `--checkpoint-root`로 실행했다. 최신 검증 출력은 `.data/spark-dev/verify-real-silver.y5xpqB/`에 있다. 같은 시각에 수집된 과거 문서를 입력으로 써도 실제 게시·발생 시각과 시간대를 확보하기 전에는 이 자료로 과거 기준선을 만들 수 없다.

### Silver 검증 당시 P0와 후속 작업

| ID | 상태와 남은 증거 |
|---|---|
| P0-01 | Linux ARM64 Compose의 Master·Worker·Driver 연결과 UI 확인. Windows VMware Linux AMD64에서 핵심 서비스 health 미검증. |
| P0-02 | 완료 증거 확보. 승인된 정책뉴스 실제 응답에서 신규 Bronze 11건 게시, 출처와 동일 수집 ID 재실행 기록 확인. |
| P0-03 | ARM64 Standalone 운영 잡의 60초 트리거 두 차례 증분, 문서 중복 제거, 영속 체크포인트 확인. 운영 AMD64 및 장시간 연속 가동 미검증. |
| P0-04 | 공식 산업표 변환과 최대 2홉 조회 완료. 실제 과거 기준선 및 사건·산업 매핑/Batch 연결 대기. |
| P0-05 | 권리 차단과 영속 Pending 확인. 정책뉴스 임베딩 허용 범위와 실제 A5000 추론·문서 벡터·사건 ID 대기. |
| P0-06 | 트렌드 점수·기준선 부족 표시 미구현. |
| P0-07 | FAISS와 검색 근거 조회 미구현. |
| P0-08 | 실데이터 FastAPI와 Gold 정합성 검증 미실행. |
| P0-09 | 사건·시계열·산업 그래프 대시보드 미구현. |
| P0-10 | Collector 복구와 ARM64 Silver의 게시·Spark 커밋 사이 장애 및 Driver 재시작 확인. 운영 VM 및 종단간 중복·누락 검증 대기. |

`feat/spark-streaming`은 검토 후 로컬 병합 승인을 받는다. 다음 작업 브랜치는 `feat/ai-inference`다. 승인된 모델·장비 접근·런타임에서 추론 API와 재시도 검증을 진행하고, 정책뉴스 임베딩은 이용 범위가 확인된 뒤 연동한다. 과거 데이터의 시각 근거가 확보되면 `feat/spark-batch` 기준선 개발을 진행한다.

## 2026-12-05 UTC · 로컬 Spark Standalone

| 항목 | 확인 결과 |
|---|---|
| 작업 기준 | `chore/spark-dev-environment`의 `35d5c83`을 로컬 `main`에 fast-forward했다. `feat/spark-standalone`은 이 커밋에서 분기했다. `feat/collector-validation`의 `919373b`는 별도 이력으로 유지했다. 공통 기반 `b8a2d6a`에서 읽기 전용으로 병합을 미리 계산한 결과 문서의 편집 구간은 겹치지 않았다. |
| 승인 버전 | Spark/PySpark 4.1.4, OpenJDK 17.0.21.1, Spark Python 3.12.16, Collector Python 3.14.7. macOS ARM64 로컬 검증과 Linux ARM64 Docker 검증을 완료했다. Windows VMware의 Linux AMD64 운영 환경은 미검증이다. |
| Compose 설정 | Master·Worker가 등록되고 Driver가 client 모드로 제출했다. 작업을 실행한 Executor는 `spark-worker`, Driver/Executor Python은 모두 3.12.16, 세션 시간대는 UTC였다. Worker가 2 cores·1 GiB를 광고하고 Executor 1 core·512 MiB, Driver 768 MiB를 사용한다. |
| 실측 | Batch 2건, 첫 Streaming 입력/출력 2/2건. 두 번째 파일 게시 및 컨테이너 재시작 후 입력 2건·누적 출력 4건. 같은 체크포인트로 다시 제출했을 때 입력 0건·출력 4건이었다. 두 수집 ID별 2건을 확인했고 커밋 기록이 호스트 볼륨에 남았다. 이 검증은 합성 Bronze에서 실행했다. |
| UI·로그 | 기존 포트 충돌을 피하고 Spark 서비스 이름으로 바인딩했다. Master UI `http://127.0.0.1:18088/`에서 ALIVE Worker를 확인했다. Worker와 Driver 포트는 호스트에 게시하지 않는다. 로그 및 검증 산출물은 `.data/spark-standalone/verify.UZhen4/`에 기록했다. |
| 회귀 | 승인된 Linux ARM64 이미지에서 **29 통과 · 0 실패 · 0 skip**을 재확인했다. 기존 Collector·Bronze v1 소스와 테스트는 유지했다. |
| 수용 상태 | P0-01은 로컬 Spark 서비스까지, P0-03과 P0-10은 로컬 파일 증분·체크포인트 재개까지 확인했다. 운영 VM, 실제 서비스의 Silver 쓰기와 문서 수준 멱등 처리는 후속이다. 정책뉴스 계정 확인 대기는 개발자가 전달한 개발계정 승인 정보로 해소됐고, 하루치 별도 실표본은 Collector 작업에 기록한다. 한국은행 전국 2020년 표의 확보와 산업 입력 정규화는 별도 작업으로 관리한다. |
| 시간 | 이번 지시 착수 07:50:17 UTC부터 Standalone 검증 및 회귀 재확인 08:15:20 UTC까지 **25분 03초** 경과했다. 이전 단계의 작업 시간은 일관되게 기록된 값이 없어 프로젝트 전체 누적과 구분한다. |

다시 실행할 명령과 Master·Worker·Driver·Executor의 역할은 [Spark 검증 문서](../infra/spark/README.md#compose-standalone-검증)에 정리했다. 다음 작업은 `feat/spark-streaming`에서 Bronze v1 → Silver 내부 매핑을 구현하는 것이다. 선행 브랜치인 `feat/spark-standalone`의 병합은 별도 승인 대상이다.

## 2026-12-05 UTC · Spark 로컬 환경과 저장소 기준

| 항목 | 확인 결과 |
|---|---|
| 로컬 병합 | `chore/dev-environment`의 `e1af63c`, `b8a2d6a`를 확인한 뒤 개발자 승인으로 로컬 `main`에 fast-forward했다. Spark 작업 브랜치는 `chore/spark-dev-environment`, 기준 커밋은 `b8a2d6a`이다. |
| 개발 기준과 origin | 현재 개발 기준은 `/Users/jmoh/Projects/navi`의 로컬 `main`이다. 현재 `origin`은 `github.com/OZAM0415/navi`이며 `main`은 `origin/main`을 추적한다. 로컬의 이전 작업 사본 `../bulnabang`은 `github.com/coffeewoouuu/navi`를 참조한다. 양쪽에 공통 커밋 `e8b01ba`가 있고, 로컬에 저장된 원격 추적 참조의 마지막 확인값도 같다. GitHub 상의 fork 메타데이터는 조회하지 않았다. |
| 향후 Push | 현재 `origin`의 설정에 별도 push URL이 없다. 별도 Push 승인을 받은 뒤 사용할 현재 설정상 대상은 `OZAM0415/navi`다. 원격 설정 변경, Push 및 PR 생성은 수행하지 않았다. |
| 런타임 | macOS ARM64 전용 경로에 CPython 3.12.16, OpenJDK Temurin 17.0.21.1+2, PySpark/Spark 4.1.4 및 Py4J 0.10.9.9를 설치했다. pytest 9.2.0과 함께 설치된 7개 패키지 버전을 [요구사항 파일](../infra/spark/requirements-dev.txt)에 기록했다. 기존 Collector Python 3.14.7과 시스템 기본 설정은 유지했다. |
| 기존 Collector 회귀 | 이전 Python 3.14.7 환경에서 Collector 27개 통과, Spark 2개 skip. 새 환경의 전체 실행에서도 Collector 27개가 통과했다. |
| Spark 재검증 | 첫 실행은 샌드박스의 루프백 바인딩 제한으로 Py4J 초기화에서 2건 오류가 발생했다. 동일 런타임으로 허용된 재실행에서 Batch 및 Structured Streaming 2개가 통과했다. 최종 전체 결과는 **29 통과 · 0 실패 · 0 skip · 0 미실행**이다. |
| 별도 JVM 확인 | Spark 4.1.4, Java 17.0.21.1, ARM64, 세션 UTC를 출력했다. 테스트용 쿼리를 중지한 뒤 활성 쿼리 0개, SparkContext 종료, stdin을 닫은 Java 게이트웨이의 종료 코드 0을 확인했다. |
| Linux Docker | 로컬 Docker에서 Linux ARM64 이미지 `nabi-spark-dev:4.1.4`를 구성했다. Python 3.12.16, Debian OpenJDK 17.0.21.1, PySpark 4.1.4로 네트워크를 차단한 일회용 컨테이너에서 Spark 테스트 2개가 통과했다. Linux AMD64와 운영 VM은 미실행이다. |

[설치·재현 명령](../infra/spark/README.md)은 Spark 실행에 필요한 환경 변수만 적용한다. Python 드라이버는 Py4J로 JVM에 연결하고, 파일 기반 Streaming 테스트는 두 번째 Bronze 게시 뒤 두 수집 ID의 행 수를 검증한다. 테스트 fixture는 `query.stop()`과 `session.stop()`을 호출한다.

P0-03의 로컬 Batch·Streaming 읽기와 증분 확인이 진전됐다. 운영 VM의 Standalone, 영속 sink와 재시작 검증이 남아 있으므로 P0-01·03·10 상태는 부분 구현 또는 미검증으로 유지한다. 다음 운영 브랜치 후보는 `feat/spark-standalone`이다.

## 2026-12-05 UTC · 개발 환경 확인과 Collector 회귀 검증

| 항목 | 확인한 상태 |
|---|---|
| 브랜치 | 개발자 승인 후 `docs/handoff-integration`의 `89afd35`, `6537f4d`를 로컬 `main`에 fast-forward로 반영했다. 현재 작업은 `chore/dev-environment`, 기준 커밋 `6537f4d`이다. |
| 현재와 이전 작업 사본 | 현재 루트는 `/Users/jmoh/Projects/navi`이며 reflog에 2026-12-05 15:34 KST clone 기록이 있다. 이전 사본은 형제 디렉터리 `../bulnabang`의 `feat/collector-policy-news`(`65b916b`)다. 두 저장소에 원래 main 커밋 `e8b01ba`가 존재한다. 설정된 origin은 호스트는 같고 저장소 경로는 다르다. |
| 환경과 비밀 관리 | 이전 `collectors/.venv`의 ARM64 Python 3.14.7, pip 26.2.1, pytest 9.2.0을 확인했다. 원래 경로의 인터프리터로 현재 코드를 테스트했다. 이전 Collector의 권한 `600`인 `.env`에 필요한 두 변수명이 있다. 현재 사본에는 `.env`가 없으며 키 설정·복사는 수행하지 않았다. 템플릿과 루트 Git 제외 규칙을 추가했다. |
| 기존 실데이터 | 이전 사본의 `collectors/.data/policy-news-live/bronze/v1/source=policy-news/ingest_date=2026-12-04/policy-news-2026-12-03.jsonl`에 Bronze v1 정책뉴스 11건이 있고 원천 ID 11개가 고유하다. 완료 기록의 건수와 파티션이 일치한다. 11건의 payload에 제1유형 표시가 있으며 본문·편집자 필드는 없었다. 이전 파일을 읽기 전용으로 확인했다. |
| 원천 시각 | 기존 11건에 `ApproveDate`가 있었고 문자열에 UTC offset 표기는 없었다. 발생·게시 시각은 모두 `null`이었다. 공식 시간대와 발생·게시 시각과의 관계는 미검증이며 과거 기준선 산출에 적용하지 않았다. |
| 테스트 | **27 통과 · 0 실패 · 2 skip · 0 미실행**. 두 Spark 테스트는 이전 가상환경에 PySpark가 없어 skip됐다. 독립 Mock 실행에서 Bronze v1 2건과 완료 기록을 확인했고 동일 ID 재호출은 `already_completed`를 반환했다. 파일 개수, SHA-256, 수정 시각이 일치했다. |
| Spark | 로컬 Java 검색에서 런타임을 찾지 못했고 이전 환경에 PySpark와 Py4J가 없다. 로컬 Docker의 Spark 이미지 조회에서도 후보를 찾지 못했다. 후보 검토 결과는 [런타임 기준](06_ROADMAP.md#spark-런타임-기준)에 연결했다. |
| 권리·산업표 | 공개 문서의 정책뉴스 제1유형·출처 표기를 확인했다. 계정별 현재 승인·쿼터, 제목 임베딩과 실제 API 응답은 미검증이다. 한국은행 2020년 표의 게시물과 공식 이용 지침을 확인했다. 보도자료 XLSX의 적용 조건과 파일 내부는 [출처 등록부](SOURCE_REGISTRY.md)에 남겼다. |

### 재현한 명령과 동작 원리

```sh
# 현재 checkout의 collectors/에서 실행
env -u NABI_POLICY_NEWS_END_POINT -u NABI_POLICY_NEWS_SERVICE_KEY \
  -u NABI_DATA_DIR -u PYTEST_ADDOPTS -u PYTEST_PLUGINS -u PYTHONPATH \
  PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  ../../bulnabang/collectors/.venv/bin/python -B -m pytest -q -rs -p no:cacheprovider tests
```

작업 사본과 인터프리터의 경로를 분리하면 Python은 현재 작업 디렉터리의 Collector 코드를 불러오고, pytest는 기존 가상환경에서 재사용한다. 회귀 테스트에서 쓰기 실패 시 staging 밖에 부분 파일이 생기지 않는지, Bronze 게시 후 완료 기록 쓰기 실패와 UTC 날짜 변경 시 기존 파일로 완료 기록을 복구하는지 확인했다. 독립 Mock 검증은 임시 데이터 경로에서 `python3 -B -m nabi_collector --source mock --collection-id dev-env-check --data-dir <임시 경로>`를 같은 ID로 두 번 실행했다.

Git 확인은 `git switch main`, `git merge --ff-only docs/handoff-integration`, `git switch -c chore/dev-environment`, `git status`, `git reflog`, `git check-ignore`, `git diff --check`를 사용했다. Compose 검증, Spark JVM 실행, 실 API 재호출과 파일 다운로드는 수행하지 않았다.

### P0 현황과 다음 작업

| P0 | 이번 확인 이후 상태 |
|---|---|
| P0-01 | VM Compose 미구현 · 미검증 |
| P0-02 | 기존 정책뉴스 실수집 파일·완료 기록 확인 · 현재 운영용 재수집과 권리 확인 대기 |
| P0-03 | 기존 Spark 테스트 2개 skip · 증분 파이프라인 미구현 |
| P0-04 | 후보 표와 구조 안내 확인 · 실제 과거 기준선과 공식 표 매핑 미구현 |
| P0-05 | A5000 임베딩·분류 미구현 · 장비 미검증 |
| P0-06 | 사건 점수 미구현 |
| P0-07 | FAISS 미구현 |
| P0-08 | 실데이터 API 미구현 |
| P0-09 | Vue 대시보드 미구현 |
| P0-10 | Collector 게시 후 복구 테스트 통과 · Spark/VM 재시작 미검증 |

`chore/dev-environment`의 검증 및 병합 승인 이후 `feat/collector-validation`에서 정책뉴스 활용 상태와 실제 표본을 확인한다. 별도 승인된 Spark 런타임에서 읽기 테스트 2개를 재현하고 `feat/spark-standalone`으로 운영 구성을 검증한다. 운영 설정 변경은 별도 승인 대상이다.

## 2026-12-05 UTC · Collector 및 산업표 검증

| 항목 | 확인 결과 |
|---|---|
| 브랜치 | `feat/collector-validation`, 기준 `b8a2d6a`. 로컬 Spark 구성 브랜치의 변경에 의존하지 않는다. |
| 정책뉴스 회귀 | 이전 Python 3.14.7 환경에서 현재 코드의 `tests/test_policy_news.py`를 단독 실행했다. **12 통과 · 0 실패 · 0 skip**. 합성 XML 및 모의 HTTP 검증이다. |
| 정책뉴스 실표본 | 기존 11건의 참조 위치와 신규 검증 경로를 분리했다. 포털 공개 조건을 확인했고 작업 브라우저에서 현재 계정의 승인 상태·쿼터는 확인하지 못했다. 실 API 호출, 새 Bronze 생성 및 Postman 실응답 검증은 미실행이다. 필드 의미·시간대·임베딩·보존 범위와 실제 과거 표본은 대기 상태다. |
| 산업표 원본 | 이용지침을 확인한 KOSIS 전국 2020년 실측표에서 생산자가격 통합대분류 XLSX를 확보했다. 별도로 내려받은 지역표는 문서와 코드 헤더의 지역 차원으로 구분했다. 전국표의 시트 12개, 33개 상품분류, 백만원 단위, 행→열 방향과 직접 셀 예제를 확인했다. 신규 XLSX 라이브러리는 설치하지 않았다. [출처와 구조](SOURCE_REGISTRY.md) |
| P0 | P0-02의 현재 계정·신규 Bronze 증거가 남아 있다. P0-04는 공식 표를 확보했고 실제 과거 기준선 및 사건-산업 연결·Batch 결과가 남아 있다. |

정책뉴스 테스트는 `collectors/`에서 기존 가상환경의 `python -B -m pytest -q -rs -p no:cacheprovider tests/test_policy_news.py`로 재현한다. 산업표의 XLSX 패키지는 표준 ZIP으로 열고 `xl/workbook.xml`에서 시트 이름, `xl/worksheets/sheet1.xml`에서 셀과 공유 문자열 참조를 읽어 좌표를 대조했다. 원본 파일은 Git 제외 경로에 보관한다.

### 정책뉴스 실수집 후속 · 2026-12-05 UTC

`feat/collector-validation`의 기존 `919373b`를 보존하고 후속 기록을 추가했다. 개발자가 REST 자동승인 개발계정, 활용신청 승인 및 기간 2026-12-04~2028-12-04를 확인했다. Collector로 2026-12-04의 실응답을 한 차례 조회해 별도 Bronze v1 경로에 공공누리 제1유형 메타데이터 11건을 게시했다. 이전 표본과 원천 ID 중복은 0개이며, 같은 수집 ID 재실행에서 기존 파일을 재사용했다.

**P0-02의 승인된 실출처·새 Bronze 증거를 확보했다.** `ApproveDate` 11건에 UTC offset 표시가 없어 게시·발생 시각 및 기준선에 사용하지 않았다. 임베딩 범위와 정기 수집의 실제 주기 검증은 남았다. [출처·경로·해시와 재실행 기록](SOURCE_REGISTRY.md#2026-12-05-utc--정책뉴스-개발계정-실표본)

승인된 환경 활성화 후 `collectors/`에서 같은 경로·ID로 `python -B -m nabi_collector --source policy-news --date 2026-12-04 --collection-id policy-news-2026-12-04-approval-validation --data-dir ../.data/collector-validation/policy-news`를 실행하면 완료 기록을 재확인할 수 있다. 검증에서는 기존 권한 600 설정에서 환경 변수를 안전하게 주입했다. 실제 키·응답 원문은 로그나 Git에 남기지 않았다.

## 2026-12-05 UTC · 인계 통합

| 항목 | 확인한 상태 |
|---|---|
| 승인 | D01~D32 활성화, Bronze v1 호환, `/api/v1/`, 30시간·P0 10개, 정책뉴스 최초 실출처 검증 및 한국은행 2020년 실측표 후보. 실제 출처 권리·설정·신규 의존성 및 세부 계약은 검증과 승인 범위에 따른다. |
| 작업 | `docs/handoff-integration`, 기준 `e8b01baeb31d6c401455b7d1cb462a8298a791de`. 루트 문서·하위 개발 규칙, 결정 원장, 출처 등록부, ADR 0002를 통합했다. `handoff/` 원본과 기존 ADR 0001·GDELT 조사 기록은 보존했다. |
| Git | 저장소 루트 `/Users/jmoh/Projects/navi`. 작업 시작 시 main은 로컬 `origin/main`과 같은 커밋이고 `handoff/`는 기존 미추적 항목이었다. 통합 브랜치에서 문서만 변경했다. |
| 환경 | 조사 당시 Mac ARM64, Python 3.14.7, Node 22.20.0, Docker CLI 28.4.0, Compose 2.39.4. 확인한 Java 경로에 런타임이 없었고 VM·VPN·GPU 및 Docker 데몬은 미검증이다. |
| 이전 환경 | 개발자가 이전 조사에서 정책뉴스 실데이터 11건과 Collector 가상환경이 확인됐다고 전달했다. 현재 checkout에서는 `collectors/.venv`, `collectors/.env`, `collectors/.data`가 발견되지 않았다. 다른 checkout/clone인지, 이전 데이터와 환경을 재사용할 수 있는지는 병합 후 확인한다. |
| Git 제외 규칙 | `collectors/.gitignore`가 하위 `.env`, `.venv/`, `.data/`, pytest 캐시를 제외하고 `.env.example`을 예외로 둔다. 루트 규칙과 서비스·데이터 산출물 제외 항목 보완은 환경 브랜치의 선행 작업이다. |
| 기존 코드 검증 | 조사에서 Python AST 파싱 13개, 기존 테스트 21개 함수/29개 케이스를 정적으로 확인했다. 이번 문서 작업에서 pytest 및 Mock 실행은 미실행이다. 실제 통과·실패·skip은 승인된 병합 후 환경을 확보해 기록한다. |
| 실자료 | 공개 정책뉴스 API·저작권 안내와 한국은행 공식 표 게시물 위치를 확인했다. 실제 인증·응답·데이터 수집·표 다운로드와 분석은 미실행이다. |

### 문서 검증

문서 작업의 읽기 및 Git 확인에는 `git status --short --branch`, `git rev-parse`, `git worktree list --porcelain`, `git check-ignore`, `git diff`를 사용했다. Python 표준 라이브러리 검사로 Markdown 15개와 로컬 링크·앵커 39개, 13개 작업 브랜치와 30시간 일정, 인계본과 동일한 D01~D32 및 P0 표 10개를 확인했다. 원본 인계본·기존 ADR·GDELT 기록 19개의 SHA-256을 변경 전후로 대조했다. 커밋 해시와 스테이징 검증 결과는 작업 보고와 Git 이력에서 확인한다.

## 인계 통합 당시 P0 현황

| ID | 상태 | 다음 증거 |
|---|---|---|
| P0-01 | 미구현 · 미검증 | Linux VM에서 Compose 및 핵심 서비스 health |
| P0-02 | 부분 구현 · 미검증 | 정책뉴스 어댑터의 승인된 실제 응답·Bronze·출처 기록 |
| P0-03 | 부분 구현 · 미실행 | 기존 local 테스트 재현, 두 파일 증분과 영속 체크포인트 |
| P0-04 | 미구현 | 실제 과거 기준선과 한국은행 공식 표 매핑 |
| P0-05 | 미구현 · 장비 미검증 | A5000 추론 및 문서 벡터와 사건 ID |
| P0-06 | 미구현 | 5요소 점수, 버전·표본·기준선 부족 표시 |
| P0-07 | 미구현 | FAISS·ID 매핑 및 실질의 검증 |
| P0-08 | 미구현 | 실제 Gold/서빙과 API 응답 대조 |
| P0-09 | 미구현 | 실제 사건·시계열·산업 그래프와 근거 표시 |
| P0-10 | 부분 구현 · 운영 미검증 | Collector 완료 복구와 별도로 VM/컨테이너 재시작·파이프라인 중복 및 누락 검증 |

### 당시 후속 계획

1. `docs/handoff-integration`을 검토하고 개발자의 병합 승인을 받는다.
2. 승인·병합 이후 `chore/dev-environment`에서 현재와 이전 프로젝트 경로·Git 관계, 가상환경과 데이터 위치, 키의 환경 주입 절차를 민감 정보 없이 확인한다. 기존 환경이 재사용 불가하면 공식 지원 및 아키텍처 근거를 갖춘 독립 런타임 후보를 제시한다.
3. 준비한 환경에서 기존 29개 테스트와 Mock을 검증하고, `feat/collector-validation`의 실표본 범위를 확인한다. 동일 수집 ID, 원자적 게시, 완료 복구, UTC 경계를 직접 재현한다.
4. [출처 등록부](SOURCE_REGISTRY.md)에 정책뉴스 권리·실표본, 한국은행 표 조건과 검증을 기록한다. Spark/Java/Python과 GPU/서빙 의존성의 구체 버전 후보를 실측 계획과 함께 제안한다.

## 2026-12-05 UTC · 산업연관표 변환과 연결 조회

| 항목 | 확인 결과 |
|---|---|
| 브랜치 | `feat/industry-analysis`, 기준 `35d5c83`. Standalone 또는 Collector 후속 브랜치의 합병에 의존하지 않는다. |
| 원천 | 승인된 KOSIS 전국 2020년 실측 생산자가격 통합대분류 원본에서 총거래표를 읽었다. 33개의 상품 코드와 33×33 중간거래 블록을 확인했다. |
| 변환 결과 | JSON v1로 원천 1,089셀을 변환했다. 0인 35셀과 음수 9셀을 보존했다. 셀 위치, 기준 연도·가격 기준·화폐 단위와 원본 해시를 산출물에 기록했다. |
| 거래 연결 | 농림수산품 `A`에서 직접 연결 33개, 2홉 연결 958개를 조회했다. 원본 `E7 → I9` 경로의 코드는 `A → C01 → C05`이고 두 셀의 거래액을 각각 유지했다. 순환 경로를 제외하고 2홉 금액을 합성하지 않는다. |
| 검증 | 공식 원본을 `python3 -B -m analysis.industry`로 변환하고 경로를 조회했다. 독립 pytest 3개가 통과했다. 대각선 제외가 필요한 2홉 순환, 0·음수 처리, 합계 제외와 지역표 거부를 점검했다. |
| P0 | P0-04 중 공식 산업표의 구조 검증·정규화·거래 경로 작업을 완료했다. 실제 사건 코드 매핑, 과거 기준선, Batch/Gold 연결이 남아 있다. |
| 누적 시간 | 이번 승인 작업의 착수 07:50:17 UTC부터 산업표 테스트 08:26:43 UTC까지 **36분 26초** 경과했다. 이전 세션의 비계측 시간을 합산하지 않았다. |

[산업 데이터 계약](../contracts/industry/bok_2020_v1.md)에 범위와 재현 명령을 정리했다. 다음 작업은 Standalone 병합 검토 후 Bronze → Silver 운영 파이프라인, 사건 분류와 산업표 매핑이다. 투입계수·레온티에프 역행렬·생산유발효과 검증은 후속 학습으로 둔다.

## 기록 양식

| 항목 | 기록할 내용 |
|---|---|
| 작업 | 날짜·ID·관련 결정/P0·실제 시간, 승인 범위 |
| 변경 | 현재 브랜치·기준 커밋, 파일, 커밋 해시·메시지 |
| 재현 | 실행 명령, 데이터 범위·환경·버전, 통과·실패·skip·미실행과 실제 증거 |
| 학습 | 데이터 흐름, 핵심 코드 원리와 대안, 예외, 직접 재현법과 한계 |
| 후속 | 미해결 문제, P0별 상태, 다음 작업·브랜치, 필요한 승인 |


## 2026-12-06 UTC · 실제 A5000 서비스 시작 계정 장애

| 항목 | 실행 결과 |
|---|---|
| 실제 서버 증거 | 개발자가 `92f9443`의 Linux AMD64 GPU 이미지를 빌드했다. PyTorch 2.11.0+cu128, CUDA 12.8, A5000 인식과 CUDA 행렬 연산, 지정 revision의 BGE-M3 캐시 약 2.2 GB를 확인했다. Uvicorn은 실행했지만 Transformers import의 `getpwuid(10001)` 오류로 모델이 준비되지 않았다. |
| 원인과 수정 | 기존 ARM64 Dev 이미지에서 같은 숫자 UID/GID와 passwd 조회 오류를 재현했다. 두 Dockerfile에 `nabi-ai` 계정/그룹을 UID/GID 10001로 등록하고 `HOME=/home/nabi-ai`와 `/tmp` 라이브러리 캐시를 지정했다. 서비스는 읽기 전용 rootfs 및 tmpfs를 사용하고 기존 모델 파일 소유권과 맞는 숫자 ID로 실행된다. |
| 진단 | 모델 시작 실패의 단계, 예외 유형과 프레임의 파일명·함수·줄 번호를 내부 구조화 로그에 남긴다. 회귀에서 민감한 예외 메시지가 로그와 HTTP 본문에 노출되지 않고 `/health` 200, `/ready`와 임베딩의 기존 503 오류가 반환됐다. |
| Mac 검증 | ARM64 Dev 이미지 빌드 및 `pip check`, 비특권 실제 UID/GID·`getpass`·`pwd`·FastAPI/Uvicorn import·tmpfs 쓰기, 합성 Named Volume의 10001:10001 소유 파일 재사용, 실제 Mock HTTP/Postman 4요청·4검증이 통과했다. 전체 Python 회귀 135개 통과, 기존 OpenTelemetry 사용 중단 예정 경고 1건이었다. |
| 재배포 | `fix/ai-container-user`는 배포 기준 `92f9443`에서 별도 작업 트리로 생성했다. AMD64 Dockerfile 문법 정적 검사는 통과했다. 개발자가 수정된 GPU 이미지를 빌드하고 기존 Compose 프로젝트·Named Volume에 대해 `bash infra/ai/verify_gpu.sh --preflight`와 실제 기동 후 `bash infra/ai/verify_gpu.sh`를 수행한다. 코드·문서 변경은 로컬 병합 검토 대기다. [재배포 및 동일 볼륨 확인](../infra/ai/README.md#기존-캐시를-사용하는-uid-장애-재배포) |
| P0-05 | 실제 CUDA 연산은 확인됐다. 수정 이미지에서 고정 revision 로딩·Ready·합성 단일/배치 추론 및 권리 확인된 실데이터 사건 분류가 수용 조건으로 남아 있다. |

## 2026-12-06 UTC · AI 컨테이너 수정 병합 및 배포 확인

| 항목 | 확인 결과 |
|---|---|
| 로컬 병합 | 승인된 `2915944`를 `92f9443`에서 `git merge --ff-only 2915944`로 로컬 `main`에 반영했다. 산업 그래프 `fix/industry-graph-ux`는 `40d8521`, MVP `test/mvp-integration`은 `0eb55e8`에서 병합 승인 대기다. 이 검증 기록은 `docs/ai-merge-verification`에 남긴다. |
| UID·권한·볼륨 | Dev와 GPU Dockerfile에 비특권 `nabi-ai` UID/GID `10001:10001`을 확인했다. GPU Compose의 해석 결과는 읽기 전용 루트, `/tmp` tmpfs, 기본 프로젝트 `nabi-ai`의 `nabi-ai_ai-models` → `/models`였다. ARM64에서 실제 계정 조회, tmpfs 쓰기와 동일 소유권의 합성 Named Volume 파일을 오프라인으로 다시 읽었다. 병합된 AI 회귀 25개를 재실행해 모두 통과했다. |
| 버전·다운로드 | `92f9443`과 비교해 모델 ID BAAI/bge-m3, revision `5617a9f61b028005a4858fdac845db406aefb181`, Python 3.12.16, PyTorch 2.11.0+cu128 및 CUDA 12.8 빌드와 의존성 핀을 대조했다. GPU Compose는 `HF_HUB_OFFLINE=1`이고 로더는 `local_files_only=True`다. 기존 프로젝트의 동일 볼륨에 지정 revision의 파일이 읽히면 재배포에 모델 다운로드 단계가 필요 없다. |
| 배포 파일 | `git archive`로 `29159443aec1cf5f76d6c1b83489cb63363202c1`의 `ai/`, `infra/ai/`, `contracts/ai/`를 아카이브했다. `.data/ai-deploy.mbWuqe/nabi-ai-29159443aec1.tar`의 내장 커밋, 추적 파일 26개와 SHA-256을 검증했다. 같은 폴더의 `FILES.txt`와 `.tar.sha256`에 목록과 검증값이 있다. 실제 아카이브가 AMD64 GPU Dockerfile의 Buildx 정적 검사에서 경고 없이 통과했다. 실제 환경 파일과 모델 가중치는 운영 서버에서 기존 파일을 사용한다. |
| 사전 점검과 다음 단계 | `verify_gpu.sh --preflight`는 Ubuntu AMD64 호스트의 `nvidia-smi`, Docker Compose와 GPU 접근이 가능한 NVIDIA Container Toolkit, 먼저 빌드한 수정 이미지 및 기존 모델 볼륨이 필요하다. 기존 `COMPOSE_PROJECT_NAME`과 절대 경로의 `NABI_AI_ENV_FILE`을 설정하고 파일에 `NABI_AI_TOKEN`을 유지한다. 빌드와 스크립트에서 같은 `NABI_AI_GPU_IMAGE` 태그를 사용한다. 점검은 컨테이너 사용자, 라이브러리 import, CUDA 행렬 연산, 기존 스냅샷 읽기를 수행한다. [볼륨 대조 및 개발자 재배포 명령](../infra/ai/README.md#기존-캐시를-사용하는-uid-장애-재배포) |
| P0-05 | 실제 AMD64/A5000에서 수정 이미지의 사전 점검, 고정 모델 revision 로딩, Ready 및 합성 단일·배치 추론 확인이 남아 있다. 정책뉴스 임베딩 권한은 기존 확인 대기 상태다. |

## 2026-12-06 UTC · 실제 AMD64 / A5000 운영 검증

아래 결과는 개발자가 보고한 Ubuntu AMD64 / RTX A5000 운영 호스트의 `nabi-ai-gpu:2915944` 실행 증거다. 아카이브의 `29159443aec1`과 동일 커밋이다. GPU 인프라 검증과 실제 BGE-M3 CUDA 추론 검증을 완료로 기록한다. [운영 검증 기록 및 재현 명령](../infra/ai/README.md#실제-amd64-gpu-검증)

| 항목 | 결과 |
|---|---|
| GPU 컨테이너 | Docker GPU 이미지 빌드·실행 성공, 컨테이너 healthy. UID/GID `10001:10001`, `nabi-ai` 사용자 조회와 `HOME=/home/nabi-ai`, 임시 캐시 쓰기 및 기존 BGE-M3 Named Volume 재사용 성공 |
| GPU와 실행 환경 | NVIDIA RTX A5000, Compute Capability 8.6, NVIDIA Driver 595.91.07, PyTorch `2.11.0+cu128`, CUDA Runtime 12.8, Transformers import 성공 |
| 모델과 서비스 | 가중치 로딩 391/391, 모델 `BAAI/bge-m3`, revision `5617a9f61b028005a4858fdac845db406aefb181`, 전처리 `title-v1`, `inference_mode=cuda`, 1,024차원. `/health`는 `alive`, `/ready`는 `ready`, `bash infra/ai/verify_gpu.sh` 통과 |
| 합성 입력 지표 | 실제 CUDA 모델의 유사 문장 코사인 0.8730491555847867, 비유사 문장 코사인 0.3822088942954042. 합성 문장 3개 배치 3회 순차 요청에서 85.05 documents/s, 요청 지연 중앙값 16.99 ms. 보고된 VRAM 사용량 1,375 / 24,564 MiB. 측정 범위는 이 입력의 루프백 검증에 한정된다. |
| P0-05 | A5000 임베딩 검증 완료. 이용 권한이 확인된 실제 수집 문서의 벡터와 사건 ID 증거가 남아 있어 P0-05는 부분 완료다. 운영 서버 간 종단간 검증도 대기다. |
| 접속 및 출처 | AI API는 `localhost:18091`에 바인딩되어 있다. 서버 간 접속과 방화벽은 개발자가 설정·검증한다. 정책뉴스 추가 호출 중단 상태(20/34회 사용, 14회 잔여)와 `blocked_source_rights`를 유지한다. |

### 승인 브랜치 통합과 회귀

| 항목 | 결과 |
|---|---|
| 로컬 main | `2915944` → `57cbc26` fast-forward, 산업 그래프 `40d8521` → 병합 `5ad4c42`, MVP `3dc180b`를 포함한 `0eb55e8` → 병합 `d547c3e`. 계보로 각 승인 커밋이 한 번 반영된 것을 확인했다. `DEVELOPMENT_STATUS.md`는 충돌 없이 자동 병합됐다. |
| 회귀와 화면 | Python 135개(Collector·Spark·산업·사건·Gold 75, AI·FAISS·Backend 60), Vue 9개, Postman HTTP 5개 검증, Chrome 일반 54개·희소 그래프 9개 검사가 통과했다. 실제 병합 Web·Mock AI 이미지를 로컬 Linux ARM64에서 빌드했다. OpenTelemetry의 기존 사용 중단 예정 경고 1건을 확인했다. |
| 합성 종단간 | 병합된 `verify_mvp.sh`를 기존 공식 BOK XLSX와 로컬 Chrome으로 새 격리 경로에 실행했다. Loader의 Mock AI HTTP, Spark, FAISS, Backend, Vue를 연결했다. 현재 문서 2→3건, 리비전 2→4개, 계보 2→5건, 동일 사건 ID를 확인했다. Gold·FAISS·Serving 재실행이 같은 세대를 재사용했고, 전체 재시작 이후 Serving 응답이 증분 직후와 바이트 단위로 동일했다. |
| 장애 회복 | Silver 게시 직후 Driver 장애 14초, Mock AI 중단·재시도 22초, Backend 중단·기동 7초, 전체 Compose 중지·재기동·대조 20초였다. 이 값은 이번 로컬 합성 실행의 관측값이다. |
| 로컬 증거 | `.data/main-integration-worktree/.data/mvp-e2e.Tg1aYu/`의 `vue-generations.json`, `vue-initial.png`, `vue-incremental.png`와 `merged-mvp-run.wuW2y9` 실행 기록을 보존했다. 브라우저 결과는 동일 작업 트리의 `.data/merged-chrome.mq3mlV/`에 있다. |
| VM 배포 준비 | 로컬 main `d547c3eeceee130c16cff888b355b2b60e2dda96`의 배포 아카이브는 `.data/vm-deploy.WExFy3/nabi-vm-d547c3eeceee.tar`다. 내장 커밋·추적 파일 195개·SHA-256을 검사했다. 아카이브에서 Spark·Search·Backend·Web의 AMD64 Dockerfile 정적 검사와 Compose 설정 검사가 통과했다. Linux의 작성자 전용 게시 파일에서 Backend 그룹의 읽기·탐색 권한이 필요한 경우를 격리 컨테이너에서 재현했다. [VM 절차와 수용 기준](../infra/README.md#데이터-처리-vm-준비) |

### 현재 P0 상태

| 기준 | 확인된 증거와 남은 조건 |
|---|---|
| P0-01 | 로컬 ARM64 Compose 기동을 확인했다. VMware Linux AMD64 서비스 기동·health 증거 대기. |
| P0-02 | 승인된 정책뉴스 실수집 및 Bronze를 이전에 확보했다. 20/34회 사용, 14회 잔여, 추가 호출 중단. |
| P0-03 | 합성 Bronze 증분, 논리 중복 제거 및 체크포인트 재개를 재현했다. 운영 VM 재현 대기. |
| P0-04 | 합성 기준창 및 공식 산업표 연결을 확인했다. 실제 과거 기준선과 실제 사건의 산업 매핑 대기. |
| P0-05 | AMD64/A5000 GPU 인프라와 실제 BGE-M3 합성 단일·배치 추론 완료. 이용 권한을 확인한 실제 수집 문서 벡터·사건 ID 증거와 VM 연동 대기. |
| P0-06 | 합성 트렌드 계산·결측 표시와 점수 근거를 검증했다. 실데이터 기준선 필요. |
| P0-07 | 합성 FAISS 검색·근거 및 인덱스 복구를 재현했다. 운영 VM·실데이터 검색 결과 필요. |
| P0-08 | 합성 Gold/FAISS와 Backend 응답의 Serving 세대 일치를 확인했다. 실제 분석 세대 조회 대기. |
| P0-09 | 브라우저에서 차트·산업 그래프·계보·장애·자동 갱신을 확인했다. 실제 분석 세대 표시 대기. |
| P0-10 | 격리한 합성 경로에서 장애·전체 Compose 재시작 복구를 재현했다. 실제 VM 및 A5000 운영 재시작 복구 검증 대기. |

다음 개발 단계는 VMware Linux AMD64 데이터 처리 서버의 Compose 구축이다. 개발자가 사설 경로를 마련한 뒤 VM에서 GPU API에 접근할 수 있음을 확인하고, 기존 전체 서비스를 합성 데이터로 연결해 추론·Serving·웹 조회와 재시작을 비교한다. 실제 수집 데이터의 벡터화·사건 분류는 출처 이용 범위를 확인한 뒤 별도로 검증한다.

## 2026-12-06 KST · 단일 VM 운영 기준과 README

| 구분 | 실제 결과 |
|---|---|
| Git 및 범위 | 로컬 `main`을 `d547c3e`에서 승인된 `b39ede0`으로 fast-forward했다. `docs/project-readme`를 `b39ede0`에서 분기해 배포 가이드와 대표 문서를 갱신했다. |
| 확정 VM | Windows VMware Ubuntu Server 24.04 LTS AMD64 한 대에 8 vCPU·20 GiB RAM, 동적 OS 60 GiB·데이터 150 GiB, UEFI·NVMe·Bridged/DHCP를 사용한다. VM 시간대는 `Asia/Seoul`, 데이터와 Spark의 처리 시각은 UTC다. ext4 UUID 기반 `/data` 아래 Docker, containerd 이미지 저장소가 필요한 경우의 경로, NABI 처리 데이터를 구분했다. [VM 운영 가이드](../infra/README.md#데이터-처리-vm-준비) |
| Spark 자원 | Compose 기본 Worker 2코어·1 GiB, 앱 최대 2코어, Driver 768 MiB·Executor 512 MiB를 순차 수용 시험 기준으로 유지했다. 동시 실행은 Worker 4코어·4 GiB를 시작 후보로 두고 앱별 Executor 배정·메모리·디스크·지연을 실측한다. |
| 배포 아카이브 | Git 전체 ID `b39ede05950b22ac7418127b4d4c474976532a81`, `.data/vm-deploy.hxq2kH/nabi-vm-b39ede05950b.tar`. SHA-256 `9f786e00f7c02b6b70d3bba1312e83830d2d47f9f71d6dfae2b1d3259c7fcda7`. `git get-tar-commit-id`, 파일 목록 195개, 제외 항목과 체크섬을 검증했다. 아카이브·체크섬·파일 목록은 로컬 산출물이다. |
| 배포 설정 검증 | 아카이브를 별도 경로에 풀어 Compose 5개 서비스, 공유 bind, Backend의 읽기 전용 게시 디렉터리, 루프백 바인딩, Spark 자원 기본값을 검사했다. Spark·Search·Backend·Web의 `docker buildx build --check --platform linux/amd64` 4개가 경고 없이 통과했다. |
| README 재현 | 격리 ARM64 Docker에서 Mock AI·Backend·Vue 이미지를 빌드하고 합성 Serving·FAISS를 준비했다. 동일 Origin `/healthz`, `/ready`, 사건 페이지(total 3), 의미 검색(2건), Compose 종료를 실제 확인했다. `npm --prefix web test` 9개가 통과했다. 기존 합성 전체 파이프라인·Python·Postman·Chrome 기록은 앞의 병합 검증에서 확인한다. |
| 시각 검증 | README의 물리·논리 Mermaid 2개를 로컬 Chrome에서 Mermaid 11.12.0으로 파싱·렌더링했다. 기존 실제 DEMO DATA 화면 PNG 4장(각 1440×1000)을 브라우저로 디코딩 확인했다. [대표 화면](../README.md#화면) |
| 미검증과 다음 작업 | 실제 VMware VM 설치·AMD64 빌드·서비스 기동·디스크 재부팅 마운트 및 A5000 사설 통신·재시작 복구는 개발자가 운영 환경에서 확인한다. A5000 실제 CUDA 합성 추론은 이미 확보한 증거를 사용한다. P0는 위 10개 항목의 상태를 유지한다. 정책뉴스는 20/34회 사용·14회 잔여, 추가 호출 중단, `blocked_source_rights`와 `insufficient_baseline` 유지다. |

## 2026-12-06 KST · Linux 게시 권한 결함

| 구분 | 확인 결과 |
|---|---|
| Git | 동결된 `4ce684a`에서 `fix/linux-publication-permissions` 생성. `6e11600` (`fix(storage): publish with non-root writer and scoped reader permissions`)에서 코드와 검증을 반영했다. |
| 실행 계정 | Compose Spark 3개 서비스를 이미지의 비특권 `spark` 계정으로 실행한다. `NABI_DATA_UID`·`NABI_DATA_GID`를 빌드에 전달한다. Linux에서 `11051:12051` 등록 및 Compose 실행을 확인했고, Mac 합성 통합은 호스트와 같은 `501:20`으로 실행했다. Backend는 다른 UID/GID와 데이터 GID 보조 그룹, 읽기 전용 마운트를 사용한다. |
| 게시 권한 | Bronze 및 완료 기록 `0600`, Silver 배치·체크포인트 `0700`, Embedding·Catalog·Gold JSON/포인터 `0600`, FAISS와 Serving 포인터 `0640`을 합성 저장소에서 확인했다. FAISS·Serving 세대 `0750`, 파일 `0640`, staging `0700`을 서로 다른 Linux UID/GID로 검증했다. 작성자 게시와 승인 독자 조회는 성공했고, 독자 쓰기와 staging 접근 및 비인가 읽기는 거절됐다. |
| 원자 게시와 복구 | `tests/verify_publication_permissions.py`의 FAISS·Serving 권한 설정 직후 실패에서 기존 포인터와 정상 조회가 유지됐다. 비특권 Spark의 `verify_mvp.sh`에서 Silver 게시 후 장애와 같은 체크포인트 재개, Gold·FAISS 복구 및 Serving 세대 보존을 재현했다. 문서 2→3건, 기존 사건 ID, 재시작 전후 Serving 세대와 Chrome 상세 차트를 확인했다. 합성 스택을 종료했다. |
| 테스트 | Linux ARM64 Collector·Spark·사건·Gold 75개, 기존 Mac AI·FAISS·Backend 60개로 Python 회귀 135개 통과. 기존 OpenTelemetry 경고 1건, 실패·Skip 0개. Vue 9개, Linux 권한 역할 검증, Compose 설정 검증, AMD64 Spark Dockerfile 정적 검사 통과. |
| 전환과 롤백 | [운영 가이드](../infra/README.md#linux-게시-파일-권한)의 새 경로를 사용한다. 기존 `root:root` 산출물, 실제 CUDA 결과와 체크포인트는 보존한다. 신규 경로에는 새 출력·체크포인트 쌍을 사용한다. 문제 발생 시 기존 Compose 프로젝트·릴리스·이미지와 포인터를 다시 선택한다. 실제 AMD64 운영 반영은 개발자가 승인 후 수행한다. |
| 범위 및 P0 | 운영 AMD64의 기존 수집·Silver와 실제 A5000 추론은 개발자 보고 증거로 유지한다. 이번 권한 수정의 현장 적용, 권리 확인된 사건 분석과 운영 복구는 대기다. P0 수용 기준과 정책뉴스 호출 중단은 그대로다. Event·Topic 검토안은 별도로 제출하며 계약은 미확정이다. |

## Linux 권한 수정 병합과 운영 전환 설계

| 구분 | 상태와 근거 |
|---|---|
| 로컬 병합 | `main`의 깨끗한 작업 트리에서 승인된 `6e11600`, `f341ddb`만 확인하고 `4ce684a`에서 `f341ddb4ea524f6c44370dd5b58a47dc839c80da`로 fast-forward했다. 병합 후 `main` 작업 트리는 깨끗하다. |
| 병합 후 검증 | 로컬 Linux UID/GID 역할·독자·비인가·게시 중단 복구 재검증 통과. 병합본 Python 135개(Collector·Spark·사건·Gold 75개, AI·FAISS·Backend 60개)와 Vue 9개가 통과했다. OpenTelemetry 사용 중단 예정 경고 1건. Compose의 비특권 Spark 계정, Backend 보조 읽기 그룹·읽기 전용 마운트를 대조했다. |
| 실제 AMD64 권한 수용 | **미완료, 통합 릴리스까지 반영 보류.** 운영 서버와 기존 CUDA 벡터·Silver·체크포인트·카탈로그를 보존한다. 이후 현장에서 실제 UID/GID, 세 역할의 접근, 게시 복구와 볼륨·세대 보존을 확인한다. |
| 다음 계약 | `docs/operations-transition-design`에서 권리 판정·철회, Collector 시도 기록과 Coverage, 기존 Event와 Topic 후보의 최소 연결을 제안한다. 기존 계약은 승인 검토 단계다. [권리와 Coverage](OPERATIONS_TRANSITION.md) · [Event·Topic](EVENT_TOPIC_DESIGN.md) |
| 운영 자동화 과제 | 수집 주기, 상시 Streaming, Pending·Event·Topic 증분, 정기 Batch와 산업·FAISS·Serving 갱신을 후속 작업에 추가했다. 실행 순서·단일 작성자, 실패·재시도, 재부팅 복구, UI 정상 세대 반영, 작업 상태·마지막 성공 시각의 수용 기준을 기록했다. 실제 데이터 기능 안정화 후 구현한다. [운영 수용 기준](01_PRD.md#운영-자동화-수용-기준) |
| 실제 출처 | 정책뉴스는 34회 중 20회 사용·14회 잔여이며 추가 호출 중단을 유지한다. 권리 미확인 데이터의 AI 처리는 계속 차단한다. |

## 2026-12-06 UTC · Topic 중심 분석 방향

| 구분 | 상태와 근거 |
|---|---|
| Git 및 승인 | `949d0f6` 기준으로 `docs/topic-centered-design`에서 개발자 지시에 따른 설계 보완. Topic 중심 목적과 Event 보조 역할을 승인받았고, 상세 계약과 기능 구현은 승인 대기다. |
| 설계 | 별도 Topic 카탈로그와 문서 다중 소속, 고정 anchor 기반 ID, 증분 할당과 Batch 신규 발견, Topic 단위 `trend-v1`, 산업·검색·Serving·화면 전환을 제안했다. 기존 Event v1 및 P0 10개 기준을 보존한다. [Topic 설계](EVENT_TOPIC_DESIGN.md) · [ADR 0004](adr/0004-topic-centered-analysis.md) |
| 검증과 다음 단계 | 기존 소스 및 계약 대조, 신규 상대 링크·앵커 15개 확인, Chrome에서 Mermaid 논리 모델 렌더링, P0 10개와 점수 가중치 유지 확인. 실제 자료 분류·운영 배포의 수용은 대기다. 이용 범위 확인, 승인된 실제 표본의 시간 순서 평가, ID·계약·기존 세대와의 병행 게시 검증 순으로 진행한다. |
| 운영 상태 | Linux 권한 수정의 실제 AMD64 수용은 통합 릴리스 대기다. 정책뉴스 추가 호출 중단을 유지하고 권리 미확인 자료의 AI 처리는 차단한다. 데이터·체크포인트·카탈로그를 보존한다. |

## 2026-12-06 UTC · Topic 기술 선정과 구현 승인 준비

- `docs/topic-centered-design`의 `293cdc1`을 기준으로 Topic의 코사인 기반 Structured Streaming 증분 할당 및 기존 Event의 Complete-link 조건을 확장한 Spark Batch 발견을 채택했다. 고정세대에서 근거와 Pending을 기록하고 한 Batch 작성자가 카탈로그를 게시하는 것을 권장한다. [공식 기술 설계](TOPIC_CLUSTERING_DESIGN.md)
- 영역별 현행 진입점·계약·검증·롤백과 구현 전 승인 항목을 작성했다. 실험 예산과 임계값은 운영 기준이 아니며, 품질 하한 및 실자료 권리·Coverage는 검증과 승인 대기다. [구현 계획](TOPIC_IMPLEMENTATION_PLAN.md) · [ADR 0004](adr/0004-topic-centered-analysis.md)
- 상대 링크와 섹션 앵커를 대조하고 로컬 Chrome에서 Topic 논리 모델의 Mermaid 렌더링을 확인했다. `git diff --check`를 통과했다.
- 운영 소스와 기존 P0 10개·trend-v1을 보존하고 기존 실데이터와 체크포인트를 유지한다. 정책뉴스 추가 호출과 권리 미확인 자료의 AI 처리는 중단 상태이며, 실제 AMD64 권한 수용과 운영 반영은 후속 통합 릴리스 대기다.

## 2026-12-06 UTC · Topic 1단계 권리·Coverage·입력 계약

| 구분 | 결과 |
|---|---|
| Git | 승인된 `e840fa9`를 `f341ddb`에서 로컬 `main`에 fast-forward했다. 같은 커밋에서 `feat/rights-input-contract`를 분기했다. 기능 브랜치 병합은 별도 승인 대기다. |
| 계약과 구현 | [권리·Coverage·Topic 입력 v1](RIGHTS_INPUT_V1.md)에 계약·명령을 기록했다. 출처 정책·리비전별 예외와 용도·필드별 판정, 수집 ID와 별도 시도의 응답·완료, 확인된 창의 실제 0과 미관측, 기존 완료 벡터의 Spark 입력 세대를 구현했다. 실행 중 권리 변경·만료를 게시와 읽기에 반영한다. |
| 회귀 | macOS ARM64 기존 Python 3.12.16·Spark/PySpark 4.1.4·Java 17에서 Collector 36개와 Spark/사건/Gold/산업 및 신규 계약 67개, 기존 독립 환경에서 AI 25개와 FAISS/Backend 35개로 고유 테스트 163개가 통과했다. Spark UDF 타입 추론과 FastAPI OpenTelemetry 사용 중단 예정 경고가 있었다. Linux ARM64 기존 이미지에서 작성자·승인 독자·비인가 사용자 및 게시 직전 장애 복구를 통과했다. |
| 실제 재현 | 합성 Bronze 게시 뒤 수집 완료 기록 복구, Coverage CLI 동일 결과와 과거 수집 시각 오인 차단, Spark Topic 입력의 최신 리비전 선택·철회·이전 세대 재검증을 확인했다. 검증 전후 Silver·체크포인트·완료 임베딩 바이트가 일치했다. 기존 Silver 재시작에서 배치 2개·문서 4개·리비전 5개를 확인했다. Gold는 동일 세대 재사용과 부분 쓰기 복구, 점수 54.283756을 확인했다. Pending은 루프백 Mock 배치 1회로 5건을 처리하고 재실행에서 모두 재사용했다. |
| P0와 운영 | 기존 P0 10개를 유지한다. 운영 AMD64 권한 수용, 실제 Topic 품질, A5000과 운영 서버의 통합 검증은 후속 단계다. 정책뉴스는 20/34회 사용·14회 잔여 및 추가 호출 중단 상태다. 기존 `blocked_source_rights`와 `insufficient_baseline`을 유지한다. |
| 다음 작업 | 승인된 합성 입력 세대를 소비하는 Topic 증분 할당 및 신규 발견, 별도 카탈로그·다대다 소속 계약을 구현한다. 처리 세대의 철회·리비전 변경, 할당 재실행과 안정적 Topic ID를 검증한다. 실자료 활성화와 운영 임계값은 별도 승인한다. |

## 2026-12-07 KST · Topic 카탈로그 및 핵심 탐지

| 구분 | 결과 |
|---|---|
| Git | 승인된 1단계 `fdcbd1d`를 `e840fa9`에서 로컬 `main`에 fast-forward했다. 그 커밋에서 `feat/topic-detection`을 분기했다. 2단계 계약과 증분 할당은 `1a48731`에 있으며 3단계 Batch와 검증 문서는 별도 커밋으로 관리한다. |
| 설계와 구현 | 합성 전용 Topic Input에서 권리와 리비전을 확인하고 실제 Structured Streaming이 고정 세대의 할당 근거를 기록한다. Batch는 현행 Anchor를 재검증하고 Complete-link 및 독립 근거 수로 신규 승격한다. 기존 Event에서는 모든 쌍이 호환되는 첫 그룹을 찾는 부분을 공유한다. Event의 장소·주체 정책과 ID를 보존한다. [계약](../contracts/topics/catalog_v1.md) · [구현과 재현](TOPIC_DETECTION.md) |
| 테스트 | 기존 163개와 새 24개를 합쳐 고유 Python 테스트 187개가 통과했다. Collector 36, Spark·분석 91, AI 25, 검색·Backend 35다. 기존 Spark UDF 타입 추론 및 OpenTelemetry 경고가 있었다. Linux ARM64 기존 게시 파일의 역할별 권한 검증을 통과했다. |
| 복구 | Spark의 배치 0 증거 게시 직후 장애를 주입했다. 같은 체크포인트에서 배치 0을 재사용하고 새 배치 1을 처리했다. Batch 포인터 직전 중단, 동시 작성 차단, 게시 도중 권리 변경, 철회된 Anchor 교체, 여러 소속에서 기여 제거, 재실행과 재기동 후 ID 보존을 검증했다. |
| Standalone과 성능 | 기존 로컬 Docker Linux ARM64 Master·Worker에서 Micro-batch 0·1과 Topic 1개의 문서 3→4를 확인했다. 두 번째 Batch는 Streaming 증거를 재검증해 반영했다. 별도 Mac Driver 계산에서 후보 30·120·240의 비교는 435·7,140·28,680회였다. 측정 시간과 RSS는 [성능 기록](TOPIC_DETECTION.md#합성-성능)에 있다. |
| P0와 다음 작업 | P0 10개, 정책뉴스 추가 호출 중단과 `blocked_source_rights`·`insufficient_baseline`을 유지한다. 신규 브랜치 통합, Topic Gold·산업·검색의 계약 및 실제 권리·운영 임계값·배포는 별도 승인 단계다. |

## G01a · Topic Gold 계약과 합성 수용

- 브랜치 `feat/topic-gold`, 기준 `2901b86`. 승인된 G01-D01~D06은 [ADR 0005](adr/0005-topic-gold.md)에 기록했다.
- [Topic Gold v1](../contracts/gold/topic_trends_v1.md), 결정 원장, A–D 합성 fixture를 작성했다. 다중 소속의 단순 합 4, 합집합 3, 적격 4, 미할당 1과 별개 기관 분모를 수기로 대조한다.
- 검증 명령은 `python3 -B -m json.tool tests/fixtures/topic_gold/overlap.json`과 `git diff --check`다. G01b의 Spark 검증과 G01c 게시 검증은 다음 커밋에서 기록한다. 기존 P0 상태를 유지한다.
- 커밋 `docs(gold): specify topic gold contract and fixtures`. 다음 작업은 동일 브랜치의 DataFrame 집계와 Event 동등성이다.

## G01b · Topic Spark 집계와 점수

- 브랜치 `feat/topic-gold`, 기준 G01a `f992d6c`. `jobs/batch/topic_trends.py`에서 적격 분모를 브리지 이전에 계산한다. 단일 문서의 다중 소속과 미확인 기관을 각각 보존한다. `scoring.py`의 파티션 키만 일반화했다.
- Mac ARM64 Python 3.12·Java 17·PySpark 4.1.4에서 `pytest -q -rs -p no:cacheprovider tests/test_topic_gold_batch.py tests/test_gold_batch.py --tb=short` 7개 통과(18.36초). 로컬 Py4J 소켓 제한을 확인하고 승인된 실행에서 재현했다. 신규 시험은 구현 전 모듈 부재를 확인했다.
- A–D로 Topic 2·2, 합집합 3, 전체 4, 미할당 1을 실측했다. 기관 식별 완전 variant에서 T1 참여율 0.5, T2 1.0, T2의 p2 보도 비율 0.5를 확인했다. 미확인 기관이나 처리 대기에서는 해당 평가값을 보류한다.
- 커밋 `feat(gold): aggregate topic trends from pinned documents`. 다음 G01c에서 고정 입력과 파일 게시를 연결한다. 기존 P0 그대로 유지한다.

## G01c · Topic Gold 입력 고정, 게시 및 운영 검증 경계

| 구분 | 결과 |
|---|---|
| 기준과 범위 | `feat/topic-gold`, 최초 기준 `2901b86`, G01a `f992d6c`, G01b `57ac5c1`. 승인 G01-D01~D06을 [ADR 0005](adr/0005-topic-gold.md)에 적용했다. 커밋 `feat(gold): publish verified topic gold generations`. |
| 변경과 재현 | `topic_gold_inputs.py`는 실제 확인 시각, 확정 배치·정책·수집 범위를 고정한다. `topic_gold.py`에서 Publisher·Coverage와 일치하는 Spark 입력을 투영하고, `topic_gold_publication.py`가 7개 Parquet·manifest·짧은 현재 권리 및 포인터 승격을 관리한다. 단위·Spark 검증, 시나리오와 벤치마크 파일은 [재현 명령](TOPIC_GOLD.md)에 연결했다. |
| 기준선과 회귀 | 기존 Mac ARM64 Python 3.12.16·Java 17·Spark 4.1.4. `pytest -q -rs -p no:cacheprovider --tb=short collectors/tests tests` 139개(신규 12 포함), AI 25개, FAISS·Backend 35개, `npm --prefix web test` 9개 모두 통과했다. 실패·skip·deselected 0개다. 기존 PySpark UDF 타입 추론과 OpenTelemetry 경고 각 1개다. 동일 확정 입력의 기준/후보 Event Gold ID `0edad495…`, 3개 테이블 스키마와 논리 행 1/2/4를 대조했다. |
| 종단간 검증 | Mac과 Linux ARM64 Spark Standalone에서 `tests/topic_gold_scenario.py` 통과. 스코프 원천 6줄=계보 5+격리 1, 전체 Topic Input 5건 중 다른 스코프 한 건을 분리하고 적격 4·소속 3·미할당 1을 확인했다. 동일 세대 재사용, 늦은 입력의 PIT 거절, Backfill 별도 게시와 활성 포인터 보존, 철회 후 읽기 차단을 확인했다. 단일 mock에서 실제 발행 기관 메타데이터를 생산하지 않아 기관별 양적 검증은 복수 출처 DataFrame fixture로 실시했다. |
| 기존 Event 종단간 | 기존 이미지와 승인된 로컬 BOK XLSX로 `bash infra/spark/verify_mvp.sh` 통과. Collector→Silver→Mock AI→Event→Gold·산업·FAISS→FastAPI·Vue 프록시 HTTP, 증분 문서 2→3 및 동일 Event ID, 부분 쓰기·AI·Backend·전체 재시작 복구를 확인했다. 브라우저 CDP 시험은 이번 실행에서 제외했다. |
| Standalone 실측 | 최종 활성 합성 세대 `f9b1c73c…`. 입력 검증·계획 5.6897초, topic_windows 쓰기·검사 2.483초, 최초 Gold·동일 세대 재실행·읽기 대조 11.378초. 출력 11개 Parquet 47,363B, 산출물 해시·동기화 0.024266초, 권리 잠금·포인터 커밋 0.006573초. 최종 Spark 애플리케이션의 593 성공 태스크 합계 shuffle read/write 54,804/53,026B, spill 0B, 최대 태스크 실행 메모리 13,110,224B. Executor 한 곳에서 기록된 최대 JVM heap 148,112,592B는 전체 RSS나 Driver 메모리가 아니다. 실행계획에서 SortMergeJoin, BroadcastHashJoin, Exchange, Window를 확인했다. 로그는 이 worktree의 Git 제외 `.data/spark-g01.0CTVDo/`에 보존했다. |
| 규모 비교 | Mac 단일 실행 `python -B -m benchmarks.topic_gold 4 1200`에서 집계 3.816/1.894초, bridge 행 4/1,000, 고유 소속 3/800, 미할당 1/400. 1,200건의 Topic별 600/400, 기관별 분모 300/900이다. 첫 실행 준비 비용과 집계 전용 시험이 포함돼 처리량 개선이나 운영 상한의 근거로 쓰지 않는다. |
| 시행착오 | 첫 Mac 통합에서 Python URI의 `%3D`와 Spark의 `=` 차이로 원천-계보 조인이 끊겨 complete 수집이 pending으로 남았다. 경로를 정규화하고 행 SHA-256 대조를 유지해 6=5+1을 검증했다. 구 Spark 이미지의 passwd에 `spark` 계정이 없어 기존 권한 검증 이미지로 교체했다. Standalone Python UDF가 worker에서 `analysis`를 가져오지 못하던 문제는 기존 권리 계산으로 만든 출처 기본값·리비전 예외를 Spark 조인으로 전달해 해결했다. 코드 검토 후 다른 수집 범위 유입, 다른 창의 미시각 문서가 전체 Coverage에 미치는 영향, 시각 권한 없는 Catalog 기여의 철회, 응답 해시가 비어 있는 완료 시도 충돌을 보완했다. |
| 남은 범위 | 기존 P0-01~10 판정을 유지한다. 실제 권리·실제 기준선·AMD64 통합과 상시 스트림 중 동시 승격은 별도 수용이다. Publisher 별칭·교차 출처 기사 동일성, 원천 최신 리비전 판정, 증거가 없는 과거 PIT는 G01 한계다. 후속 I01/F01은 Gold manifest의 고정 Catalog/Input/Silver/권리 참조를 이용한다. S01에서 제공 캐시와 권리 검증을 연결한다. 로컬 main 통합은 별도 승인이다. |

## I01a · Topic 산업 계약과 합성 Fixture

- 브랜치 `feat/topic-industry-mapping`, 기준 `c064a69`. 승인 I01-D01~D04를 [ADR 0006](adr/0006-topic-industry-mapping.md) 및 [계약](../contracts/industry/topic_mapping_v1.md)에 반영했다.
- `tests/fixtures/topic_industry/`의 각도·경로를 수기로 대조했다. JSON 파싱과 `git diff --check`를 수행했다. Spark 매핑 검증은 I01b에서 수행한다.
- 커밋 `docs(industry): specify topic mapping contract and fixtures`. 기존 P0 상태를 유지한다.

## I01b · Topic 산업 후보와 근거 그래프

- 브랜치 `feat/topic-industry-mapping`, 기준 I01a `b96a98b`. Catalog Centroid 코사인 후보를 Driver에서 계산하고, Spark의 리비전 조인·내적·Window 순위로 산업별 근거를 고른다. 공식 `path_rows()`로 노드·간선·경로를 생성한다.
- Mac ARM64 기존 Python 3.12.16·Java 17·Spark 4.1.4에서 `pytest -q -rs -p no:cacheprovider tests/test_topic_industry.py tests/test_topic_industry_spark.py tests/test_industry.py tests/test_event_industry.py tests/test_topic_gold_publication.py --tb=short` 40개 통과(12.29초). 샌드박스 내 Py4J bind가 실패해 승인된 루프백 실행으로 재검증했다.
- 직교 산업의 동일 지지량에서 Centroid 점수 두 개가 각각 0.707106781187이며 합성 기준 0.8에서 탈락한다. 출처와 정확한 리비전을 검증하고, 다중 Topic 근거와 같은 Topic의 공유 거래 셀을 구분했다. Event·G01 코드는 변경하지 않았다.
- 커밋 `feat(industry): map topics with revision-pinned evidence`. I01c에서 고정 상위 세대와 권리, 게시·복구 및 종단간을 검증한다. 기존 P0 상태를 유지한다.

## I01c · Topic 산업 세대 게시, 복구 및 검증

| 항목 | 결과 |
|---|---|
| 기준과 승인 | 브랜치 `feat/topic-industry-mapping`, 최초 기준 `c064a69`, I01a `b96a98b`, I01b `368d906`. [ADR 0006](adr/0006-topic-industry-mapping.md)과 [계약](../contracts/industry/topic_mapping_v1.md)에 I01-D01~D04를 반영했다. 커밋 `feat(industry): publish verified topic industry generations`. |
| 구현 | `topic_industry_gold.py`의 `capture_assets`, `guard_generation`, `run`, `read_current`가 산업 입력, 고정 G01, 현재 권리, PIT/Backfill을 연결한다. `topic_industry_publication.py`가 여섯 Parquet, 파일·Manifest 체크섬, 단일 작성자, 원자적 포인터와 이전 적격 세대를 검증한다. README에 다단계 분석과 현재 Event 제공 경계를 반영했다. |
| 회귀 | Mac ARM64 Python 3.12.16·JDK 17·Spark 4.1.4에서 `pytest -q -rs -p no:cacheprovider --tb=short collectors/tests tests` 164개(기준 대비 25개 증가), 독립 AI 25·FAISS 17·Backend 18, Node Vue 9개 통과. 실패·skip·deselected 0개. 기존 PySpark UDF 추론과 OpenTelemetry 사용 중단 예정 경고 각 1건. |
| 동등성 | 기준과 후보의 고정 Event 산업 세대 `bf1f8c51…`, 4개 테이블 스키마·ID·논리 행(2/3,932/1,024/33)과 고정 G01 세대 `2c9711c6…`, 7개 테이블 스키마·논리 행 전체를 대조했다. 동일 점수·상태·부호·셀을 확인했다. |
| 종단간 | Mac과 Linux ARM64 Standalone에서 `python -B -m tests.topic_industry_scenario <새 경로> <승인 BOK XLSX> --explain` 통과. 실제 BOK와 합성 Topic·프로파일로 `A`, `C01`에 매핑했다. 같은 입력 재사용, 사후 캡처 PIT 거절, 별도 Backfill, 활성 G01 변경과 근거로 선택되지 않은 기여 문서 철회를 검증했다. Linux 기존 Event `bash infra/spark/verify_mvp.sh` 통과. 문서 2→3과 같은 Event ID, Silver·AI·Backend·전체 재시작 복구를 확인했다. 브라우저 CDP는 실행하지 않았다. |
| 실측 | Linux ARM64 첫 I01 게시 4.778초, 8개 Parquet 333,396바이트, 산출물 검증 0.023086초, 포인터 커밋 0.007939초. 노드 33, 경로 3,932, 간선 참조 7,735→고유 간선 1,024. 전체 G01→I01 Spark 앱 성공 태스크 1,259개, shuffle read/write 1,552,808/1,549,164B, spill 0B, 최대 태스크 실행 메모리 16,845,760B. I01 단독 Shuffle과 JVM RSS는 미계측이다. 1·2홉 및 1·10·100 Topic의 출력 비교는 [재현과 측정](TOPIC_INDUSTRY.md)에 기록했다. |
| 시행착오 | 동일 G01에서 I01 두 캡처의 승인 시각이 달라도 G01 시각만 비교하던 초안은 후속 게시를 건너뛰어 fallback 후보를 남기지 못했다. 동일 상위·다른 가용성 증거 Fixture의 실패를 재현하고 마지막 정렬 키에 산업 증거 시각을 추가했다. Manifest 메타데이터 독립 변경에 대한 체크섬을 추가했다. Docker 주소 풀 소진은 Standalone의 단일 검증망과 Event 테스트의 별도 서브넷으로 해결했다. Event의 첫 고정 포트 충돌은 사용 가능한 루프백 포트로 재실행했다. |
| 한계·P0 | 기존 P0-01~10을 유지한다. P0-04의 공식 표와 공급→사용 증거는 회귀 통과했다. 적격 실제 산업 설명·Topic 매핑 품질·실제 기준선·AMD64 운영 검증, 큰 그래프 제공 범위는 남아 있다. 현재 정책뉴스 호출 중단과 권리·기준선 상태는 유지한다. 다음 F01 Topic FAISS 및 S01 Serving은 별도 승인 뒤 정합한 G01/I01 참조를 사용한다. |

[CLI·합성 재현과 실측](TOPIC_INDUSTRY.md) · [출력 규모 실험](../benchmarks/topic_industry.py)

## I01 통합 전 README 및 세대 조회 검토

- `feat/topic-industry-mapping`의 구현 기준은 `aaa5e50`이고 통합 기준은 `c064a69`다. README에 입출력·선정 이유, 산업 의미 매핑과 공식 거래 그래프의 별도 단계, 세대 참조, F01/S01/A01/A02 및 최신 회귀 기록을 반영했다.
- 기존 Mac ARM64 환경에서 Collector·Spark 164개, AI 25개, FAISS 17개, Backend 18개, Vue 9개를 재실행해 모두 통과했다. 기존 PySpark·OpenTelemetry 경고는 각 1건이었다. Mermaid 11.12.0과 로컬 Chrome으로 두 그림을 파싱·SVG 렌더링했고 README 상대 링크·앵커 57개를 확인했다.
- I01-D04 통합 검토에서 두 뒤이은 G01 게시 후 첫 I01 보관 세대의 Manifest와 파일이 유효해도 정확한 G01을 지정한 조회가 후보를 찾지 못했다. 같은 분석 프로필의 조회는 최신·이전 포인터만 검사한다. 또 최신 산업 입력 캡처가 손상되면 적격 이전 캡처를 제공할 수 있는 경우에도 일반 조회가 후보 검사 전에 종료된다.
- README 보완 문서 커밋을 남기고 I01 게시·조회 수정과 회귀 승인까지 main 통합을 보류한다. 기존 Event·G01 운영 코드와 계약 및 P0 상태를 유지한다.

## I01-D04 보관 세대 조회 및 캡처 복구

- `feat/topic-industry-mapping` 기준 `02944a6`, 로컬 통합 기준 `c064a69`. 승인된 두 조회 결함을 수정했다. 기존 Event 산업·G01 운영 코드, 산업 세대 디렉터리 및 Manifest 형식, Generation ID의 계산과 P0 수용 기준은 그대로다.
- 최초 I01 조회는 `topic_industry_gold.read_current()`에서 지정 캡처를 먼저 파싱하고, `topic_industry_publication.read_current()`의 현재·이전 포인터만 검사했다. 세 번째 Backfill을 게시한 뒤 첫 G01 결과가 유효하게 보관되어도 해당 포인터에서 제외되면 조회가 `None`이었다. 최신 캡처를 깨뜨리면 후보 검증 전 `JSONDecodeError`로 종료했다. 두 회귀 테스트를 기준 코드에서 먼저 실행해 2개 실패를 확인했다.
- 포인터 슬롯을 늘리는 방법은 조회 깊이만 바꾸고, 별도 세대 인덱스는 추가 동기화와 복구를 요구한다. `read_result()`는 검증된 G01·산업 입력에서 프로필을 정한다. `read_exact()`는 한 불변 세대를 직접 검사하고, `read_archived()`는 동일 G01의 Manifest를 정렬한 뒤 적격 후보의 파일·캡처·현재 권리를 검사한다. 활성 선택은 포인터를 계속 사용한다. 보관 조회는 포인터를 변경하지 않는다.
- 독립 검토에서 중첩 JSON의 파서 한도 초과가 후보 격리를 우회하는 경우를 재현했다. 기존 조회 범위의 JSON 오류 분류에 `RecursionError`를 추가했다. CLI의 정확 캡처 경로가 순환 링크이면 `invalid_read_scope`를 반환한다. 성공 상태에는 반환한 세대 ID와 fallback 여부가 포함되며, 정확 조회에서 부적격한 세대는 대체 없이 `unavailable`이다.
- Mac ARM64 기존 툴체인에서 조회·게시 집중 21개, 전체 Collector·Spark 180개(신규 16개), AI 25개, FAISS 17개, Backend 18개, Vue 9개 통과. `python -B -m tests.topic_industry_scenario <새 경로> <승인 BOK XLSX>`에서 고정 합성 G01→I01을 다시 실행해 세 번째 게시 뒤 첫 Backfill 정확 조회와 최신 활성 캡처 손상 시 이전 선택을 확인했다. 기존 PySpark·OpenTelemetry 경고는 각 1건이다.
- 보관 조회는 해당 프로필의 Manifest를 탐색한다. 세대가 많아질 때의 조회 시간은 별도 계측 대상이다. 실제 매핑 품질과 AMD64 수용은 후속 검증이다. [조회 계약과 CLI](TOPIC_INDUSTRY.md#정확-조회와-fallback)

## F01 Topic FAISS 검색과 복구

- 기준 `00cdba6b7beac1740507e3e0504feb364f7701d9`, 브랜치 `feat/topic-faiss`. F01-D01~D04를 적용했습니다. 계약과 손계산 Fixture는 `120d117` (`docs(search): specify topic search contract and fixtures`), 스냅샷과 정확 검색은 `ab160ff` (`feat(search): build topic and document exact search indexes`)에 기록했습니다. 게시·복구, 성능, 공식 문서와 회귀는 `feat(search): publish verified topic search generations`에 기록합니다. [ADR 0007](adr/0007-topic-faiss-search.md)
- 주요 변경은 `jobs/batch/topic_search_inputs.py`의 고정 범위·권리, `topic_search_snapshot.py`의 정확한 리비전 DataFrame 조인, `build_topic_faiss.py`의 교환 파일·벡터 검증, `analysis/topic_search.py`의 두 검색과 다대다 연결, `topic_search_store.py`의 논리·물리 세대 및 `jobs/batch/topic_search.py`의 적격 조회입니다. 기존 FAISS exact 커널과 G01의 순수 파일 검증을 공유합니다. [검색 계약](../contracts/search/topic_faiss_v1.md) · [재현 명령](TOPIC_SEARCH.md#합성-재현)
- 독립 리뷰에서 Spark 쓰기 중 권리 변경을 마지막에 놓치는 경로, 잘못된 Manifest 자료형의 복구 중단, 권리가 철회된 현재 세대가 적격 직전 세대를 대체하는 경우, 손상된 최신 세대보다 이전 보고서를 활성화하는 경우를 발견했습니다. rename 전 권리 재확인, Manifest의 이름→해시 맵 검사, 적격 직전 후보와 승격 시각의 분리로 수정했습니다. 확인한 세 회귀는 수정 전 실패·수정 후 통과했습니다. 같은 해시에서 권리가 만료된 비대표 기여자의 실제 Rights v1 판정을 캐시 조회에 넣어 G01 선행 검증과 별도로 확인했습니다.
- 개발 Mac Spark 게이트웨이가 샌드박스에서 로컬 소켓을 열지 못해 기준 시험은 165 pass, 5 fail, 10 setup errors였습니다. 동일 합성 환경을 루프백 연결이 허용된 기존 환경으로 재실행해 기준 180 pass를 확인했습니다. Linux 로컬 Docker 기본 주소 풀이 소진된 경우 독립 검증 프로젝트에 충돌하지 않는 별도 주소 대역을 지정했습니다. 합성 권리 복원 시험에서 tuple→list를 수정했고 검증 전용 디렉터리에서 재현했습니다.
- Mac ARM64 Collector·Spark `python -B -m pytest -q --tb=short -p no:cacheprovider collectors/tests tests` 183 pass, AI `ai/tests` 25 pass, FAISS `analysis/tests` 35 pass, Backend `api/tests` 18 pass, Vue `npm --prefix web test` 9 pass입니다. PySpark 타입 추론과 Backend OpenTelemetry의 기존 경고가 각 1건 있었습니다. Mac 및 Linux ARM64 Spark Standalone의 합성 G01→F01은 각각 문서 5, Topic 1, 소속 3을 확인했습니다. 같은 기존 Event Spark 검색 스냅샷으로 기준과 후보에서 논리 ID `f2fd761319075dfb23864bafbf3efdaf8f43fddbb45df26c371b1af953552cbe`, 문서·Event 점수·근거·필터 결과가 동일했습니다.
- 10만 논리 문서에서 p50은 권리 I/O를 분리한 미필터 검색 5.066 ms, 출처 약 5% 선택 1.208 ms였습니다. 전체 그룹 순회 때의 같은 출처 필터 p50은 18.211 ms였습니다. 최대 RSS 1,894.6 MiB는 원본·빌드·재로딩을 포함합니다. [측정과 조건](TOPIC_SEARCH.md#성능-측정)
- README 다단계 파이프라인의 Mermaid 두 블록은 노드·간선 구문과 선언·연결 관계를 정적으로 검사했습니다. 변경 문서의 로컬 Markdown 링크와 앵커 169개를 확인했습니다. 별도 Mermaid 렌더러는 실행하지 않았습니다.
- P0 판정은 유지됩니다. 실제 자료의 검색 품질·운영 AMD64, 상시 권리·세대 갱신 비용, S01 Topic Serving과 A01 검색 API 및 A02 화면 전환이 남아 있습니다. S01은 정확한 물리 게시물과 논리 세대, 동일 G01, 현재 권리를 묶습니다. 로컬 main 병합은 별도 승인을 기다립니다. [S01 전달 계약](TOPIC_SEARCH.md#s01-전달-계약)

## F01 최종 검토 차단 결함 수정

- 기준 `001e1fa`, 브랜치 `feat/topic-faiss`, 통합 기준 `00cdba6`. Topic Input·Catalog 포인터의 객체·필수 필드·세대 참조·중복 키 검증과 검색 Manifest·프로필의 엄격한 버전 검증을 추가했습니다. 독립 리뷰에서 Event Backend 이미지에는 `analysis.source_rights`가 없는 것을 확인해 Topic 포인터 판독 함수 안에서만 가져옵니다. 최소 Docker 파일 경계를 가정한 Backend import를 통과했습니다.
- 수정 전 포인터·Manifest 관련 입력에서 실패 23건을 확인했고, 이후 중복 키와 프로필 자료형 문제도 각각 2건씩 추가 재현했습니다. 기존의 `files` 배열 격리 외에 Manifest 버전의 정수·bool·float 구분, 정확 조회, 활성 fallback, 보관 후보 격리를 대조했습니다. Mac·Linux ARM64에서 각각 손상된 상위 포인터의 신규·캐시 조회 120건을 차단하고 복원 뒤 정상 조회를 확인했습니다.
- 초기 빌더는 적격 행 누락, Topic 누락, 두 표현에서 같은 행 누락, Parquet만 변형한 4가지 스냅샷을 거부하지 못했습니다. 단일 Manifest 체크섬이나 행 수 비교는 신뢰하는 적격 모집단의 완전성을 증명하지 못합니다. Spark의 실제 Parquet 양방향 비교와 파일 읽기 전후 SHA-256, 분리된 로컬 증거, CPU의 고정 모집단 대비 JSONL 전체 키·내용 검증을 추가했습니다. Parquet 읽기 검증 뒤 바이트가 변하거나 현재 권리가 바뀌면 게시하지 않습니다. 기존 정상 활성 포인터와 불변 게시물을 유지하는 12개 변형 시험을 통과했습니다. [수정 계약](../contracts/search/topic_faiss_v1.md) · [실행과 완전성](TOPIC_SEARCH.md#스냅샷-완전성)
- Collector·Spark 211, AI 25, FAISS 54, Backend 18, Vue 9개 통과입니다. Mac Local과 Linux ARM64 Standalone에서 Active·PIT·Backfill 전체를 합성 검증했습니다. 기준 main과 같은 기존 Event 재구축 논리 세대 `f2fd7613…` 및 문서·Event 검색 결과, 사전 후보 구성의 9,900개 비교 결과가 일치했습니다. 기존 PySpark·Backend 경고 각 1건입니다. Mermaid 렌더링은 기존 환경에서 미검증입니다.
- 5문서 CPU 빌드·게시를 동일 입력으로 9회 교대 측정한 중앙값은 12.094→14.744 ms, 별도 모집단·증거 확인은 4.001 ms였습니다. 두 최대 RSS 범위가 겹칩니다. 기존 10만 합성 문서 필터 결과(18.211→1.208 ms)와 다른 실험입니다. [비용과 재현](TOPIC_SEARCH.md#최종-검토-수정-비용)
- 기존 P0, 실제 자료 이용 제한과 운영 AMD64·실제 품질 미검증 상태를 유지합니다. S01은 정확한 논리·물리 게시물과 상위 세대 및 현재 검색 적격성 검증을 함께 사용합니다.


## S01 · 하나의 G01을 기준으로 제공하는 Topic 읽기 모델

기준 `00c5ae254feebe78e46f6a4a8347eecbdaf74484`, 로컬 `feat/topic-serving`. S01-D01~D05 승인. [계약](../contracts/serving/topic_v1.md) · [ADR](adr/0008-topic-serving.md) · [재현과 성능](TOPIC_SERVING.md)

| 단계 | 구현 및 검증 |
| --- | --- |
| S01a | `7e9e166`. G01 7개, 전체 고정 문서, Catalog 소속·Event 연결, I01 선택 6개, F01 증거 참조를 계약에 기록했다. 최신 창은 원본 행을 투영한다. [합성 Fixture](../tests/fixtures/topic_serving/README.md) |
| S01b | `9eb15c6`. Spark가 검증된 입력으로 JSONL과 기대 행을 생성한다. 행 유일성·참조·내용·체크섬을 대조한 뒤 단일 작성자가 불변 세대와 포인터를 게시한다. [Spark 진입점](../jobs/batch/topic_serving.py) · [파일 게시](../analysis/topic_serving_store.py) |
| S01c | `feat(serving): isolate topic reads and verify current eligibility`. 현재 G01을 고정하고 정확·보관·활성 복구 경로를 분리했다. 코어 권리 확인 실패를 전체에 적용하고 I01/F01 실패를 기능 범위에 격리한다. Backend의 읽기 전용 공유 잠금, 초기 선택·지연 적재와 반환 직전 검증을 확인했다. [저장소와 읽기 뷰](../api/topic_serving.py) · [입력 검증](../analysis/topic_serving_inputs.py) |
| 수정 사례 | Spark 투영에서 미확인 Publisher null 및 Catalog 참조의 Dataset 표현 차이를 확인했다. 독립 검토 뒤 공통 G01 고정 입력 확인, I01 근거 표시 권리, F01 원본 모집단/물리 매핑 대조, Staging 재검증과 권리 시각 경계를 보완했다. |
| 회귀 | Mac ARM64 Spark·Collector·S01 226개, AI 25개, FAISS 54개, 기존 Backend HTTP 18개, Python 합계 323개. Vue 9개. 실패·skip 없음. 기존 PySpark UDF 타입 추론 및 OpenTelemetry 경고 각 1개. 기존 코드 경로와 계약의 회귀를 수행했다. 신규 집중 S01 pytest 15개. |
| 합성 종단간 | Mac ARM64와 Linux ARM64 Spark Standalone에서 Active·PIT·Backfill의 최초 게시와 동일 ID 재사용, 코어만·산업만 추가·검색만 추가·둘 다 추가를 확인했다. Linux Backend는 기존 패키지 계층과 같은 소스 COPY를 사용해 `aarch64`, UID/GID 10001, 읽기 전용 마운트, PySpark 미설치를 확인했다. Mermaid 연결과 앵커는 정적 확인, 렌더링 미실행. |
| 성능 | 활성 18개 파일·2,459,769 B. Mac warm 내부 검색 18.506/26.590 ms p50/p95, FAISS 단독 0.033/0.045 ms. 32 Topic 합성 규모에서 전체 적재 811.08 ms/702.3 MiB, 초기 우선 0.32 ms/325.2 MiB, 지연 경로 첫 적재 698.17 ms. 각각의 측정 범위는 재현 문서와 스크립트에 기록했다. [벤치마크](../benchmarks/topic_serving.py) |
| 한계·후속 | 기존 P0-01~10 판정을 유지한다. 실제 권리·기준선·품질·AMD64 운영 수용, 운영 UID 및 절대 Silver 경로 마운트 검증, S01 기본 이미지의 무캐시 재빌드, Mermaid 실제 렌더링 및 A01·A02는 남아 있다. 상세 JSONL 첫 로드와 고정 Input·권리 재검증 I/O는 규모 증가 시 다시 계측한다. |

재현 명령은 [합성 실행](TOPIC_SERVING.md#합성-재현)과 아래를 사용한다. Backend와 AI 환경의 pytest는 기존 Spark 환경의 site-packages 경로를 사용한다. 현재 단계의 공개 제공 범위는 기존 Event MVP다.

```bash
"$PYSPARK_PYTHON" -B -m pytest -q -rs -p no:cacheprovider --tb=short collectors/tests tests
PYTHONPATH="$PWD:$nabi_runtime/spark-dev/.venv/lib/python3.12/site-packages" "$nabi_runtime/backend-dev/.venv/bin/python" -B -m pytest -q -p no:cacheprovider api/tests analysis/tests
PYTHONPATH="$PWD:$nabi_runtime/spark-dev/.venv/lib/python3.12/site-packages" "$nabi_runtime/ai-dev/.venv/bin/python" -B -m pytest -q -p no:cacheprovider ai/tests
npm --prefix web test
```

## S01 · Topic Input Manifest 자료형 검증

- `feat/topic-serving`의 리뷰 후보 `296b62a`에서 Topic Input 리더에만 수정했다. JSON의 `files` 배열이 테이블 이름의 집합 비교를 통과한 뒤 `.items()`에서 `AttributeError`를 일으켰다. 중복 키, Manifest 필수 필드, 실제 정수 버전과 차원, 임베딩 공간, 파일 체크섬 및 참조를 JSONL 읽기 전에 검사한다. Silver cutoff 문자열은 UTC 오프셋이 있는 시각으로 해석 가능한지 확인한다. 잘못된 Manifest는 `ValueError`로 전달한다. 기존 작성기, 포인터, 세대 및 행 해시 계산은 그대로 적용한다. [Topic Input 읽기](../jobs/batch/topic_input.py#L125)
- 기존 합성 작성기로 만든 임시 게시물에서 신규 22건을 실행했다. 수정 전에는 18건 실패와 4건 통과였고, 배열 사례 두 건은 `AttributeError`로 실패했다. 수정 후 22건 모두 통과했다. 추가만 있었을 때 적격 이전 세대를 선택하고, 최신 리비전을 교체했을 때는 이전 세대를 제공하지 않는다. 두 경우 모두 포인터 바이트의 일치를 확인했다. [Manifest 회귀](../tests/test_rights_input.py#L170)
- Mac ARM64 기존 환경에서 Collector·Spark·S01 248개, FAISS 54개, Backend HTTP 18개, AI 25개로 Python 총 345개가 통과했다. Vue 9개와 집중 회귀 80개도 통과했다. 최종 실행의 실패와 skip은 0건이다. PySpark UDF와 OpenTelemetry의 기존 경고는 각 1건이다. 루프백이 필요한 합성 테스트는 권한을 허용한 로컬 실행에서 확인했다. 기존 Mac 합성 게시물의 Active·PIT·Backfill을 읽기 전용으로 다시 열어 같은 세대의 코어·산업·검색 결과를 확인했다.
- 로컬 커밋 범위는 Manifest 리더, 관련 테스트와 이 절이다. 커밋 메시지는 `fix(input): validate topic input manifest structure`다. 이 변경 단위의 나머지 네 가지 수용 결함, P0 판정 및 `main` 병합 보류 상태는 앞 절에 기록했다. Linux ARM64 패키지 계층 재사용은 기존 검증 기록이다. 완전 무캐시 이미지 빌드와 Mermaid 렌더링은 미검증이다.

집중 재현은 `feat/topic-serving` 작업 트리에서 실행한다. 전체 회귀는 위 S01 환경과 명령을 사용하고 Collector·Spark에는 현재 작업 트리의 `collectors`를 `PYTHONPATH`에 추가한다.

```bash
nabi_runtime=/absolute/path/to/navi/.data
"$nabi_runtime/spark-dev/.venv/bin/python" -B -m pytest -q -p no:cacheprovider \
  tests/test_rights_input.py tests/test_topic_search_pointers.py tests/test_topic_serving_read.py tests/test_topic_serving_store.py
```

## S01 · 조합 응답의 최종 표시 권리 검증

- `feat/topic-serving`의 기준은 Manifest 수정 커밋 `67ad362`다. `TopicServingView`에서 응답 조각을 캡처하고 `finalize_response()`에서 같은 뷰의 실제 사용 조각만 받는다. 공통 실패는 전체 조각을 차단하고, 부적격 선택 기능은 해당 조각을 제외한다. 마지막 권리 가드에서 정확한 리비전별 제목·URL과 표시 근거를 제한한다. 기존 G01·I01·F01 게시 형식 및 Event HTTP 경로를 보존했다. [A01 전달 계약](../contracts/serving/topic_v1.md#최종-응답-검증-경계)
- 수정 전에는 기존 Mac 합성 게시물에서 제목 5건을 읽은 후 표시 권리를 메모리에서 제거했을 때 새 읽기에 제목이 0건이 됐지만 `validate_current()`는 `ready`였다. 수정 후 한 리비전의 표시 권리만 제한하면 조합 결과의 제목이 5건에서 4건, I01 근거가 2건에서 1건으로 줄었다. F01 다섯 결과의 순위·키·점수는 일치했다. 한 기여자의 검색 권리 철회는 검색 조각만, 공통 권리 철회는 모든 조각을 제거했다. 기존 Mac fixture는 Active·PIT·Backfill 읽기 전용 검증을 통과했다. [실행](TOPIC_SERVING.md#a01-응답-검증-실습)
- Mac ARM64 집중 회귀 92개에는 신규 12개가 포함된다. 전체는 Collector·Spark·S01 260개, FAISS 54개, Backend HTTP 18개, AI 25개로 Python 357개, Vue 9개가 통과했다. 실패와 skip은 0건이다. 기존 PySpark UDF 및 OpenTelemetry 경고는 각 1건이다. 합성 루프백을 사용하는 테스트는 허용된 로컬 환경에서 실행했다. [신규 회귀](../tests/test_topic_serving_response.py) · [기존 fixture 검증](../tests/topic_serving_verify.py)
- 이번 커밋 메시지는 `fix(serving): revalidate display rights for composed responses`다. 게시 중 권리 만료, F01 물리 벡터와 원본 증거 연결, 손상된 선택 파일의 재게시 복구가 다음 검토 대상이다. `main` 병합 보류와 기존 P0 판정을 유지한다.

집중 명령은 현재 작업 트리에서 실행한다. Backend 실제 FAISS의 회귀는 기존 Mac 게시물 경로에 `tests.topic_serving_scenario verify <절대경로> --read-only`로 실행한다.

```bash
nabi_runtime=/absolute/path/to/navi/.data
"$nabi_runtime/spark-dev/.venv/bin/python" -B -m pytest -q -p no:cacheprovider \
  tests/test_rights_input.py tests/test_topic_search_pointers.py tests/test_topic_serving_read.py \
  tests/test_topic_serving_store.py tests/test_topic_serving_response.py
```

## S01 · 게시 확정 지점과 권리 만료

- `feat/topic-serving`의 기준은 `1a8e80c`다. S01 게시 중에는 잠금 안에서 명시적인 권리 시각 검사를 호출한다. 포인터 파일을 비공개로 먼저 동기화하고, 새 불변 세대 디렉터리의 이동과 `current.json` 교체 직전에 각각 확인한다. 보관 세대 공개는 디렉터리 이동에서, 활성화는 포인터 교체에서 확정된다. 조회 가드는 종료 시각의 검사도 수행한다. [게시 계약](../contracts/serving/topic_v1.md#게시와-검증)
- 기존 Mac 합성 Fixture의 G01과 Serving JSONL을 읽고 임시 출력에 게시했다. 가상 시계를 새 세대 디렉터리 동기화 직후 또는 포인터 교체 후로 옮기면 기준판 `1a8e80c`는 두 경우 모두 만료 예외를 냈지만 포인터가 이미 바뀌었다. 수정판은 교체 전 만료 시 예외와 이전 포인터, 교체 후 만료 시 게시 성공과 새 포인터를 확인했다. 만료된 권리로는 두 경우 모두 조회가 차단됐다. 포인터 교체 전 남은 불변 세대는 권리 갱신 뒤 재검증해 재사용했다. [재현](TOPIC_SERVING.md#게시-확정-경계-실습)
- Mac ARM64에서 신규 5개를 포함한 집중 회귀 125개가 통과했다. 전체 Python은 Collector·Spark·S01 265개, FAISS 54개, 기존 Backend HTTP 18개, AI 25개로 362개가 통과했다. Vue 9개도 통과했다. 최종 실패와 skip은 0건이다. PySpark UDF 및 OpenTelemetry의 기존 경고 각 1건을 확인했다. 기존 Mac Active·PIT·Backfill 읽기 전용 검증을 통과했고, 새 임시 출력에서 실제 Spark 투영과 I01·F01 적격성 검사를 거쳐 세 모드 모두 기존 Serving과 같은 ID를 최초 게시한 뒤 재사용했다. [확정 경계 회귀](../tests/test_topic_serving_store.py)
- 커밋 메시지는 `fix(serving): preserve publication commit semantics`다. F01 물리 벡터와 원본 증거 연결, 손상된 선택 파일의 재게시 복구는 후속으로 남는다. `main` 병합 보류와 기존 P0 판정을 유지한다.

## S01 · F01의 실제 FAISS 좌표 검증

- `feat/topic-serving` 기준은 `1919b97`이다. Backend가 검색 기능을 최초로 확인할 때 원본 교환본에서 기대한 벡터를 F01의 L2·float32 규칙으로 변환하고, 해당 물리 위치의 실제 벡터 바이트와 대조한다. 공유 위치의 모든 논리 키를 확인한다. 정상 결과와 증거에 결부된 확정 불일치는 물리 게시물 Manifest·원본 스냅샷·증거를 함께 키로 삼아 캐시한다. 기존 파일·참조·현재 권리 검사는 유지한다. [읽기 계약](../contracts/serving/topic_v1.md#읽기-및-복구)
- 수정 전에는 별도 합성 Topic·문서 벡터 불일치와 검색 `ready` 사례가 모두 실패했다. 수정 후 검색은 `corrupt`를 반환하면서 코어와 산업은 `ready`를 유지했다. 정상 파일의 공유 좌표, L2·float32 변환과 순위·점수, 정상·실패 캐시, I/O 재시도 및 캐시 적중 시 현재 권리를 검증했다. 원래 Mac 게시물의 Active·PIT·Backfill에서 모드당 검색·필터 응답 6개의 해시가 일치했고 읽기 전용 시나리오가 통과했다. [신규 회귀](../analysis/tests/test_topic_serving_vectors.py)
- Mac ARM64 전체 회귀는 Collector·Spark·S01 265개, Backend와 분석·FAISS 78개, AI 25개로 Python 368개가 통과했다. Vue 9개도 통과했다. 최종 실패와 skip은 0건이다. 기존 PySpark UDF 및 OpenTelemetry 경고는 각 1건이다. FAISS·NumPy가 없는 기존 Spark 환경에서도 S01 게시 모듈을 불러올 수 있었다.
- 소형 합성 Fixture를 새 프로세스 7쌍으로 교대 측정했다. 첫 FAISS 적재·증거 검증 중앙값 21.219→22.040 ms, 캐시 적중 내부 검색 p50/p95 17.920/18.478→18.147/18.640 ms, 프로세스 최대 RSS 중앙값 53.469→54.594 MiB였다. 범위와 포함 비용을 실행 문서에 기록했다. [성능 실측](TOPIC_SERVING.md#f01-물리-벡터-검증)
- Spark 게시기는 기존 환경에서 논리 모집단과 연결을 검증한다. 실제 FAISS 좌표 검증은 기존 Backend에서 검색을 제공하기 전에 수행하며 Spark 런타임과 F01의 논리·물리 세대, 증거 형식을 보존한다. 커밋 메시지는 `fix(serving): validate physical FAISS vector consistency`다. 손상된 선택 파일의 재게시 복구, `main` 병합 보류 및 기존 P0 판정은 계속 적용된다.

## S01 · 불변 물리 게시물 복구

- 기준 `8176366`, 작업 브랜치 `feat/topic-serving`. 2026-12-09 승인에 따라 기존 논리 `generation`을 보존하고 v2 물리 `publication`을 분리했다. Reader는 기존 Manifest와 포인터를 지원한다. 정확 조회와 진행 중인 요청은 물리 사본을 바꾸지 않는다. 기존 상위 참조, F01 물리 벡터 검증, 단일 작성자 잠금 순서, 확정 지점의 권리 검사와 선택 기능의 부분 제공을 유지한다. [ADR 0009](adr/0009-serving-physical-publications.md) · [저장 계약](../contracts/serving/topic_v1.md#물리-게시물-및-포인터-v2)
- 기준판은 같은 논리 ID의 손상된 I01 파일에서 `ValueError`를 반환해 새 사본을 만들지 못했다. 수정판의 Mac 실제 Spark 투영은 Active·PIT·Backfill 모두 같은 논리 ID와 다른 물리 ID로 복구했고 재실행에서 이를 재사용했다. 기존 v1 정확 조회와 요청 고정 뷰는 원래 사본의 산업 `corrupt`를 유지했다. 새 요청의 산업과 기존 F01 검색 결과를 확인했다. 세대 공개 또는 포인터 교체 직전 권리 실패, 이전 포인터 보존과 설치만 끝난 사본의 재사용을 합성 회귀로 확인했다. [복구 회귀](../tests/test_topic_serving_recovery.py)
- Mac ARM64 집중 회귀 133개에 신규 복구 8개가 포함된다. 전체 Python은 Collector·Spark·S01 273개, Backend·분석·FAISS 78개, AI 25개로 합계 376개가 통과했다. Vue 9개도 통과했다. 실패와 skip은 0건이고 기존 PySpark UDF 및 OpenTelemetry 경고 각 1건이 있었다. 기존 Mac 합성 Fixture의 v1 읽기 전용 검증도 통과했다.
- Mac 합성 JSONL 재생 측정의 모드별 p50은 정상 재사용 76.056–76.712 ms, 손상 사본 확인 0.744–0.796 ms, 복구본 생성·1차 검증 51.398–52.299 ms, 최종 게시 11.934–12.064 ms, 첫 산업 조회 28.441–29.195 ms였다. 기존 재게시 거부 기록은 복구 완료 비용과 구분한다. [단계별 실측과 재현](TOPIC_SERVING.md#손상된-선택-파일의-물리-게시물-복구)
- 로컬 커밋 메시지는 `fix(serving): separate logical generations and physical publications`다. v2 프로필은 Reader부터 전환한다. v2 운영 검증, 장기 사본 보존·용량 실측 및 A01은 후속이다. `main` 병합 보류와 기존 P0 판정을 유지한다.

## S01 · Topic–Event 최초 읽기와 캡처 일관성

- `feat/topic-serving`의 기준은 `79432e3`이다. `api/topic_serving.py`에서 파싱 캐시를 복사한 Topic–Event의 행에 기존 표시 필터를 적용한 뒤 반환한다. 리비전 단위로 표시할 수 있는 근거만 캡처한다. 모든 근거가 제한되면 Event 연결과 `linked`를 유지하고 `evidence`는 빈 목록으로 제공한다. 최종 검증은 캡처한 결과와 같은 뷰를 사용한다. 권리가 회복되면 새 요청에서 해당 근거를 다시 판정한다. [Serving·A01 계약](../contracts/serving/topic_v1.md#최종-응답-검증-경계)
- `tests/test_topic_serving_response.py -k topic_event`로 최초 읽기의 정확한 리비전, 근거 전부 제한 및 캡처 후 권리 복원 사례를 검증했다. 기준에서는 세 건 모두 실패했다. 수정 후 세 건 모두 통과했고 같은 논리 세대·물리 사본의 새 요청은 두 근거를 반환했다. 별도 점검에서 기존 문서·I01 근거·F01 조각도 최초 제한 범위를 유지했다. 실제 FAISS 합성 검색의 문서 5건과 Topic 1건은 키·순위·점수가 일치했다. [실행과 테스트](TOPIC_SERVING.md#a01-응답-검증-실습)
- Mac ARM64에서 기존 합성 Fixture의 읽기 전용 Active·PIT·Backfill, 집중 회귀 136개, 전체 Python 379개와 Vue 9개가 통과했다. Python 전체는 Collector·Spark·S01 276개, Backend·분석·FAISS 78개, AI 25개다. 기존 Event HTTP 회귀를 포함한다. 실패와 skip은 0건이다. 기존 PySpark UDF 및 OpenTelemetry 경고는 각 1건이다.
- 로컬 커밋 메시지는 `fix(serving): preserve topic event capture consistency`다. v2 게시 재시도 내구성, 게시 최종 가드, 셸 예제 점검이 후속으로 남았다. S01 수용과 `main` 병합은 보류 상태이며 기존 P0 판정을 유지한다.

## S01 · 게시 재시도 내구성과 최종 가드

- 기준 `8365619`, 작업 브랜치 `feat/topic-serving`. `analysis/topic_serving_store.py`는 보이는 물리 사본을 재사용하기 전에 그 파일과 디렉터리를 동기화한다. 사본이 설치된 레이아웃 디렉터리, `.staging`, 프로필 루트의 동기화 후 재사용 또는 활성화할 정확한 사본의 파일 목록·Manifest·체크섬을 다시 검사한다. 새 사본은 비공개 Stage의 같은 검증을 통과한 뒤 공개한다. 기존 작성자·상위 입력 잠금과 v1·v2 참조 및 권리 시각 경계를 유지한다. [저장 계약](../contracts/serving/topic_v1.md#게시와-검증) · [ADR 0009](adr/0009-serving-physical-publications.md#게시-재시도의-내구성)
- 신규 회귀 8개 중 기준판에서는 7개가 실패했다. 수정 후 Active·PIT·Backfill에서 디렉터리 동기화 오류가 반복돼도 이전 포인터 바이트를 유지했고, 성공한 재시도는 남은 물리 ID를 재사용했다. 포인터 교체 후 동기화 오류는 호출자에게 전달되고, 다음 호출이 이미 활성화된 사본을 다시 동기화했다. 확정 전 파일 변경은 게시를 중단했고 확정 후 파일 변경은 기존 Reader가 검증했다. [장애 주입과 재현](TOPIC_SERVING.md#게시-재시도-동기화와-최종-가드)
- Mac ARM64의 기존 합성 Fixture로 실제 Spark Active·PIT·Backfill 투영에서 실패·복구 재시도·정상 재사용을 확인했다. PySpark 없는 Backend의 v1·v2 정확 조회와 I01 간선·F01 문서 검색 결과도 대조했다. 집중 회귀는 144개가 통과했다. 전체 Python은 Collector·Spark·S01 284개, Event HTTP를 포함한 Backend·분석·FAISS 78개, AI 25개로 합계 387개이며 Vue 9개도 통과했다. 실패와 skip은 0건이다. 기존 PySpark UDF와 OpenTelemetry 경고는 각각 1건이다.
- 약 2.35 MiB의 합성 JSONL에서 모드별 7회 측정한 파일·디렉터리 직접 동기화 p50은 정상 재사용 0.0158–0.0194 ms, 성공한 복구 재시도 0.0152–0.0171 ms다. 실제 전원 장애 및 새 프로필의 상위 경로 전체의 내구성은 미검증이다. [측정 조건과 세부 수치](TOPIC_SERVING.md#게시-재시도-동기화와-최종-가드)
- 로컬 커밋 메시지는 `fix(serving): preserve publication durability across retries`다. 과거 수용 검토의 게시 관련 재현은 이 수정으로 해소했다. 셸 예제 수정과 갱신된 후보의 최종 수용 판정은 후속이며 `main` 병합 보류 및 기존 P0 판정을 유지한다.

## S01 · 최신 수용 재검토

2026-12-09 `00c5ae2..b8adb7f`의 11개 커밋을 검토했다. `ed7a5d7` 이후 실행 코드 변경은 없다. `b8adb7f`에서 재현 명령의 경로 자리표시자 세 곳과 macOS 임시 경로의 별칭을 정리했다. 앞의 `296b62a`와 `79432e3` 절은 각 후보의 당시 결함과 판정 기록이다.

| 최초 결함 | 최신 판정 |
| --- | --- |
| Topic Input Manifest 자료형 | 배열형 `files`, 중복 키, 엄격한 자료형·시각 처리와 적격 이전 세대 선택을 확인했다. 행의 구조 검증은 아래 별도의 신규 수용 결함에 해당한다. |
| 조합 응답 표시 권리 | Topic–Event 첫 읽기부터 정확한 리비전의 근거를 제한한다. 권리가 회복돼도 기존 캡처에 근거를 추가하지 않으며 새 요청은 현재 권리로 판정한다. |
| 게시 확정 경계 | 권리 만료와 검증·동기화 실패가 포인터 교체 이전에 발생하면 이전 포인터를 유지한다. 교체 후 I/O 실패는 호출자에게 전달되고 같은 사본의 재동기화가 가능하다. |
| F01 물리 벡터 | 원본 증거와 실제 좌표의 일치, 공유 벡터, 검색 순위·점수, 캐시 적중 시 현재 권리를 확인했다. |
| 선택 산출물 재게시 복구 | 정상 재사용과 실패 후 동일 물리 사본 재시도를 Mac·Linux ARM64 세 모드에서 확인했다. 최종 가드는 파일 목록·Manifest·체크섬을 검사하고 기존 정확 참조를 보존한다. |

**P2 가용성 결함으로 수용과 병합을 보류한다.** 정상 Mac 합성 Fixture의 Topic Input만 임시 복사했다. `changes.jsonl`의 JSON 객체 행을 `null`로 바꾸고 Manifest의 물리 체크섬만 일치시켰다. 기존 논리 ID와 다이제스트는 유지했다. `TopicInputs._read()`가 논리 다이제스트 비교 전에 `change.pop()`을 호출해 `AttributeError`를 전파했다. 기본 체크섬 불일치에서는 신규 조회가 `None`, 고정 뷰가 `unavailable`을 반환했다. 물리 체크섬이 맞는 사례에서는 신규 `open_active()`와 기존 고정 뷰의 `overview()`에서 모두 예외가 재현됐다. 데이터는 반환되지 않았으며 공통 입력 실패를 전달하는 구조화된 응답 계약에 어긋난다. 원본 Fixture는 보존했다. [Topic Input 읽기](../jobs/batch/topic_input.py#L164) · [Serving 계약](../contracts/serving/topic_v1.md#읽기-및-복구)

동일 G01의 fallback과 요청별 물리 사본 고정, 공통 권리와 I01·F01 부분 제공 및 A01의 같은 뷰 `finalize_response()` 호출 계약을 확인했다. 새 CLI·HTTP 기능은 이번 검토 범위에 없다. Mac ARM64 전체 Python 387개, Vue 9개, 집중 회귀 144개가 통과했고 기존 Event HTTP와 P0 판정은 유지된다. Linux ARM64의 UID/GID 10001 읽기 전용 Backend, PySpark 비의존성, 구형·신형 Reader 및 Mermaid 재검증을 기록했다. [환경별 실행 결과](TOPIC_SERVING.md#최신-s01-수용-재검토)

## S01 · Topic Input JSONL 행 검증 보완

기준은 `feat/topic-serving`의 `a7139f0`이다. `TopicInputs._read()`는 세 JSONL의 객체 형식과 필수 키를 확인한 뒤 기존 변경 ID와 논리 다이제스트를 검증한다. 잘못된 행은 해당 세대의 `ValueError`로 전달한다. Writer의 저장 형식과 해시 계산, 정확 참조, 적격 이전 세대 선택 및 현재 권리 검증을 보존했다. [Topic Input 계약](../contracts/input/topic_input_v1.md) · [Serving 계약](../contracts/serving/topic_v1.md#읽기-및-복구)

- 기준에서 신규 회귀 21개가 실패했고 수정 후 모두 통과했다. 원래의 `changes` 객체 접근 예외와 함께 논리 해시가 맞는 `members`·`vectors`의 비객체 행과 `changes` 필수 키 누락을 확인했다. 수정판은 모두 구조 검증에서 거부한다. [독립 재현과 실행 명령](TOPIC_SERVING.md#topic-input-jsonl-행-검증)
- Mac 기존 합성 게시물의 Active·PIT·Backfill과 v1·v2를 사용해 18개 손상 조합을 확인했다. 신규 조회는 `None`을 반환했고 고정 뷰의 재검증·응답 조합은 기존 식별자를 담은 `unavailable`이었다. 정상 게시물의 Manifest·멤버·세대 ID·게시물 ID·응답이 일치했으며 원본 Fixture와 포인터는 보존했다.
- 집중 회귀 165개, Python 408개, Vue 9개가 통과했다. Python은 Collector·Spark·S01 305개, 기존 Event HTTP를 포함한 Backend·분석·FAISS 78개, AI 25개다. 실패 및 skip은 없었다. 기존 P0 판정은 유지한다.
- 로컬 커밋 메시지는 `fix(input): validate topic input JSONL row structure`다. 앞 절의 P2를 이번 변경에서 해소했다. 갱신 후보의 S01 수용·통합 판정은 별도다.

## S01 · 63610ca 최종 수용 판정

2026-12-09 `feat/topic-serving`의 실행 후보 `63610ca`를 검토했다. `a7139f0..63610ca` 입력 변경과 호출 경계를 독립 검토하고 승인된 S01 전체 계약과 대조했다. **기존 S01 합성 수용 기준을 충족했다.** 직전 후보에서 확인한 P2는 해소됐고 현재 후보에서 병합 차단 결함을 발견하지 않았다. `main`의 `00c5ae2`에서 fast-forward가 가능하다. 기존 P0 판정과 운영 검증 범위를 유지한다.

| 기존 결함 및 후속 차단 | `63610ca` 판정 |
| --- | --- |
| Topic Input Manifest 자료형과 JSONL 행 구조 | 배열형 `files`와 중복 Manifest 키, 비객체 행, 필수 키 누락을 거부했다. 필수 키와 제거 행의 조건부 키가 v1 Writer와 일치했다. 정상 Manifest·행·세대 ID는 동일했다. |
| Topic–Event 표시 권리와 캡처 | 신규 조회에서 정확한 리비전을 판정하고, 같은 뷰의 최종 응답은 처음 캡처한 근거로 제한한다. |
| 게시 확정 경계와 최종 가드 | 교체 전 권리·동기화·파일 검증 실패에서 기존 포인터를 보존한다. 교체 후 I/O 오류를 전달해 다음 호출이 같은 물리 사본을 다시 동기화할 수 있다. |
| F01 물리 벡터 | 원본 증거와 저장 좌표의 일치, 공유 벡터, 순위·점수 및 캐시 적중 시 현재 권리 검증이 통과했다. |
| 선택 산출물 재게시 복구 | 동일 물리 사본 재시도와 정상 재사용을 Mac·Linux 세 모드에서 확인했다. v1·v2 정확 참조와 기존 요청의 물리 사본 고정이 유지됐다. |

Mac·Linux ARM64에서 각 18개 손상 행 조합을 검증했다. 신규 활성·보관·정확 조회는 `None`, 고정 뷰의 재검증과 `finalize_response()`는 기존 세대·게시물 ID로 `unavailable`이었다. 추가 전용 이전 입력은 현재 권리가 허용될 때 제공됐고, 리비전이 교체된 경우에는 이전 입력이 차단됐다. Topic Input의 적격 이전 세대 선택과 Serving의 동일 G01 정확 참조는 각각 기존 범위에서 검증했다. A01은 같은 뷰의 캡처 조각으로 응답을 마무리하며, 공통 검증 실패와 선택 기능 실패의 처리 경계를 유지한다. [실행 결과](TOPIC_SERVING.md#63610ca-최종-수용-검증) · [Serving 계약](../contracts/serving/topic_v1.md)

비차단 개선 사항은 불변 Topic Input의 파일을 체크섬 검증·디코딩·후속 읽기 과정에서 다시 여는 I/O 비용이다. 규모별 비용을 확인한 뒤 검증된 디코딩 결과를 재사용할지 별도로 판단할 수 있다. 운영 AMD64·실제 승인 데이터, 전원 차단, 완전 무캐시 이미지, 대규모 보관 및 동시 요청에는 별도 검증이 필요하다.

## A01a · Topic HTTP 계약과 Fixture

`feat/topic-api`의 기준은 `194360a`다. 승인된 A01-D01~D05를 [ADR 0010](adr/0010-topic-http-api.md)과 [Topic HTTP 계약](../contracts/api/topic_v1.md)에 기록했다. 기존 응답 구조와 별도로 공개 Topic DTO를 정의하고, 저장 형식을 사용하는 합성 Fixture로 요청·표시 필드 및 페이지 참조를 검증한다. A01b는 6개 읽기 경로, A01c는 검색, A01d는 합본 응답과 환경별 검증을 담당한다. 기존 P0 판정을 유지한다.

공개 DTO 및 요청 모델의 Mac 검증 27개가 통과했다. 기준 전체 회귀는 Python 408개와 Vue 9개다. 합성 Fixture는 S01 v1·v2 포인터, null·0 관측, 다중 소속, 정확한 Event 연결과 I01 참조를 사용한다. 로컬 커밋 메시지는 `docs(api): define topic HTTP contract and fixtures`다.

## A01b · Topic 읽기 API

A01a `7ca2ea2`에 목록·상세·시계열·문서·Event 연결·산업 그래프를 추가했다. 요청마다 선택한 뷰의 최종 조각을 조합한다. 기대 논리·물리 참조, 동일 G01의 fallback, v1 정확 참조와 v2 복구 후 409, 확정 권리와 적격한 최초 캡처 범위를 합성 HTTP에서 확인했다. I01 내부 참조는 최종 검증된 공개 세대와 표 출처에만 사용한다. 그래프는 홉 선택 후 노드·간선·경로 한도를 적용하고 참조가 닫힌 결과를 제공한다. [공식 계약](../contracts/api/topic_v1.md)

Mac 집중 회귀 83개가 통과했다. 기존 Event HTTP 18개와 전체 Event OpenAPI 투영의 동등성, Topic 권리·입력 실패·페이지 전환·그래프·DTO를 검증했다. 입력 정책의 비정상적으로 큰 정수가 Topic 설정을 읽는 동안 앱 시작까지 중단하는 사례를 검토에서 확인했고, 기존 입력 오류 범위로 처리해 Topic만 503을 반환하도록 수정했다. 숫자 epoch를 타임존 있는 HTTP 기간으로 받아들이던 입력도 제한했다. 기존 P0 판정을 유지한다. 로컬 커밋 메시지는 `feat(api): serve pinned topic read responses`다.

## A01c · Topic 텍스트 검색

기준 `0385a15`에 기존 Event의 임베딩 생성 부분을 `embed_query()`로 분리하고, 고정 S01 뷰의 모델·revision·전처리·차원과 F01을 연결했다. 두 검색 경로는 앱의 4개 슬롯을 공유하며 배송 오류 뒤에도 슬롯을 회수한다. 검색 본문 한도는 두 경로에서 같은 미들웨어가 집행한다. 문서 출처·Topic 소속 교집합을 F01에서 Top-K 이전에 적용하며 점수·순위·동점과 정확한 리비전을 유지한다. [검색 계약](../contracts/api/topic_v1.md#텍스트-의미-검색)

Mock AI와 합성 FAISS로 신규 19개와 기존 Event HTTP 18개가 통과했다. 실제 HTTP에서 32 KiB·문자·토큰·Top-K 상한, 공간 불일치와 Mock 오류·타임아웃, 양쪽 경로의 슬롯 포화와 회수, 일반 조회의 독립성, 검색 중 현재 적격성 변화를 확인했다. 기존 P0 판정을 유지한다. 로컬 커밋 메시지는 `feat(api): search topics through pinned FAISS data`다.

## A01d · Topic HTTP 합성 수용 후보

`feat/topic-api` 기준은 `f7f1596`이다. A01-D01~D05의 7개 경로와 [ADR 0010](adr/0010-topic-http-api.md)을 대조했다. 최종 통합에서 검색 슬롯 포화가 기대 참조의 409를 가리던 사례와 예기치 않은 500에 캐시 금지가 없던 사례를 각각 재현하고 수정했다. 정상적인 검색과 오래된 참조의 우선순위, 기존 Event 경로와 이전 오류 형식을 유지했다. [HTTP 계약](../contracts/api/topic_v1.md)

| 검증 | 결과 |
| --- | --- |
| Mac ARM64 전체 회귀 | Collector·Spark·S01 305개, Backend·FAISS 150개, AI 25개로 Python 480개 통과. Backend에 A01 신규 72개와 기존 Event HTTP 18개 포함. Vue 9개 통과. 실패와 skip 0개. 기존 PySpark UDF와 OpenTelemetry 경고 각 1개. |
| Mac·Linux ARM64 루프백 | 게시된 활성 S01과 기존 Event 합성 Fixture, 로컬 Mock AI에서 Topic 7개 및 기존 Event 목록·검색 통과. F01 순위·점수와 exact 리비전 일치. 합본 OpenAPI 19경로와 기존 Event 투영 동등성 확인. |
| Linux Backend 권한 | 기존 이미지의 런타임과 읽기 전용 소스·합성 마운트로 UID/GID 10001, PySpark 비의존성, 기존 Silver 절대 경로, 격리된 내부 루프백을 확인했다. v2 복구 및 정확 참조는 별도의 합성 HTTP 회귀에서 통과했다. |
| 공개 artifacts | [합본 OpenAPI](../contracts/api/openapi.topic.v1.json), [HTTP 예제 14개](../contracts/api/topic_examples/http.json), README와 A02 전달을 갱신했다. Vue가 사용하는 Event 스냅샷은 그대로다. |
| 비용 | 소형 합성 40회 순차 측정의 목록 웜 p50은 Mac 33.791 ms, Linux 88.723 ms. 문서 검색 82.639/181.895 ms, 제한된 산업 그래프 192.695/441.630 ms. 첫 HTTP, 권리·체크섬, Mock 임베딩, FAISS, JSON 인코딩을 [실행 기록](TOPIC_API.md#성능)에 분리했다. |
| 수용 범위 | 승인된 A01 합성 수용 기준을 충족했다. 운영 AMD64, 실제 데이터와 AI, 완전 무캐시 이미지, 대규모 보관과 장시간 동시 부하는 미검증이다. 기존 P0 판정을 유지한다. |

로컬 커밋 메시지는 `test(api): verify topic HTTP integration`이다. A02와 `main` 통합은 각각 별도 승인 범위다. [재현 및 A02 전달](TOPIC_API.md)

## A01 최종 수용 검토

2026-12-09 `194360a..29038c4`의 네 커밋을 승인된 A01-D01~D05와 대조했다. **후보 `29038c4eeab866ebfc6f6a901f69434b05621db4`의 수용을 보류한다.** `main`에서 Git fast-forward는 가능하며, 아래 오류 계약 위반이 품질 차단 사유다. 이전 A01d 절은 구현 단계의 검증 기록이다. [ADR 0010](adr/0010-topic-http-api.md) · [HTTP 계약](../contracts/api/topic_v1.md)

| 결정 | 독립 판정 |
| --- | --- |
| D01 API와 호환성 | 통과. 승인 경로 7개 및 직접 FastAPI의 no-store를 확인했다. 합본 OpenAPI 19개 경로와 저장 HTTP 예제 14개의 신규 Mac 캡처가 파일 단위로 일치했다. 기존 Event 12개 경로·스키마 투영과 Vue 생성 타입을 대조했다. |
| D02 한 뷰와 최종화 | 통과. 정확한 리비전의 현재 표시 권리, 최초 캡처 범위, I01·F01 장애 격리와 활성 G01 변경 시 공통 503을 확인했다. |
| D03 페이지와 필터 | 통과. v1과 v2 정확 참조, 동일 논리 세대의 v2 복구 후 409, 실패한 공통 입력의 503, 정렬·기간·출처·산업 필터와 정상 빈 결과를 확인했다. |
| D04 의미 검색 | 보류. 모델 공간, F01 사전 필터·동점·순위, 양쪽 검색의 슬롯 포화·회수, 타임아웃과 불일치 409를 확인했다. 임베딩 수치 검증 경계의 오류가 API의 의존성 실패 코드로 변환되지 않는다. |
| D05 공개 응답·그래프 | 통과. 공개 필드, 정확한 Topic–Event와 문서 리비전, 미평가 상태, 부호와 단위, 그래프 한도와 참조 무결성, A02 소비 계약을 확인했다. |

**병합 차단 P2 · 임베딩 수치 검증과 HTTP 오류 변환.** 기존 Mac 합성 S01/F01과 실제 임베딩 클라이언트를 사용하고 임베딩 전송만 프로세스 내 Mock으로 대체했다. 첫 성분이 `1.00000996`, 나머지 1,023개가 0인 1,024차원 벡터는 응답 검증의 절대 오차 한도 `1e-5` 안에 든다. float32 변환 후 norm `1.0000100135803223`은 F01의 기준을 넘는다. S01 검색 호출의 선행 검증에서 `ValueError`가 발생하고 Topic HTTP는 `503 embedding_unavailable` 대신 `500 internal_error`를 반환했다. 헤더는 `no-store`였고 정상 Topic 읽기와 다음 정상 벡터 검색은 200이었다. 기존 Mock·모델 서버는 성공 결과를 정규화한다. 재현은 Mock 응답의 허용 오차 경계이며 실제 AI 호출은 하지 않았다. [임베딩 응답 검증](../ai/consumer.py#L110) · [float32 변환](../analysis/vector_search.py#L61) · [Topic 오류 경계](../api/topic_search_service.py#L26) · [S01 선행 검사](../api/topic_serving.py#L428)

전체 Python 480개(Collector·Spark·S01 305, Backend·분석 150, AI 25)와 Vue 9개가 통과했다. 집중 회귀는 A01 72개·Event HTTP 18개·S01 복구 13개로 합계 103개가 통과했다. 회귀 실패·skip은 0개다. 기존 PySpark UDF·OpenTelemetry 경고는 유지됐다. Mac·Linux ARM64에서 기존 v1 합성 게시물과 Mock AI를 다시 실행했다. Linux는 기존 이미지에 읽기 전용 소스·데이터를 마운트했고, UID/GID 10001과 PySpark 미탑재를 확인했다. v2와 복구는 집중 합성 회귀에서 검증했다. P0 판정은 유지한다. [환경별 재현](TOPIC_API.md#합성-루프백-재현)

비차단 후속 과제는 합본 OpenAPI에 헤더와 교차 필드 규칙 표시 보강, 여러 조각을 조합할 때 반복하는 권리·파일 검증 비용의 계측이다. 슬롯 4개가 이미 포화된 상태에서 G01이 뷰 선택 직후 바뀌는 합성 사례에서는 첫 요청이 `503 search_busy`, 다음 요청이 `503 topic_serving_not_ready`였다. 양쪽 모두 데이터 없이 503을 반환했고 잘못된 기대 참조의 409는 포화 상태에서도 유지됐다. 동시 실패 시 세부 오류 코드 선택은 정리할 수 있다. [검색 경로](../api/topic_routes.py#L34) 기존 40회 성능 기록은 첫 요청과 웜 요청, 권리·체크섬, Mock 임베딩, FAISS, JSON 인코딩을 구분한다. 이번 루프백은 재현 확인용으로 각 3회 실행했다. 운영 단계에는 실제 데이터·AI, AMD64, 대규모 보관·장시간 부하 및 완전 무캐시 이미지가 남는다. 향후 URL 접두어를 두고 배포할 경우 본문 제한·no-store 적용 범위를 별도로 확인한다. [성능 조건과 한계](TOPIC_API.md#성능)

당시 후보의 코드와 커밋은 보존했다. 검토 기록은 A01 worktree에 미커밋 상태로 남겼다.

## A01 · 임베딩 float32 검증 오류 변환

`feat/topic-api` 기준은 `29038c4`다. 최종 검토에서 발견한 D04 P2를 수정했다. S01은 기존 F01 float32 검사에서 발생한 벡터 검증 실패를 `InvalidTopicSearchVector`로 전달한다. Topic HTTP는 이 예외만 `503 embedding_unavailable`로 변환하기 전에 고정 뷰의 공통 입력을 최종 검증한다. 기존 AI 응답 검증과 Event HTTP 경로, 절대 오차 `1e-5`, 정상 F01 점수·순위는 유지했다. 예상 밖 내부 예외, 인덱스 장애, 공통 입력 불가의 분류도 유지했다. [Topic 계약](../contracts/api/topic_v1.md#텍스트-의미-검색)

- 수정 전에는 float32 상·하한 밖 응답 두 개가 `500 internal_error`를 재현했다. 수정 후에는 모두 `503 embedding_unavailable`을 반환했다. 경계 안 두 벡터의 순위·점수는 동일했고, 유효한 임베딩 이후 주입한 내부 예외는 500이었다. 반복 오류 후 Topic·Event 검색과 일반 조회도 성공했다. [HTTP 회귀](../api/tests/test_topic_search_http.py)
- 집중 회귀 108개(A01 77개·Event HTTP 18개·S01 복구 13개), 전체 Python 485개(Collector·Spark·S01 305개, Backend·분석 155개, AI 25개), Vue 9개가 통과했다. 실패와 skip은 0개다. 기존 PySpark UDF·OpenTelemetry 경고 각 1개를 확인했다.
- Mac·Linux ARM64 기존 합성 게시물에서 Topic·Event 루프백을 통과했다. 각 환경에서 오차 범위 안팎 네 벡터 및 차원·자료형·norm 위반 세 벡터를 Mock AI로 검증했다. Linux는 UID/GID 10001 읽기 전용 Backend에서 PySpark 없이 실행했다. Mac의 정상 HTTP 예제 14개와 합본 OpenAPI가 기존 파일과 일치했다. [재현](TOPIC_API.md#임베딩-float32-경계-검증)

로컬 커밋 메시지는 `fix(api): align embedding validation with float32 search contract`다. 기존 최종 검토 기록과 P0 판정을 보존했다. 비차단 과제와 최종 수용 판정은 별도다.

## A01 최종 수용 판정

2026-12-09 갱신 후보 `4cbb2c73b280cc30e9028ff1ae094b85f34922eb`을 검토했다. 직전 `29038c4`의 D01·D02·D03·D05 독립 검토를 재사용하고 `29038c4..4cbb2c7`의 수정과 호출 경계를 독립 검토했다. D04의 P2가 해소됐고 새 병합 차단 결함은 발견하지 않았다. **승인된 A01 합성 수용 기준을 충족했다.** [ADR 0010](adr/0010-topic-http-api.md) · [Topic 계약](../contracts/api/topic_v1.md)

| 결정 | 최종 판정 |
| --- | --- |
| D01 API와 호환성 | 통과. Topic 7개 경로와 합본 OpenAPI를 확인했다. 기존 Event OpenAPI 투영과 Vue 생성 타입이 일치했다. |
| D02 한 뷰와 최종화 | 통과. S01의 고정 뷰와 현재 적격성 확인을 유지했다. 임베딩 응답 도중 공통 입력이 부적격해진 별도 합성 검증에서 `503 topic_serving_not_ready`를 확인했다. |
| D03 페이지와 필터 | 통과. v1·v2 정확 참조, 동일 논리 세대의 복구 후 409, 동일 G01 fallback을 집중 회귀로 재검증했다. |
| D04 의미 검색 | 통과. L2 절대 오차 `1e-5`를 유지했다. float32 변환 후 상·하한 밖의 두 벡터는 `503 embedding_unavailable`, 범위 안의 두 벡터는 기존 F01 순위·점수로 200이었다. 인덱스 장애는 `503 search_index_not_ready`, 유효한 임베딩 이후의 예상 밖 내부 오류는 `500 internal_error`였다. 반복 오류 후 공유 슬롯과 정상 Topic·Event 조회 및 검색이 회복됐다. |
| D05 공개 응답·그래프 | 통과. 공개 DTO, 정확한 근거, 그래프 제한, 부분 제공과 A02 전달 계약을 유지했다. 정상 및 오류 Topic 응답의 `no-store`를 재확인했다. |

직전 검토에서 `29038c4`는 Python 480개·Vue 9개·집중 103개가 통과했으나 P2 경계에서 500을 재현했다. 이번 `4cbb2c7` 최종 검증은 전체 Python 485개(Collector·Spark·S01 305개, Backend·분석 155개, AI 25개)와 Vue 9개, 집중 108개(A01 77개, 기존 Event HTTP 18개, S01 복구 13개)가 통과했다. 실패와 skip은 0개다. 기존 PySpark UDF·OpenTelemetry 경고는 각 1건이었다.

Mac·Linux ARM64에서 기존 활성 v1 합성 Topic·Event 게시물로 정상 루프백을 재실행했다. 양쪽에서 오차 범위 안팎 4개와 차원·자료형·norm 위반 3개의 Mock 응답을 확인했다. Mac에서 HTTP 예제 14개와 합본 OpenAPI를 새로 캡처해 저장 파일과 바이트 단위로 일치함을 확인했다. Linux는 기존 이미지, UID/GID 10001, 읽기 전용 마운트 및 PySpark 미탑재 조건이다. v2 복구는 집중 합성 회귀에서 확인했다. 기존 S01 계약과 P0 판정을 유지한다. [환경별 재현](TOPIC_API.md#합성-루프백-재현) · [임베딩 경계 재현](TOPIC_API.md#임베딩-float32-경계-검증)

OpenAPI 헤더·교차 필드 명세와 동시 실패 시 503 세부 코드 개선은 비차단 과제다. 실제 데이터·AI, 운영 AMD64, 대규모 보관·장시간 부하, 완전 무캐시 이미지 빌드는 미검증이다. 이번 루프백은 동작 재검증용이며 기존 성능 기록을 유지한다.

검토 시점에 `main`과 `origin/main`은 `194360a`였으며 갱신 후보는 5커밋 앞서 있었다. 개발자는 A01-D01~D05의 최종 수용 판정과 로컬 `main` fast-forward 통합을 승인했다. 승인된 실행 후보에 수용 문서만 더하며 기존 검토 이력과 A02 전달 메모를 보존한다.

## A02a · Topic 화면 계약과 API 연결

`feat/topic-dashboard`의 기준은 A01 수용 기록 `c1e2935`다. [ADR 0011](adr/0011-topic-dashboard.md)과 [Topic 화면 계약](../contracts/ui/topic_dashboard_v1.md)에 승인된 화면·프록시·게시물 정책과 네 구현 단위를 기록했다. 합본 OpenAPI에서 Topic 생성 타입을 따로 관리한다. 개발·정적 서버는 같은 프록시로 Topic 요청의 경로, 메서드, 본문 한도와 오류를 처리한다. 화면 상태는 논리·물리 게시물을 고정하고 409, 권리 갱신, 늦은 요청 및 기능별 장애를 처리한다.

저장 HTTP 예제 14개, 잘못된 응답 형태, v1·v2 기대 참조, 경합 및 409 1회 재시작을 기존 Node 회귀로 검증했다. `npm --prefix web run contracts` 후 Event 생성 타입은 기준 커밋과 동일하다. 커밋 메시지는 `feat(web): connect topic API and snapshot contracts`다. P0 상태는 유지한다.

## A02b · Topic 목록 및 상세

`/topics`는 트렌드 순과 정확한 출처·산업 코드 필터를 사용한다. `/topics/:topicId`는 Topic 개요, UTC 창, 소속 문서와 사건 연결을 읽는다. 관측 문서와 분석 문서, 미평가와 기능 불가, 문서 제목과 URL의 null을 구분한다. 기록된 Event Catalog와 ID를 확인한 연결만 보여 주며, 이동 후 실제 Event 상세 응답에서도 같은 두 키를 대조한다. 기존 Event 홈과 독립 탐색을 유지한다.

시각화는 기존 ECharts와 공통 목록·상태 컴포넌트를 재사용한다. 시계열 표와 차트에서 0을 유지한다. 표시 계약의 Node 회귀, Vue 타입 검사 및 Vite 번들 빌드로 확인했다. 메시지는 `feat(web): add topic list and detail views`다. [화면 계약](../contracts/ui/topic_dashboard_v1.md)

## A02c · 산업 관계와 의미 검색

산업 탭에서만 1홉을 읽고 사용자가 2홉을 요청하면 같은 게시물 참조로 조회한다. Topic–산업 매핑은 무방향이다. 거래 탐색은 별도의 중심 산업을 기준으로 공급→사용 방향, 부호 및 공식 근거를 표시한다. A01 한도와 화면 이웃 한도를 각각 보고한다. 2홉은 반환 노드와 순서형 간선 ID가 모두 확인된 경로만 사용한다.

검색은 Topic과 문서의 별도 결과를 F01 순서와 코사인 점수로 표시한다. 문서 대상만 출처와 Topic 필터를 전송한다. 409 자동 복구와 30초 재검증은 기존 검색 결과를 비우고 제출을 기다린다. 여섯 그래프 회귀와 기존 Vue 계약, 타입 검사 및 정적 번들 빌드로 확인했다. 메시지는 `feat(web): add topic graph and semantic search`다.

## A02d · 합성 통합 수용 후보

`feat/topic-dashboard`에서 승인된 A02-D01~D05와 적용 경계를 확인했다. A02d는 같은 탭에서 목록·검색 결과의 상세로 넘어갈 때 정확한 출발 게시물을 최초 GET에 전달한다. 직전 게시물이 바뀐 사례는 409 뒤 첫 GET에서 회복한다. 모바일의 문서·리비전 계보 라벨을 한 줄로 유지하고 ID는 줄바꿈한다.

전체 Python 485개, 집중 회귀 108개, Vue·Node 33개와 타입 검사가 통과했다. 기존 Event HTTP 18개와 S01 복구 13개를 집중 회귀에 포함했다. Event OpenAPI, 생성 타입, A01 API, S01 저장 계약과 현재 P0 판정을 유지했다.

Mac ARM64 Vite·정적 서버에서 실제 합성 HTTP와 제어 브라우저를 따로 검증했다. 기존 Event 브라우저 검증, Topic의 1440·768·390px 화면, 기본 DEMO 차단을 확인했다. Linux ARM64는 기존 이미지의 Node·Backend를 재사용했다. UID/GID 10001 읽기 전용 및 PySpark 없는 런타임에서 정적 프록시의 7개 Topic 경로와 기존 Event를 검증했다. [실행·환경·스크린샷](TOPIC_DASHBOARD.md)

Mac 실제 합성 실행에서 요청 수·응답 크기·왕복·응답 후 DOM 비용을 기록했다. 실제 데이터와 AI, 운영 AMD64, 완전 무캐시 이미지, Linux 브라우저 및 대규모·장시간 부하는 미검증이다. 이번 기록은 합성 수용 후보이며 통합 완료 판정은 별도다. 메시지는 `test(web): verify topic dashboard integration`이다.

## A02 최종 독립 수용 검토

`c1e2935..8918b59`의 `12e84ef`, `ff4b67e`, `fa2dfa8`, `8918b59`를 ADR 0011과 승인된 화면 계약에 대조했다. **후보 `8918b590e22aa20501869bff025596a8c7d920bd`의 수용과 병합을 보류한다.** Git fast-forward는 가능하다. 다음 두 재현이 화면 품질을 차단한다. 이전 A02d 절은 구현 단계의 검증 기록이다. [ADR 0011](adr/0011-topic-dashboard.md) · [화면 계약](../contracts/ui/topic_dashboard_v1.md) · [독립 재실행](TOPIC_DASHBOARD.md#a02-최종-독립-검토-재실행)

| 결정 | 독립 판정 |
| --- | --- |
| D01 화면·호환성 | 통과. Topic 경로 세 개, Event 기본 홈과 탐색, Topic 응답 기반의 메타데이터, 목록·검색 결과에서 상세로 전달하는 기대 게시물을 확인했다. 동일 경로의 검색 범위 전환은 아래 D04 결함을 적용한다. |
| D02 시각화 | 부분 통과. 의미 매핑과 공식 거래, 주문형 1·2홉 응답, 공급→사용, 부호·단위·원본 셀, 경로 순서, 참조 무결성과 12·6 이웃 제한을 확인했다. 2홉 전환 중 이미 선택한 거래 중심과 전체 화면을 잃어 상호작용 수용을 보류한다. |
| D03 API·프록시 | 통과. Topic 7개, 저장 예제 14개, DTO와 게시물 형식, 실제 동일 출처 Vite·정적 서버, 검색 본문 한도, 오류 및 no-store, 기본 DEMO 차단을 확인했다. 기존 Event 및 합본 OpenAPI, Event 생성 결과와 패키지 잠금은 기준과 동일하다. |
| D04 화면 일관성 | 보류. v1·v2, 409 한 차례 재시작과 수동 복구, 검색 POST 재제출 방지, 늦은 응답과 오류 폐기, 동일 게시물의 권리 재조회, 기능 장애 분리와 정확한 Event 대조를 확인했다. 검색 범위만 바뀌는 화면 이동이 기존 요청을 폐기하지 않는다. |
| D05 사용자 경험 | 부분 통과. 1440·768·390px의 렌더링, 지연 조회, 로딩·빈 결과·0·null·기능 상태·stale·truncated, 텍스트 대체 표현, 일반 조작의 Esc 초점 복귀와 기존 Event 화면을 확인했다. 전체 화면의 홉 전환이 대화상자를 닫고 초점을 잃는다. |

**P2 · 검색 범위 전환 후 이전 결과 표시.** Topic 상세의 「이 Topic 내 문서 검색」에서 검색한 후, 응답 표시 전에 상단 「Topic 의미 검색」으로 이동했다. URL은 `/topics/search`로 바뀌었으나 입력의 Topic ID와 요청의 Topic 필터가 유지됐고 취소 신호는 false였다. 지연해 둔 실제 합성 HTTP 200 응답을 브라우저에 넘기자 일반 검색 화면에 이전 범위의 결과 3건이 나타났다. 컴포넌트를 경로만으로 재사용하고 쿼리의 Topic ID를 초기화할 때만 읽는다. 설치된 Vue Router와 화면 상태 모듈을 사용한 별도 메모리 재현에서도 새 마운트·해제·취소가 없었다. [화면 키](../web/src/App.vue#L78) · [검색 쿼리 읽기](../web/src/pages/TopicSearch.vue#L13)

**P2 · 2홉 전환 시 거래 중심·전체 화면 소실.** Chrome의 실제 합성 HTTP에서 1홉 거래 중심을 기본 `A`에서 `C01`로 바꾸고, 전체 화면 안에서 2홉을 선택했다. 응답 후 실제 2홉은 표시됐으나 중심은 `A`로 돌아갔고 대화상자가 닫혀 활성 초점이 `BODY`가 되었다. 요청 시작 시 조각을 비우면서 그래프 인스턴스를 제거한다. 거래 중심과 방향 및 전체 화면은 그래프 내부 상태다. 현재 회귀는 기본 중심에서 홉을 전환한 후 별도로 전체 화면을 연다. [홉 요청](../web/src/pages/TopicDetail.vue#L98) · [그래프 표시 분기](../web/src/pages/TopicDetail.vue#L143) · [상태 제거](../web/src/topic-view.ts#L41)

비차단 항목은 전체 화면에 진입할 때 중심의 약 97px 가로 편차, 그래프 간선의 직접 키보드 근거 선택, Vite 개발 모드 Vue Flow 옵션 API 사용 중단 예고, 비정상 날짜를 브라우저가 보정하는 경우의 DTO 검사다. 공식 산업 근거는 텍스트 거래 선택에서도 접근할 수 있다. 잘못된 달력 날짜는 합성 응답을 변형해 확인했으며 현재 A01의 날짜 직렬화에서 관측하지 않았다. 성능 재측정과 운영 미검증 범위는 실행 기록에 남겼다.

재실행에서 전체 Python 485개, 집중 회귀 108개, Vue 33개가 통과했다. Mac Vite·정적 서버 각각 실제 응답 110개, 제어 54개 검사와 기본 DEMO 차단 7개, 기존 Event 브라우저 54개가 통과했다. Linux ARM64에서 기존 이미지의 UID/GID 10001 읽기 전용, PySpark 비의존 조건과 동일 출처 Topic·Event HTTP를 확인했다. 두 차단 사례는 위 표준 회귀와 별도로 확인했다. 기존 P0 판정을 유지한다.

검토 시점에 `main`과 `origin/main`은 `c1e2935`였으며 후보는 4커밋 앞섰다. 검토 기록은 후보 worktree의 문서 두 파일에 미커밋 상태로 남긴다.

## A02 P2-01 · 검색 범위 전환

`feat/topic-dashboard`의 기준 `8918b59`에서 일반 검색으로 이동한 뒤에도 이전 Topic 검색 필터와 지연된 결과가 남았다. 정규화한 `topic` 쿼리를 검색 화면의 키와 초기 Topic 필터에 사용한다. 키가 바뀌면 이전 뷰를 해제하고 요청을 취소한다. 새 범위는 목적지의 게시물 참조로 기준 GET을 실행하고 검색 제출을 기다린다. 같은 범위의 URL 변경은 화면 상태를 유지한다.

기존 합성 HTTP 200 응답을 탭에서 보류한 회귀는 수정 전 실패했다. 수정 후 같은 브라우저 문서에서 일반 범위로 전환하면 이전 결과를 버리고 다음 POST에서 Topic 필터를 생략했다. 별도의 제어 응답 회귀로 일반→Topic A, Topic A→B, 늦은 실패와 완료, 409 복구를 확인했다. 취소 뒤 늦은 409가 현재 로딩 상태를 바꾸지 않는 Node 회귀를 추가했다. 메시지는 `fix(web): invalidate search state on topic scope changes`다. [실행](TOPIC_DASHBOARD.md#a02-p2-01-검색-범위-회귀)

## A02 P2-02 · 산업 그래프 홉 전환

기준 `8918b59`의 전체 화면에서 중심 `C01`을 선택하고 2홉을 요청하면 그래프가 다시 생성되어 기본 중심 `A`로 돌아갔다. 대화상자가 닫히고 초점이 `BODY`로 이동했다. 산업 패널은 같은 게시물의 홉 요청 동안 대화상자와 조작 상태를 유지한다. 기존 노드·간선·매핑·근거는 비우고 새 응답만 화면에 반영한다. 새 응답의 중심 적격성을 확인하고, 기존 중심을 표시할 수 없으면 대체 중심 또는 빈 상태를 안내한다. 게시물 충돌이나 공통 실패가 발생하면 화면 묶음과 대화상자를 폐기한다.

수정 전 전체 화면 홉 회귀는 실제 합성 GET 이후 실패했다. 수정 후 1→2→1홉에서 `C01`·공급 방향·대화상자·초점을 유지하고 Esc 후 열기 제어로 돌아갔다. 제어 응답으로 빠른 홉 전환과 늦은 응답, 조회 중 근거 폐기, 사라진 참조의 초점 대체, 중심 제외, I01 503, 게시물 409, 공통 503을 검증했다. 기존 그래프의 경로·노드·간선 회귀도 통과했다. 메시지는 `fix(web): preserve graph interaction state during hop transitions`다.

두 수정 이후 전체 Python 485개, Backend 집중 108개, Vue 34개와 타입 검사·빌드가 통과했다. Mac ARM64의 Vite·정적 서버 각각 기존 실제 응답 110개·제어 54개, 검색 범위 36개·홉 전환 28개 검사를 통과했다. 기본 DEMO 차단 7개, 기존 Event 브라우저 54개, Linux ARM64 정적 프록시의 합성 조회·검색과 읽기 전용 UID/GID 및 PySpark 비의존을 확인했다. 기존 A01·S01 계약과 P0 판정은 유지한다. [P2 재현과 환경별 결과](TOPIC_DASHBOARD.md#a02-p2-02-산업-그래프-홉-회귀)

## A02 갱신 후보 최종 수용 판정

직전 `8918b59`의 독립 검토를 재사용하고, `f29afed`와 `efd1c56`의 상태 경계와 회귀를 독립적으로 확인했다. 기존 P2 두 건은 해결됐다. **갱신 후보 `efd1c56695fecf49733db1be2b11d5df8d1329b2`의 수용과 병합을 보류한다.** 같은 게시물 참조의 새 응답이 대체 제공을 나타낼 때 화면에 표시하지 않는 별도 계약 위반을 재현했다. [ADR 0011](adr/0011-topic-dashboard.md) · [화면 계약](../contracts/ui/topic_dashboard_v1.md) · [독립 재실행](TOPIC_DASHBOARD.md#a02-갱신-후보-독립-재실행)

| 결정 | 최종 판정 |
| --- | --- |
| D01 화면·호환성 | 통과. 기존 Event 홈과 Topic 세 경로, 새 검색 범위의 초기화와 동일 탭의 기대 게시물 전달을 확인했다. |
| D02 시각화 | 통과. 같은 게시물의 1→2→1홉에서 유효한 중심·방향·전체 화면·초점을 유지했다. 이전 그래프·근거, 늦게 도착한 응답, 유효하지 않은 중심을 처리했고 기존 방향·부호·참조 무결성 회귀를 통과했다. |
| D03 API·프록시 | 통과. 기존 Event와 Topic 7개 경로, 합본 OpenAPI와 생성 결과, Vite·정적 서버의 오류·no-store·DEMO 차단을 유지했다. |
| D04 화면 일관성 | 보류. 검색 범위 취소·늦은 성공·실패·완료의 폐기, 현재 권리 갱신, 409 복구 및 POST 재제출 방지를 확인했다. 동일 게시물의 정상/대체 제공 상태 전환은 후속 응답에서 표시되지 않는다. |
| D05 사용자 경험 | 보류. 전체 화면 홉 전환과 Esc 이후 초점 복귀의 기존 결함은 해결했다. 같은 게시물의 후속 응답에서 `stale` 상태를 구분해 표시하는 계약이 남아 있다. |

**P2 · 같은 게시물 참조의 `stale` 표시 누락.** 별도 임시 v2 합성 Fixture에서 정상 게시물 A로 상세·시계열을 연 뒤 같은 G01의 B를 게시하고 B의 코어 파일을 임시로 손상시켰다. A를 기대 참조로 지정한 실제 산업 GET은 동일한 논리·물리 ID, `200`, `stale: true`, `no-store`로 정상 대체 제공됐다. Chrome은 새 그래프를 표시하면서 경고를 생략했다. 기준 GET을 수동 갱신한 뒤에야 경고가 표시됐다. 상세 화면은 기준 응답과 후속 응답의 기능 상태를 합치지만 `stale`에는 기준 응답 값만 사용한다. 목록과 검색에도 같은 코드 구조가 있으며, 이번 브라우저 재현은 상세 산업 경로에 한정했다. 이 경계는 두 수정 전에도 존재했다. [상세 메타데이터](../web/src/pages/TopicDetail.vue#L50) · [경고 표시](../web/src/components/TopicMetadata.vue#L21) · [HTTP 표시 계약](../contracts/api/topic_v1.md#오류와-부분-제공)

갱신 후보에서 전체 Python 485개, Backend 집중 108개, Vue 34개를 다시 통과했다. Mac ARM64 Vite·정적 서버에서 각각 실제 응답 110개, 제어 54개, 신규 검색 36개, 홉 전환 28개를 확인했다. 기본 DEMO 차단 7개와 기존 Event 브라우저 54개도 통과했다. Linux ARM64는 UID/GID 10001 읽기 전용 및 PySpark 없이 동일 출처 합성 HTTP를 재검증했다. 새 P2 재현은 표준 회귀와 별도다. A01 API, S01 저장 계약, 생성 타입과 기존 P0 판정은 유지한다.

전체 화면 가로 편차, 간선 직접 키보드 선택, Vue Flow 옵션 API 사용 중단 예고, DTO 달력 날짜 검증은 기존 비차단 항목이다. 실제 데이터·AI, 운영 AMD64, Linux 브라우저, 전체 무캐시 이미지 빌드, 대규모 보관·장시간 부하는 미검증이다. `main`과 `origin/main`은 `c1e2935`이고 후보는 6커밋 앞선 상태로 Git fast-forward가 가능하다. 이번 판정은 문서 변경에 한정한다.

## A02 P2 · 동일 게시물 대체 제공 표시 수정

`feat/topic-dashboard`의 기준 `efd1c56`에서 기존 검색 범위·그래프 홉 전환 P2는 해결된 상태였다. 이번 수정은 그 이후 검토에서 발견한 `stale` 표시만 다룬다. 목록·상세·검색은 화면에서 함께 쓰는 기준 응답과 채택된 후속 응답의 `stale`을 공통으로 계산한다. 둘 중 하나라도 대체 제공 상태이면 경고한다. 응답 교체·제거 또는 게시물 폐기 시 남은 응답으로 상태를 다시 계산한다. 게시물 ID 비교, 409 재시작, 현재 권리와 기존 기능 상태 처리를 유지했다.

실제 합성 v2 회귀에서 같은 G01의 새 게시물 B가 코어 검증에 실패하면 고정한 A의 논리·물리 ID로 `HTTP 200`과 `stale: true`가 왔다. 기준판은 그래프만 표시해 실패했다. 수정판은 추가 기준 GET 없이 그래프와 경고를 표시했다. 전체 화면도 같은 표시를 사용하며, 기준 갱신 뒤 전체 화면 재진입에서는 Vue가 대화상자 삽입 후 그래프를 옮기도록 했다. 제어 브라우저 회귀에서 경고 유지·교체·제거, 늦은 응답 무시와 409를 확인했다.

Python 485개, Backend 집중 108개, Vue 37개가 통과했다. Mac ARM64의 Vite·정적 서버 각각 기존 실제 HTTP 110개, 제어 54개, 검색 범위 36개, 그래프 홉 28개와 새 stale 제어 56개를 통과했다. 별도의 v2 실제 수정판 검사는 6개가 통과했다. 기본 DEMO 차단 7개와 기존 Event 브라우저 54개가 통과했고, Linux ARM64 읽기 전용 정적 프록시의 Topic·Event 조회와 검색을 확인했다. 기존 A01 API·S01 저장 계약과 P0 판정을 유지한다. 로컬 커밋 메시지는 `fix(web): propagate stale state across topic responses`다. [실행·결과](TOPIC_DASHBOARD.md#a02-동일-게시물-stale-표시-회귀)

## A02 최종 독립 수용 판정

`feat/topic-dashboard`의 최종 후보 `a2764d51daa1e7dd3534159fbde37c73b6504cde`는 A02 합성 수용 기준을 충족한다. 직전 후보 `efd1c56`의 독립 검토 결과를 토대로 이번 변경과 화면 상태·API 호출 경계를 대조했다. 병합 차단 결함은 없다. [ADR 0011](adr/0011-topic-dashboard.md) · [화면 계약](../contracts/ui/topic_dashboard_v1.md) · [독립 재실행](TOPIC_DASHBOARD.md#a02-최종-후보-독립-재실행)

| 결정 | 최종 판정 |
| --- | --- |
| D01 화면·호환성 | 통과. Event 기본 홈과 Topic 세 경로, 조회와 검색에서의 기대 게시물 전달을 유지한다. |
| D02 시각화 | 통과. 동일 게시물의 1→2→1홉에서 유효한 중심·방향·대화상자·초점을 유지한다. 제거된 근거와 참조 무결성 검사를 확인했다. |
| D03 API·프록시 | 통과. Topic 7개 및 Event 경로, 합본 OpenAPI 기반 생성 결과, 동일 출처 전달과 기본 DEMO 차단을 확인했다. |
| D04 화면 일관성 | 통과. 목록·상세·검색의 기준과 후속 응답을 교체하거나 폐기할 때 현재 채택한 응답으로 `stale`을 다시 계산한다. 늦은 응답, 409 재시작, 현재 권리 갱신과 선택 기능 장애의 기존 계약을 유지한다. |
| D05 사용자 경험 | 통과. 대체 제공된 내용이 표시되는 동안 화면과 산업 전체 화면에 경고한다. 기존 화면 크기별 조작, 상태 표현 및 Esc 초점 복귀 회귀를 통과했다. |

- **P2-01 검색 범위 전환** 해결. 이전 범위 요청과 늦은 결과를 폐기하며 일반 검색은 이전 Topic 필터를 생략한다. 409 뒤 검색 POST는 사용자 제출을 기다린다.
- **P2-02 전체 화면 홉 전환** 해결. 유효한 거래 중심과 방향을 유지하며, 응답을 교체하는 동안 이전 그래프·근거는 비운다. 전체 화면 대화상자와 초점, Esc 후 진입 제어의 초점 복귀를 재검증했다.
- **P2-03 동일 게시물 대체 제공 표시** 해결. 보관된 `efd1c56` 빌드의 산업 그래프는 같은 논리·물리 게시물의 실제 `stale: true` 응답을 받고도 경고를 표시하지 않았다. 최종 후보는 A를 기대 참조로 보낸 후속 GET 한 건의 `200`, 동일 ID, `no-store`, `stale: true` 응답 직후 경고를 표시한다. 추가 기준 GET과 409는 관측되지 않았다. 목록·상세·검색에서 채택된 응답의 교체·제거, 함께 남은 정상·대체 응답, 취소된 응답의 늦은 도착은 브라우저 제어 회귀로 확인했다.

이번 후보에서 Python 485개, Backend 집중 108개(기존 Event HTTP 18개 포함), Vue 37개가 실패·skip 없이 통과했다. Mac ARM64에서 Vite와 정적 서버 각각으로 실제 HTTP와 제어 브라우저 회귀를 실행했다. Linux ARM64에서는 읽기 전용 UID/GID 10001의 PySpark 없는 Backend로 동일 출처 Topic·Event HTTP를 확인했다. A01 API, S01 저장 계약, 기존 Event 생성 타입 및 P0 판정을 유지한다.

전체 화면 가로 편차, 간선 직접 키보드 선택, Vue Flow 옵션 API 사용 중단 예고, DTO 달력 날짜 검증은 기존 비차단 항목이다. 실제 데이터·AI, 운영 AMD64, Linux 브라우저, 전체 무캐시 이미지 빌드, 대규모 보관 및 장시간 부하는 미검증으로 유지한다.

`main`과 `origin/main`은 `c1e2935`다. 후보는 7커밋 앞서며 fast-forward 가능하다. 이번 판정은 리뷰 문서 네 파일에 미커밋 상태로 남겼다. 기존 보류 이력, 사용자 설계 보드, S01 검토 문서 세 파일과 기존 worktree를 보존했다.

## D01a 실제 데이터 전환 준비

`docs/d01-source-readiness`의 기준은 A02가 통합된 `81dde1d`다. 개발자가 승인한 원천은 정책브리핑 정책뉴스와 한국은행 2020년 전국 생산자가격 통합대분류 실측표다. 진행률 18/24와 기존 P0 판정을 유지한다. 문서 커밋 메시지는 `docs(data): record D01 source readiness`다. [승인 범위·실행 조건](D01_SOURCE_READINESS.md)

- 정책뉴스의 기존 Bronze·Silver와 Pending 11건·125건을 읽기 전용으로 대조했다. 계정 일일 1,000회 이용 신청 완료와 별도로 과거 승인 34회 중 20회 사용·14회 잔여, 11월 24일의 두 건수 미기록을 확인했다. `blocked_source_rights`·`insufficient_baseline`과 추가 호출 중단을 유지한다. [출처 등록부](SOURCE_REGISTRY.md#d01a--실제-데이터-전환-준비) · [문의 최종본](POLICY_NEWS_INQUIRY.md)
- 2020 XLSX의 SHA-256과 12개 시트, 상품코드 33개 및 거래 셀 1,089개를 확인했다. `python3 -B -m analysis.industry`의 표 전체와 A 기준 1·2홉 출력을 각각 기존 JSON과 비교해 바이트 일치를 확인했다. 2021~2024년 연장표는 공식 게시물·첨부 목록만 확인했다. [원본과 후속 검토](D01_SOURCE_READINESS.md#한국은행-2020년-실측표와-산업-프로파일)
- README, 출처 등록부, 기관 문의, 운영 전환 설계, I01 실행 문서 및 이 장부에 현재 상태를 반영했다. 신규 D01 문서에 실제 프로필 변경 경계, 상품 프로파일 33개 구성 계획 및 D01b~D01d의 단계별 수용 기준을 기록했다. 이번 검증은 읽기 전용 원장·원본 대조, 기존 변환 재현, Markdown 변경 범위와 링크 확인을 사용했다. 코드 회귀 재실행과 실제 API·자료 취득·AI 실행은 이번 문서 작업의 검증 범위 밖이다.

다음은 문의 발송 승인과 제공기관 회신, 과거 조회 복구·호출 범위 승인이다. 실제 입력·산업 프로파일과 권리 정책은 별도 승인을 받고, D02 품질 수용 뒤 실제 화면 활성화를 결정한다.

## D01 실제 데이터 파이프라인과 Cron 준비

`feat/real-pipeline-automation`은 `0998404`에서 분기했다. 앞선 미리보기의 변경을 별도 worktree로 복사해 원래 브랜치와 검토 파일을 보존했다. 독립 Job, 승인 실제 분석·웹 선택, Silver 체크포인트 복구, Cron 연결, 소스 파일을 포함하는 레지스트리 이미지 구성 및 검증 인계를 분리했다. 전체 마일스톤 18/24와 기존 P0 상태를 유지한다. [파이프라인 실행 및 복구](REAL_PIPELINE_OPERATIONS.md) · [이미지 인계](../infra/ops/README.md)

| 검증 | 결과 |
| --- | --- |
| Python | Mac ARM64 기존 JVM·런타임에서 Collector·Spark·Analysis·AI·Backend 전체 557개 통과. 실패·skip 0개. 기존 OpenTelemetry 경고 1개와 PySpark UDF 경고 2개가 있었다. |
| Vue·HTTP | Vue 39개, 기본 DEMO 비활성 정적 빌드 통과. 합성 실제 게시물과 로컬 CUDA 응답 대역을 사용한 정적 서버·Chrome에서 Topic 목록, null 시계열, 문서 검색 3건과 기존 Event 홈을 확인했다. 기존 Event OpenAPI와 생성 타입 및 공개 HTTP 계약을 보존했다. |
| 자동화 종단간 | `tests.operations_scenario`의 합성 Bronze 3건을 실제 로컬 Spark·FAISS에 입력했다. GPU 차단 상태에서도 기존 합성 완료 벡터로 코어를 게시했다. 변경이 없는 실행에서 Job 7개를 재사용하고 Spark를 추가 제출하지 않았다. 손상된 합성 F01 교환 파일을 유지한 채 같은 G01의 새 스냅샷과 정확한 신규 F01·S01 게시물을 검증했다. 루프백 Topic HTTP는 200과 `no-store`를 반환했다. |
| 운영 구성 | `bash infra/ops/check_compose.sh`의 두 Compose 정적 검사와 Cron 래퍼·종료·마운트 검증을 통과했다. 운영 런타임은 `linux/amd64`로 명시한다. 이 검증에서는 실제 이미지를 빌드하거나 실행하지 않았다. |
| 원본 보존 | 이전 보존 목록의 파일 해시 83개가 일치했다. 기존 11건 Silver와 checkpoint의 읽기 전용 교차 검증을 별도로 수행했다. 125건 과거 감사 Silver는 당시 컨테이너 절대 경로에 고정돼 있다. |

복구 검증에서 재내보낸 스냅샷과 기존 FAISS 물리 게시물의 원본 해시가 다르면 정확하게 결합할 수 없음을 재현했다. 같은 논리 ID에서도 신규 스냅샷의 정확한 증거가 있어야 물리 게시물을 재사용한다. 새 증거는 별도 물리 게시물로 검증하고 이전 사본을 보존한다. [검색 증거 계약](../contracts/search/topic_faiss_v1.md)

AMD64 이미지 빌드·레지스트리·Compose 재기동·서비스별 장애 주입과 실제 A5000/실데이터 처리는 운영 검증 단계다. 정책뉴스 실제 입력 136건의 권리 상태, 추가 호출 중단, 공식 산업 프로파일의 정의·대표 상품 및 이용 범위 확인, 게시 시간축 기준선은 후속 승인·증거가 필요하다. Mermaid는 문서에 추가했으며 이 작업에서 렌더링을 실행하지 않았다.

## 실제 파이프라인과 Cron 개발 수용 검토 후 수정

기준 후보 `564ace7e2d0cec72be2da5e6a4070e6778116a57`에서 개발 수용을 보류한 여섯 건을 같은 작업 브랜치에서 수정했다. 기준 후보의 독립 회귀는 Python 557개, Vue 39개가 통과했으며 아래 결함은 별도의 실패 재현으로 확인했다. 기존 18/24 및 P0 판정은 유지한다. [개발 실행 계약](REAL_PIPELINE_OPERATIONS.md#독립-검토-후-확정-경계) · [배포 인계](../infra/ops/README.md)

| 결함 | 수정 전 재현 | 수정 후 검증 |
| --- | --- | --- |
| 01 권리와 실행 확정 | 권리 확인 뒤 정책을 철회해도 제목·설명의 합성 소켓 쓰기와 Bronze 게시가 발생했다. | 소켓 쓰기와 두 Bronze 게시 경계에서 현재 정책을 확인했다. 정책을 철회한 경우 전송과 저장이 차단됐다. 정상 전송은 응답 대기 전에 잠금을 해제하고 반환 벡터 저장 권리를 별도로 검증했다. |
| 02 독립 기원 | 기원 필드만 철회하면 기존 Catalog는 활성 Topic을 유지했고, 같은 입력에서 새 Catalog는 활성 Topic을 만들지 않았다. | 현재 근거가 부족한 Topic을 재평가하고 충분한 근거가 있는 유효 Topic의 ID를 유지했다. 합성 G01·F01·S01에서 철회 직후 기존 정확 참조를 차단하고 HTTP 503을 확인했다. |
| 03a Silver | 완료 표지와 Bronze 로그가 그대로면 손상된 Parquet를 새 완료 상태로 채택했다. | 결과의 실제 해시와 체크포인트를 대조했다. 기존 Silver의 합성 사례를 Spark로 재생해 별도 검증 증거를 만들고 정상과 변조를 구분했다. 원본 및 체크포인트는 그대로 뒀다. |
| 03b·03c 게시 복구 | F01의 별도 읽기 증거만 지우면 교환본이 재사용됐다. 마지막 시도 직후 중단하면 정상 Topic Input이 있어도 복구를 차단했다. | 증거가 없거나 불일치한 교환본을 건너뛰고 같은 논리 세대의 새 경로를 사용했다. 정확한 정상 Topic Input은 재실행 없이 완료로 대조했다. 손상된 출력은 기존 재시도 횟수에서 차단했다. |
| 04 수동 캡처 | I01이 포함된 자동 캡처를 수동 Serving·검색 내보내기가 찾지 못했고, 캡처가 존재하는데도 오류가 발생했다. | I01 활성·비활성·장애 조건에서 공통 G01 참조를 재사용했다. 공통 상위 입력이 바뀌면 차단했다. 합성 종단간 실행에서 수동 두 Job이 기존 게시물을 재사용했다. |
| 05 Web 빌드 입력 | 전용 허용 목록에 해당하는 파일에서 Topic OpenAPI를 열 수 없어 스키마 생성이 실패했다. | 동일 허용 목록 검증으로 Event와 Topic 스키마 생성·타입 검사·정적 빌드가 통과했다. 생성 타입은 기존 파일과 바이트 단위로 일치했다. |
| 06 Cron 종료 | 기동 Job의 3초 정리가 끝나기 전에 성공했다. 기동·정기 Job의 종료 시간 초과가 성공으로 기록됐다. | 기동·정기 Job의 정리를 기다리고 제한 시간 초과는 124를 반환했다. 강제 종료는 프로세스 그룹으로 전달하고 다음 기동에서 영속 실행을 대조한다. |

Mac ARM64 기존 JVM·Spark와 로컬 루프백에서 전체 Python 584개가 통과했다. 기존 의존성 경고 4개가 있었으며 실패·skip은 0개다. Vue 39개, 타입 검사, 정적 빌드, 두 Compose 설정 검사가 통과했다. Web 이미지 컨텍스트의 생성·빌드 검증은 API 회귀 테스트에 필요한 HTTP 예제가 있는 전체 소스 검사와 별도로 실행했다. 합성 종단간 실행에서 GPU 미준비 중 Silver 처리, 기존 Job 7개 재사용, 수동 Serving·검색 내보내기 재사용, F01 교환 사본 복구, Topic HTTP 200과 현재 권리 철회 차단을 확인했다.

데이터 서버 및 GPU Compose 설정, 기본 포트·볼륨·UID/GID·45초 종료 유예를 유지했다. 배포 인계의 수동 실행 예시에 마운트 검사를 반영했다. 실제 이미지 빌드, 운영 컨테이너 및 서버, CUDA GPU와 정책뉴스 호출은 검증 대기다. 미확인 권리와 수집 중단 상태를 유지한다.

## 실제 파이프라인 잔여 차단 결함 수정

`feat/real-pipeline-automation`의 기준은 `52be130f237f592508a5315111bc658273d477d5`다. 독립 검토에서 02·03a·03c·04·05의 기존 계약을 확인했다. 다음 세 실행 경계의 로컬 합성 재현을 근거로 수정 범위를 한정했다.

| 결함 | 기준 후보의 실패 재현 |
| --- | --- |
| 01 수집 완료 | Bronze 확정 뒤 권리가 만료돼 Collector 완료 파일이 생성되지 않았다. 권리 복원 후 같은 슬롯에서 완료 파일이 여전히 없는데도 `succeeded/recovered_artifact`를 기록했다. 합성 요청은 총 1회였다. |
| 03b 독립 인덱스 | 최초 색인은 성공했다. 정확한 Parquet 읽기 증거만 지우자 독립 `index`가 `0 / skipped / verified_completion`을 기록했다. S01은 증거를 확인해 그 참조의 검색을 차단했다. |
| 06 종료 | 실제 Cron 래퍼와 Job 실행기를 연결했을 때 정기 Job의 3초 정리와 기동 Job의 8초 정리가 중단됐지만 Cron은 `0`을 반환했다. 준비 검사 중 종료 요청을 받은 실행기도 자식을 시작하고 시도 1회를 기록했다. |

- 01은 기존 요청·응답, 정확한 슬롯·시도, Bronze 바이트 및 현재 권리를 대조한다. 권리 만료 중에는 차단했고, 복원 뒤 반복 중단에서도 기존 증거를 유지했다. 정식 Collector 완료 파일을 게시하고 다시 읽은 다음 상위 Job이 성공했다. 증거 부족과 동일 건수의 변조 Bronze를 거부했다. 동일 슬롯의 합성 외부 요청은 총 1회였다. [수집 복구 회귀](../tests/test_operations_collection_recovery.py)
- 03b는 독립 index에서 유효한 완료를 재사용하고, Parquet 증거를 잃으면 코드 `75`를 남긴다. S01은 같은 게시물의 코어를 유지하고 검색을 차단했다. 동일 G01의 검증된 새 교환본과 물리 인덱스를 만들고, 손상 사본을 보존한 채 S01의 새 참조와 검색 순위·점수를 검증했다. [독립 색인 회귀](../analysis/tests/test_operations_exchange_recovery.py) · [합성 종단간 시나리오](../tests/operations_scenario.py)
- 06은 Cron의 실제 SIGTERM을 기준으로 Job 마감 24초와 Cron 마감 30초를 공유한다. Compose 유예 시간은 45초를 유지한다. 기동·정기 Job의 8초·3초 정리 완료, 강제 종료와 `124`, 하위 Job의 직접 `143` 실패, 종료 중 미기동 작업의 시도 보존을 확인했다. 추가 합성 검토에서 Cron의 SIGTERM이 실행 기록 저장과 겹치면 자식이 시작됐고, 일시 정지된 실행기를 강제 종료한 뒤 별도 자식 그룹이 남는 것도 재현했다. 종료 표지 선게시와 같은 세션의 그룹 정리로 두 경우를 막았다. 끊긴 실행은 다음 기동에서 동일 실행 ID의 새 시도로 복구했다. [실제 Cron·실행기 연결 회귀](../tests/test_ops_container_entrypoint.py) · [배포 시간 계약](../infra/ops/README.md#기동과-복구)

Mac ARM64 로컬 환경에서 전체 Python 622개, 집중 회귀 96개가 통과했다. 실패와 skip은 0개이며 전체 실행에 기존 FastAPI·PySpark 경고 4개가 있었다. Vue 39개와 타입 검사, 두 Compose 설정 검사도 통과했다. A01 공개 API, Event·Mock 경로, 기존 P0 및 마일스톤 18/24 판정은 유지한다. 실제 Linux AMD64 이미지 빌드와 컨테이너 실행, A5000, 정책뉴스 추가 호출과 이용 권리 해제는 검증 대기다. 개발 수용과 `main` 통합은 별도 판단이다.

## 완료 권리 확정과 Cron 종료 경계 재검증

`feat/real-pipeline-automation`의 기준은 `bf0b17e6352795df01b23bdedb105ba6dad464a2`다. 기존 02·03a·03b·03c·04·05의 수용 판정과 마일스톤 18/24, P0를 유지한다. 잔여 결함 재현과 수정은 다음과 같다.

| 결함 | 수정 전 재현 | 공통 경계 검증 |
| --- | --- | --- |
| 01 Collector 권리 | 완료 파일 게시 후 중단하고 기존 Bronze를 동기화하는 중 권리를 만료시키자 `0 / succeeded / recovered_artifact`를 기록했다. | 기존 만료 재현은 `78 / blocked / collection_recovery_rights_unavailable`로 끝났다. 최초 완료, 누락 복구, 재사용, 상위 원장 복구에서 원천 Writer·권리 공유 잠금과 확정 직전 유효 기간 검사를 적용했다. 합성 외부 요청은 같은 슬롯에서 총 1회였고 과거 완료 파일을 보존했다. |
| 06a Cron 마감 | 설정 검사 `supercronic -test` 중 SIGTERM을 보내면 실제 30초 한도를 넘긴 32.03초에 `0`을 반환했다. | 설정 검사부터 같은 마감을 사용한다. 정상 신호 처리, 응답 없음, 리더만 종료된 합성 경로를 검증했다. 독립 재현은 실제 30초 설정에서 29.98초에 `124`를 반환했고 새 Job을 시작하지 않았다. |
| 06b 프로세스 그룹 | 그룹 리더 회수 직후 또는 자식 생성 직후 실행기를 정지시키자 `124` 이후에도 자식이 계속 실행됐다. | 래퍼가 자신이 시작한 세션의 살아 있는 그룹을 찾아 정리했다. Linux는 pidfd를 연 뒤 소속을 대조한다. 다른 세션과 이미 회수한 독립 세션에는 신호를 보내지 않았고 다음 기동은 같은 실행 ID를 사용했다. |

별도 컨텍스트에서 Collector와 종료 수정을 독립적으로 다시 검토했다. 스케줄러가 먼저 실패하면 기존 실패 코드로 정리를 시작해야 하는 경계와, 작업 리더가 `0`을 반환해도 자식이 살아 있으면 Job 완료가 미확정인 경계를 추가로 재현했다. 실제 래퍼·실행기 연결 회귀에서 두 보완과 기존 3초·8초 정리, `143`·`124` 구분, 종료 중 새 시도 방지를 확인했다. [실행 경계 문서](REAL_PIPELINE_OPERATIONS.md#완료-확정과-종료의-공통-경계) · [배포 인계](../infra/ops/README.md#기동과-복구)

최종 Mac ARM64 회귀는 Python 전체 645개, 집중 119개, Vue 39개와 타입 검사가 통과했다. 전체 Python 경고는 기존 4개였고 실패와 skip은 없었다. 기존 Linux ARM64 이미지에 후보 코드와 테스트를 읽기 전용으로 연결해 UID/GID 10001, 네트워크 없는 환경에서 프로세스 종료 회귀 34개가 통과했다. 이 실행은 새 이미지를 빌드하지 않았다. 두 Compose 정적 검사와 합성 Spark·FAISS·S01 HTTP도 통과했고, 변경 없는 Job 7개 재사용, 동일 G01 검색 복구와 기존 권리 차단을 확인했다. 이번 범위의 독립 검토에서 남은 병합 차단 결함은 확인되지 않았다. 새 이미지 빌드, 실제 AMD64 운영 Compose와 GPU 실행, 정책뉴스 호출은 미검증이며, `main` 통합은 별도 단계다.
