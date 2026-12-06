# 불나방(NABI)

한국 및 국내 산업과 관련된 국내외 사건을 찾고, 사건에 대한 관심 변화와 산업 간 연관성을 근거와 함께 탐색하는 개인 연구·학습 프로젝트입니다. 운영 범위는 사설 LAN과 WireGuard입니다.

## 현재 상태

Collector는 정책뉴스와 합성 Bronze v1을 게시하고, Spark는 Silver·Gold와 조회용 Serving JSON을 생성합니다. Backend의 사건·트렌드·산업·FAISS 조회는 Vue 대시보드에서 확인할 수 있습니다. 실제 검증 범위와 재현 절차는 아래 문서에서 확인할 수 있습니다. [Collector](collectors/README.md) · [Backend](infra/backend/README.md) · [Vue 대시보드](web/README.md) · [AI 서비스](infra/ai/README.md) · [개발 진행 장부](docs/DEVELOPMENT_STATUS.md)

## 개발 문서

1. [개발 규칙](AGENTS.md)과 [D01~D32 결정 원장](docs/DECISIONS.md)
2. [제품 범위와 P0 수용 기준](docs/01_PRD.md)
3. [시스템·인프라](docs/02_ARCHITECTURE.md), [로컬 통합 검증과 VM 배포](infra/README.md), [데이터 계약](docs/03_DATA_SPEC.md), [출처 등록부](docs/SOURCE_REGISTRY.md)
4. [Spark·AI·산업 분석](docs/04_ANALYSIS.md), [API와 화면](docs/05_API_UI.md)
5. [30시간 일정·검증·학습](docs/06_ROADMAP.md), [설계 변경 기록](docs/adr/0002-handoff-integration.md)

Collector 실행 절차는 컴포넌트 README의 환경 조건과 사용 예시를 따릅니다. 원본 인계본은 제공된 `handoff/`에서 보존하며, 작업 기준과 실제 검증 결과는 이 저장소의 `docs/`에서 관리합니다.
