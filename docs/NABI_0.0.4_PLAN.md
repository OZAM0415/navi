# NABI v0.0.4 · Data Foundation

운영 기준은 **v0.0.3**이다. v0.0.4는 정책뉴스의 기존 처리와 운영 복구 경로를 보존하면서 공통 문서 계약과 별도 산업표 조회를 준비한다. [기술 문서](README.md) · [처리 흐름](02_ARCHITECTURE.md#v004-data-foundation-목표-아키텍처) · [DF02 검증 표](DF02_DOCUMENT_CONTRACT.md#회귀-검증-계획)

| 작업 | 상태 | 선행 관계와 개발자 확인 결과 |
|---|---|---|
| DF01 · GDELT GAL 원천 데이터 프로파일링 | Completed | 원천 프로파일링 범위. [하루 관측과 한계](DF01_GAL_PROFILING.md) |
| DF02 · 공통 문서 데이터 계약 설계 | Completed | [계약](../contracts/silver/document_v2.md) 설계·문서화·검토·승인 완료. [ADR 0017](adr/0017-document-contract.md) Accepted. 구현과 운영 적용은 후속 단계 |
| DF03 · 정책 뉴스 Collector 확장 | In Review | [#3](https://github.com/OZAM0415/navi/issues/3) · 로컬 구현·검토·합성 회귀 통과. 실제 표본·저장 및 분석 범위·운영 검증과 병합은 대기 |
| DF04 · GDELT GAL Collector 구현 | Planned | [#4](https://github.com/OZAM0415/navi/issues/4) · GAL(G) 계약에 따라 격리된 필터 검증. 운영 요청은 이용 조건 확인 후 |
| DF05 · Spark Silver v2 다중 소스 지원 | Planned | [#5](https://github.com/OZAM0415/navi/issues/5) · DF03·04의 합성 Bronze와 계약으로 진행, 소스별 최신 리비전 대조 |
| DF06 · 산업연관표 독립 조회 | Planned | [#6](https://github.com/OZAM0415/navi/issues/6) · 기존 한국은행 계약과 독립 조회 경계 확인. DF03~05와 병행 가능 |
| DF07 · 분석 파이프라인 호환성 및 성능 검증 | Planned | [#7](https://github.com/OZAM0415/navi/issues/7) · DF05 이후 기존 P와 다중 소스 입력·처리량·벡터·게시 결과 대조 |
| DF08 · 통합 검증 및 운영 배포 | Planned | [#8](https://github.com/OZAM0415/navi/issues/8) · DF06·07 결과와 운영 승인 후 전환·복구 확인 |

DF03과 DF04는 동일 계약을 소비하는 별도 작업이다. 미확인 GAL 운영 권한 때문에 정책뉴스나 산업표 검증을 막지 않는다. [기존 18/24 및 후속 수용 기록](06_ROADMAP.md#v003-마일스톤)을 유지한다. DF 번호는 구현·검증 진행 단위다. 기존 P0와 알고리즘 품질 평가 결과를 대체하지 않는다.

## 단계별 실행 계획

각 단계에서 변경 후보는 실제 구현 전에 좁힌다. 내부 작업은 허용된 입력의 ID·리비전·건수·사유를 저장 결과와 직접 대조하고 후속 화면까지 추적할 키를 남긴다. 화면이 있는 작업은 해당 단계에서 API와 Vue를 함께 검증한다. 합성 통과, 실제 자료 대조, 개발자의 웹 확인과 운영 수용은 따로 기록한다. T01~T20의 범위는 [DF02 검증 표](DF02_DOCUMENT_CONTRACT.md#회귀-검증-계획)를 따른다.

### DF01 · 원천 프로파일링

- **목적·범위** — 혼합 언어 파일의 가용성·규모·품질을 측정한다. 운영 Collector, 저장 권한 판정과 임베딩은 제외한다.
- **선행·파일·순서** — 외부 실험의 분별 기록과 `profile.json`, `profile.md`를 대조하고 [DF01](DF01_GAL_PROFILING.md)에 측정값·추정치·미확인을 구분했다. 본체 실행 파일 변경은 없다.
- **검증·완료** — 1,440개 시각, 파일별 합계와 96개 구간 분포를 대조했다. 하루 표본 범위에서 완료했다.
- **위험·복귀** — 하루 집중 패턴을 영구 규칙으로 일반화할 위험이 있다. 원 보고서를 보존하고 후속 측정은 구간을 분리한다. 운영 변경은 없다.

### DF02 · 공통 문서 계약

- **목적·범위** — P와 G의 수집 필드·시각·문서/개정 키·계보·권한·품질·읽기 경계를 정한다. 실제 스키마 적용과 마이그레이션은 제외한다.
- **선행·파일·순서** — DF01과 v0.0.3 소스를 대조한 뒤 [등록부](SOURCE_REGISTRY.md#v004-수집-범위), [공통 계약](../contracts/silver/document_v2.md), [영향 분석](DF02_DOCUMENT_CONTRACT.md), [ADR](adr/0017-document-contract.md)을 함께 검토했다.
- **검증·완료** — 상대 링크·문서 예시·설계 정합성을 확인했다. 2026-12-15 개발자가 설계를 승인했다. [단계별 검토 사항](DF02_DOCUMENT_CONTRACT.md#구현-전-검토-체크리스트)은 해당 구현에서 검증한다.
- **위험·복귀** — 채택된 개발 방향과 운영 적용을 구분한다. 전환 전까지는 현행 v1 구현과 증거가 운영 기준이다.

### DF03 · 정책 뉴스 Collector 확장

**목표와 경계** — 기존 단건·감사·운영 수집에서 [정책뉴스 허용 필드](SOURCE_REGISTRY.md#policy-news)만 확장한다. 부제목이 없어도 적격 기사를 보존한다. 스키마 적용, 과거 API 재호출, 본문·이미지 수집, 임베딩 입력 변경은 제외한다. [구현 및 검증 내역](DEVELOPMENT_STATUS.md#df03-정책뉴스-부제목)은 로컬 커밋 범위다. 실제 원천 수용과 운영 배포는 별도로 확인한다.

#### 변경 순서와 책임

1. **경로와 표본 고정** — [`policy_news.py`](../collectors/nabi_collector/policy_news.py#L134-L184)의 `_records`와 `audited_records`, [`one_slot`](../jobs/operations_collection.py#L321-L353) → [`inspect_response`](../collectors/nabi_collector/policy_news_history.py#L49-L94)가 공통으로 쓰는 `_eligible_records`가 변경 중심이다. 합성 XML로 세 경로를 비교했다. 기존 로컬 정책뉴스 XML 표본이 없어 실제 필드 형태·저장 범위 대조는 남아 있다. 응답 건수·금지 XML·`KoglType=1`·기사 ID·필수 제목·허용 URL·날짜 범위 및 중복 ID 검사를 유지한다.
2. **선택 필드 처리** — [슬롯 정제기](../collectors/nabi_collector/policy_subtitles.py)가 중첩 XML의 요소 본문과 자식 뒤 텍스트를 읽고 HTML을 한 번 해석한다. [Collector 동작과 실패 처리](../collectors/README.md#df03-부제목-관측)를 따른다. DF05에서만 비지 않은 슬롯을 LF로 결합한다.
3. **변경 근거와 호환성** — `ModifyId`·`ModifyDate`·`ContentsStatus`는 각 필드의 공식 의미와 저장 허용 범위가 모두 확인되기 전까지 기존 제외 계약을 유지한다. 이 값들에 정렬·삭제 의미를 부여하지 않는다. [`BronzeRecord.from_source`](../collectors/nabi_collector/models.py)의 봉투·출처·`NewsItemId`·문자열 payload와 기존 필수 키는 유지한다. [키 존재 규칙](../contracts/silver/document_v2.md#정제와-품질)을 채택했다. 세 필드가 이미 관측 근거를 제공하므로 별도 수집 버전·완료 파일을 추가하지 않는다. 이후 동일 키로 정제 의미가 바뀌면 명시적 버전이 필요하다.
4. **게시와 복구 대조** — `inspect_response`의 `eligible_revision_digest`는 전체 적격 payload를 사용한다. 선택 필드가 달라지면 수집 지문은 바뀔 수 있다. 이 지문은 Silver 내용 해시나 [운영 완료 참조](../jobs/operations_collection.py#L100-L112)와 용도가 다르다. 운영에서는 요청·응답 지문과 건수, 양수일 때 Bronze 파일 지문을 대조한다. 과거 증거를 새 규칙으로 덮어쓰지 않는다. [`run_collection`](../collectors/nabi_collector/runner.py)·[`CollectionStorage`](../collectors/nabi_collector/storage.py)와 `one_slot`의 실행 승인·요청 예산·게시 직전 `approval_guard`·`_verify_receipt`를 대조한다. 원장·저장기 변경은 실제 호환 결함이 확인된 경우로 한정한다.

#### 합성 Fixture 및 수용 기준

| 시험 | Fixture와 기대 결과 | 기존 검증 위치 |
|---|---|---|
| 필드와 정제 | 3개, 2번 누락, 전체 누락, 공백·태그뿐인 슬롯, 엔티티·CDATA·중첩 요소를 비교한다. 예시의 `가`와 `나 & 다`는 1·3번에 남고 Silver 예상값은 `가\n나 & 다`다. 전부 비어도 기사 유지 | [정책뉴스 단위 시험](../collectors/tests/test_policy_news.py) |
| 허용 범위 | 비허용 유형, 금지 URL, 잘못된 건수·날짜, 중복 ID를 주입한다. 본문·이미지·편집자 필드에 고유 합성 표식을 심어 payload·임시 파일·오류·로그·격리에 없는지 검사한다 | [응답 감사](../collectors/tests/test_policy_news_history.py) · [CLI](../collectors/tests/test_runner_and_cli.py) |
| 완료 복구 | 승인 없음·만료, 원천 0·필터 후 0, 양수 게시 후 중단, 이전 완료 슬롯 재시작을 분리한다. 검증된 완료 슬롯은 추가 호출 없이 재사용하고 불완전 증거는 차단한다 | [운영 수집 복구](../tests/test_operations_collection_recovery.py) · [저장기](../collectors/tests/test_storage.py) |
| 기존 리더 호환 | 기존·확장 Bronze를 [`policy_news_metadata`](../jobs/streaming/bronze_decode.py#L72)로 비교한다. v1은 기존 투영·ID를 유지해야 한다. DF05에 새 슬롯 추가·변경·제거와 과거 재생의 기대 리비전을 인계한다 | [봉투](../collectors/tests/test_config_and_models.py) · [Spark](../collectors/tests/test_spark_bronze.py) · [Silver v1과 DF05 인계 검산](../tests/test_policy_news_silver.py) |

**완료·복귀** — T01~T03·T16~T17의 Collector 구간과 기존 회귀를 통과하고, 허용된 표본의 원천 순서와 Bronze 평문·슬롯 증거가 대조되어야 한다. 표본 미확인 시 합성 결과만 기록한다. v2 최신 선택은 DF05·DF07에서 별도 검증한다. 필드 손실·민감값 포함·구 리더 불일치·재호출 위험이 있으면 공유 경로 적용을 보류한다. 이전 수집기와 원장으로 복귀하며 게시된 Bronze와 체크포인트를 다시 쓰지 않는다.

### DF04 · GDELT GAL Collector

- **목적·범위** — 한국어 적격 메타데이터와 시간별 관측 증거만 남긴다. 혼합 언어 파일 영구 저장·기사 본문 방문·모델 호출은 제외한다.
- **선행·파일** — DF01과 G 규칙. `collectors/nabi_collector/`의 신규 어댑터 후보, `sources.py`, `storage.py`, `collectors/tests/`, 운영 슬롯 연결부를 검토한다.
- **순서** — 합성 GZIP과 UTC 파일 키→제한된 요청·재확인→행 필터와 제외 집계→검증 후 별도 루트 게시→재시작 대조 순으로 구현한다.
- **검증·완료** — T04~T09·T18. 같은 슬롯에 중복 게시가 없고, 제외 원문이 남지 않으며, 파일 미확인과 정상 적격 0건이 구분되어야 한다. 운영 전 교집합 건수와 이용 조건을 확인한다.
- **위험·복귀** — 게시 지연·정규화 충돌·접근 제한을 고려한다. 해당 소스만 중지하고 검증 증거와 허용된 게시물을 유지한다.

### DF05 · Spark Silver v2 다중 소스 지원

- **목적·범위** — 같은 논리 문서 계약으로 독립 스트림을 검증한다. v1 덮어쓰기와 임베딩 모델 변경은 제외한다.
- **선행·파일** — DF03·04 합성 입력, 이행안 승인. `jobs/bronze_v1.py`의 공통 정의, `jobs/streaming/bronze_decode.py`, `bronze_to_silver.py`, `jobs/silver_snapshot.py`, `jobs/operations_pipeline.py`, `tests/silver_scenario.py`, `tests/test_operations_silver.py`.
- **순서** — 버전별 디코딩→정제·키→관측 및 격리→Pending→독립 체크포인트·배치 증거→수동·자동 완료 재사용 순으로 확인한다.
- **검증·완료** — T01~T11·T16~T17·T20. 같은 입력 범위의 P 키 일치, 소스별 입력=새 리비전+중복+격리, 최신 선택과 복구를 대조한다. 큐 등록 수와 GPU 완료 수를 구분한다.
- **위험·복귀** — 지연 관측과 배치 번호 혼합, 이중 저장 부담이 있다. 새 작성자를 멈추고 기존 Silver와 원래 체크포인트 쌍을 선택한다.

### DF06 · 산업연관표 독립 조회

- **목적·범위** — 분석 미게시 상태에서도 검증된 공식 거래표와 방향별 1·2홉을 조회한다. 연장표·자동 다운로드·AI 매핑 변경은 제외한다.
- **선행·파일** — [기존 BOK 계약](../contracts/industry/bok_2020_v1.md)과 [DF06 경계](DF02_DOCUMENT_CONTRACT.md#df06-산업연관표-독립-조회). `analysis/industry.py`, `api/app.py`, `api/service.py`, 관련 HTTP 계약·생성 타입, `web/api-proxy.mjs`, `web/src/pages/Industry.vue`, 기존 그래프 및 테스트.
- **순서** — 원본 지문과 변환 결과 검증→읽기 전용 표·경로 API→Vue 상품 선택과 원천 셀 표시→원표 대조 순으로 진행한다.
- **검증·완료** — T15. Event·Topic·GPU 없이 실제 공식 수치와 셀·단위·부호가 일치하고 자료 미확인과 거래 0이 구분되는 화면을 개발자가 확인한다.
- **위험·복귀** — 공식 수치와 AI 점수의 혼동, 원천 손상을 고려한다. 독립 보기를 중지하거나 직전 검증 표로 돌아가며 기존 매핑 게시물을 보존한다.

### DF07 · 분석 파이프라인 호환성 및 성능 검증

- **목적·범위** — P의 기존 입력·벡터·게시물을 보존하고, 새 소스가 허용된 단계까지 실제로 소비되는지 확인한다. 랭킹·군집 공식 변경과 모델 재학습은 제외한다.
- **선행·파일** — DF05 스냅샷과 소스별 목적 범위. [영향 표](DF02_DOCUMENT_CONTRACT.md#현재-구현과-변경-지점)의 `ai/contract.py`·`ai/consumer.py`·`ai/service.py`, `analysis/source_scope.py`, `jobs/embedding_pending.py`, `jobs/batch/topic_*.py`, `api/topic_profile.py`, `api/operations_status.py`, 문서 탐색 화면과 회귀 테스트가 검토 대상이다.
- **순서** — P 단독 이전/신규 경로 대조→허용된 복수 소스의 입력·GPU 요청 계약 검증→Input·후보·Catalog→G01→I01 및 F01→S01과 HTTP·Vue 대조 순으로 진행한다. 소비자 수정은 호환성에 필요한 범위만 별도 승인 후 진행한다.
- **검증·완료** — T09~T14·T16~T20. [결합 행과 후보 비교 한도](DF02_DOCUMENT_CONTRACT.md#입력-규모와-분석-한도), 동일 키·공간 재사용, 누락 파일 복구, 새 입력만 재실행, 구 게시물 읽기, `/pipeline/documents` 페이지별 소스·ID·revision·세대와 `/status`를 확인한다. 운영 비허용 G는 합성 결과와 미검증 단계를 명시한다.
- **처리량** — 실제 GAL 적격 수와 시간대별 유입량, GPU 처리량, Spark 실행 시간·메모리, Input 행 수와 Candidate 문서·비교 쌍 한도를 대조한다. 초과분은 누락 없이 지연·재개할 수 있는지 검증한다. 한도 상향을 전제하지 않으며 검증 전 GAL 전체를 운영 분석에 투입하지 않는다.
- **위험·복귀** — 새 소스가 묵시적으로 누락되거나 다른 공간이 혼합될 수 있다. 불일치 시 새 게시를 보류하고 이전 유효 프로필로 복귀한다.

### DF08 · 통합 검증 및 운영 배포

- **목적·범위** — 검증한 조합만 승인 후 배포한다. 미승인 소스 활성화, 원본 삭제, 자동 인프라 교체는 제외한다.
- **선행·파일** — DF06·07 증거와 운영자 승인. `infra/ops/README.md`, 운영 템플릿, 차기 배포 가이드, `tests/operations_scenario.py`, HTTP·Vue 검사와 [장부](DEVELOPMENT_STATUS.md).
- **순서** — 동일 릴리스 회귀→격리 환경 재기동·실패 주입→구성·데이터 경로와 복귀점 확인→승인된 범위 전환→API·화면·다음 자동 실행·복귀 훈련 순으로 진행한다.
- **검증·완료** — T01~T20 및 기존 회귀, AMD64·실제 A5000 필요 경로, 기존/신규 publication, 스케줄 잠금과 무변경 재사용, 개발자의 실데이터 화면 대조를 기록한다. 미실행 항목은 운영 수용과 분리한다.
- **위험·복귀** — 혼합 릴리스와 이중 작성자 위험을 확인하고 [이행과 롤백](DF02_DOCUMENT_CONTRACT.md#이행과-롤백)에 따라 이전 실행 환경·경로·게시 참조를 복원한다.

## v0.0.5 · Analysis Quality

향후 검토 범위는 평가 데이터셋 구축, 제목 단독과 소스별 결합 입력 비교, Topic 군집 품질, Event 탐지 정확도, 산업 매핑 정확도, GPU·Spark 성능, 분석 근거 제공과 신뢰성 평가다. 기존 품질 평가 계획을 연결하되 이번 계약으로 입력 조합·임계값·가중치·모델 변경을 확정하지 않는다.
