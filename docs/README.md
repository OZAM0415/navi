# NABI 기술 문서

운영 기준은 [v0.0.3](../infra/ops/RELEASE_0.0.3.md)의 `b68a0bbc8b5345cf4c852076250608b486340959`다. 다음 목표는 **v0.0.4 Data Foundation**이다. DF01 원천 프로파일링과 DF02 공통 문서 계약 설계는 완료했다. DF03 정책뉴스 부제목은 [로컬 검증을 마치고 병합 전 검토 중](DEVELOPMENT_STATUS.md#df03-정책뉴스-부제목)이다. DF04~DF08은 계획 단계다. **GAL 운영 수집은 비활성**이다.

## 권장 읽기 순서

| 순서 | 문서 | 확인할 사항 |
|---|---|---|
| 1 | [프로젝트 개요](../README.md) · [제품 요구사항](01_PRD.md) · [개발 규칙](../AGENTS.md) | 비공개 연구 범위와 P0·개발자 수용 기준 |
| 2 | [아키텍처](02_ARCHITECTURE.md) · [실제 운영 경로](REAL_PIPELINE_OPERATIONS.md) | 현행 자동·단발 작업, 저장·추론·게시 경계, 목표와의 차이 |
| 3 | [v0.0.4 계획](NABI_0.0.4_PLAN.md) · [DF01 실측](DF01_GAL_PROFILING.md) | 작업 의존 관계와 파일 가용성의 한계 |
| 4 | [정책뉴스](SOURCE_REGISTRY.md#policy-news) · [GAL](SOURCE_REGISTRY.md#gdelt-gal) · [목적별 이용 범위](SOURCE_REGISTRY.md#목적별-이용-범위) | 운영자 확인 사항과 소스별 필터 |
| 5 | [데이터 명세](03_DATA_SPEC.md) · [현행 Silver](../contracts/silver/bronze_to_silver_v1.md) · [공통 문서 계약](../contracts/silver/document_v2.md) | 계층별 소유권, 소스 필드·시간·키·개정·벡터 재사용 |
| 6 | [DF02 영향·이행·시험](DF02_DOCUMENT_CONTRACT.md) · [ADR 0017](adr/0017-document-contract.md) | 승인한 설계와 후속 검토 사항, 롤백, 산업표 독립 조회 |
| 7 | [의사결정](DECISIONS.md) · [로드맵](06_ROADMAP.md) · [개발 장부](DEVELOPMENT_STATUS.md) | 승인 범위, 기존 마일스톤, 검증 증거와 미실행 항목 |

## 영역별 기준

- **수집과 저장** — [Collector](../collectors/README.md) · [Bronze v1](../collectors/docs/initial-plan.md) · [원천 준비](D01_SOURCE_READINESS.md) · [비공개 분석 범위](adr/0016-source-scoped-private-analysis.md) · [과거 정책 계약](RIGHTS_INPUT_V1.md)
- **분석** — [알고리즘 개요](04_ANALYSIS.md) · [AI 입력](../contracts/ai/embedding_v1.md) · [Topic Input](../contracts/input/topic_input_v1.md) · [후보](../contracts/topics/candidates_v1.md) · [자동 Catalog](../contracts/topics/catalog_v1.md) · [단발 R01b](../contracts/topics/catalog_v2.md)
- **게시와 조회** — [Gold](TOPIC_GOLD.md) · [한국은행 표](../contracts/industry/bok_2020_v1.md) · [산업 매핑](TOPIC_INDUSTRY.md) · [검색](TOPIC_SEARCH.md) · [Serving](TOPIC_SERVING.md) · [API/UI](05_API_UI.md) · [Topic API](TOPIC_API.md) · [화면](TOPIC_DASHBOARD.md)
- **실행과 이전 계획** — [운영 인계](../infra/ops/README.md) · [Job 실행 계약](../contracts/operations/job_execution_v1.md) · [v0.0.3 계획](NABI_0.0.3_PLAN.md) · [이전 조사](NABI_0.0.3_REVISION.md). 과거 릴리스 문서의 상태 표현은 작성 시점 기준이다.
