# 의사결정 원장

## v0.0.4 개발 기준

2026-12-15 개발자 승인으로 [ADR 0017](adr/0017-document-contract.md)을 **Accepted**로 기록한다. Bronze v1 봉투 재사용, Silver v2와 독립 체크포인트, [수집 정책](SOURCE_REGISTRY.md#v004-수집-범위), 기존 제목 임베딩 유지와 산업표 독립 조회 방향을 채택했다. [공통 문서 계약](../contracts/silver/document_v2.md)은 개발 기준이며 [구현 세칙](DF02_DOCUMENT_CONTRACT.md#구현-전-검토-체크리스트)은 단계별로 검증한다. D39와 기존 v1의 운영·복구 계약은 유지한다.

## 기존 결정

D01~D32는 기존 릴리스까지 적용한 승인 기록이다. [v0.0.3 개정 결정](#v003-개정-결정)은 향후 적용할 범위와 선행 판단을 기록한다. 모델, 라이브러리 버전, 수치·스키마·경로의 세부 구현 제안은 실험 및 구현 승인 후 확정한다. D23/D24는 사설 접근과 인터넷 포트포워딩 금지의 기준이다.

| ID | 확정 방향 | 범위 및 비고 |
|---|---|---|
| D01 | 산업 영향 탐색 중심 | 실시간 트렌드 기반; 예측은 미래, 인과/투자 추천 아님 |
| D02 | 사회적 이슈·산업 동향 중심 | Topic이 핵심이며 구체적 Event는 보조 분석이다. 기존 Topic 매칭과 신규 Topic 발견을 설계하고 키워드는 보조 근거로 사용한다. 최초 사건 중심 결정과 전환 근거는 ADR에 기록한다. [ADR 0004](adr/0004-topic-centered-analysis.md) |
| D03 | 개인 연구·학습 | 단일 사용자, 비상업, 외부 공개·회원가입 없음; 출처 권리 준수 |
| D04 | 대한민국 중심 | 국내 산업과 관련된 해외 사건 포함; 국가·언어·산업 코드 |
| D05 | 준실시간 | 수집 5~15분 기본 목표(원천별 조정), 스트리밍 60초, 신규 사건 15분, 화면 30초 목표; 추후 단축 |
| D06 | 파일 기반 저장 | Bronze JSONL, Silver/Gold Parquet, serving JSON; DuckDB/SQLite 필요시, 장기 MariaDB |
| D07 | 고성능 사전학습 AI | A5000 활용, BGE-M3 우선 검증, reranker/LLM 후보; CPU 대체 또는 대기 |
| D08 | 독립 GPU 서버 | 내부 API, 모델 버전, 배치 요청, 장애 시 수집 유지 |
| D09 | 사건 생명주기 | 안정적 event_id, emerging/rising/active/declining/dormant/reactivated, 이력, 장기 병합·분할 계보 |
| D10 | 가중치 트렌드 점수 | 초기 40% 규모/25% 증가/15% 다양성/10% 지속/10% 최신성; 소표본 보정, 정규화, 기준선 부족 플래그 |
| D11 | 산업 연관 분석 | 의미 기반 산업 매핑·재순위화, 한국은행 산업연관표, 최대 2홉 초기 방향, 긍·부정 가설과 근거, 네트워크 시각화 |
| D12 | 근거 기반 RAG | 문서 ID와 코드/수치 검증, 사실/분석/추론/가설 구분, 근거 부족 시 답변 유보 |
| D13 | 장애 복구 | 체크포인트, 재처리, 백업/복원, 중복·누락/RTO/RPO 검증; 이후 분산 장애 및 HA |
| D14 | 자체 모니터링 | Spark 진행/REST, Docker/시스템/GPU/품질 지표; 후속 Prometheus/Grafana |
| D15 | 계층별 보존 | Bronze 90일, Silver·임베딩 365일, Gold·중요 장애 이력 장기, 로그 30일; 출처 권리 우선, 별도 아카이빙 계층 없음 |
| D16 | Backfill/Replay | CLI, 기간·원천별 재처리/재임베딩, live와 별도 경로/체크포인트 |
| D17 | 개인 분석 UI | 목표 메인은 이슈·트렌드 순위다. Topic 상세는 시계열·출처·문서·관련 사건·산업 그래프를 제공한다. 기존 사건 조회, 의미 검색과 필터를 유지하며 근거 RAG·북마크·가중치 설정은 후속 후보로 남긴다. |
| D18 | FAISS + NumPy | 전문 벡터 DB 제외; 정규화 FlatIP부터, 필요시 HNSW/IVF; Parquet 원본, 인덱스 재생성 |
| D19 | AI 학습 단계 | A 사전학습 모델→B NumPy/MLlib 직접 알고리즘·평가→C LoRA/QLoRA 필요시 |
| D20 | 30시간 MVP | 종단간 동작 우선, 나머지는 수개월 고도화; 기존 코드 재사용, UI Mock 병행 |
| D21 | Spark Standalone | 단일 호스트 Compose Master/Worker, 후속 물리적 분산 |
| D22 | 장비 역할 | Windows의 VMware Ubuntu VM 한 대(8 vCPU·20 GiB)에서 데이터 처리·조회, Mac M4 24 GB 개발, RTX A5000 별도 추론. Worker 확장은 후속 검토. [확정 운영 구성](../infra/README.md#데이터-처리-vm-준비) |
| D23 | 사설 통신 | LAN 및 학원-자택 VPN, 웹 포트포워딩 철회, 허용 장비만 접속 |
| D24 | 초기 웹 보안 범위 | 사설 LAN/VPN HTTP, HTTPS/자체 로그인 제외; 인터넷 직접 노출 금지, 방화벽 제한 |
| D25 | 기존 WireGuard | Windows에 설치·설정 및 VM 라우팅 검증; 필요시 VM 직접 연결 후보 |
| D26 | 체계적 개발 관리 | GitHub Private monorepo, AGENTS, ADR, 버전/계약 고정, 테스트, Compose Profiles, 수동 배포, CI/CD 후속 |
| D27 | 계층별 품질 | Python/Spark 검증, quarantine, 기본 lineage, 품질 지표; 전문 도구 제외 |
| D28 | 정량 평가 | 직접 실험, benchmarks에 버전·데이터·측정 기록; MLflow는 학습 후 |
| D29 | 호환성 우선 | 검증된 버전 고정, ARM64/AMD64/CUDA, 서비스별 독립 의존성, 최신 기술 후속 |
| D30 | MVP 성공 기준 | REQUIREMENTS의 10개 항목 전부 목표; RAG/물리 분산/상세 모니터링 후속 |
| D31 | 제한적 자율 Codex | 구현/수정/테스트/문서 자율, 핵심 변경·신규 라이브러리·계약·삭제·푸시 승인, 학습 설명 필수 |
| D32 | 기존 프로젝트 통합 | 전수 조사→차이 비교→유지/개선/신규/제거 분류→계획→승인→개발 |

ADR 신규 기록 예시: `docs/adr/0001-<slug>.md`: 상태/날짜, 관련 D ID, 문제, 대안, 선택, 근거, 영향, 검증, 승인. 기존 ADR과 번호 충돌 시 조정한다.

## Topic Gold 세부 결정

개발자가 승인한 G01-D01~D06은 [ADR 0005](adr/0005-topic-gold.md)와 [Topic Gold v1 계약](../contracts/gold/topic_trends_v1.md)에 기록한다.

## Topic 산업 매핑 세부 결정

개발자가 승인한 I01-D01~D04는 [ADR 0006](adr/0006-topic-industry-mapping.md)과 [Topic 산업 매핑 v1](../contracts/industry/topic_mapping_v1.md)에 기록한다.

## Topic 검색 세부 결정

개발자가 승인한 F01-D01~D04는 [ADR 0007](adr/0007-topic-faiss-search.md)과 [Topic FAISS v1](../contracts/search/topic_faiss_v1.md)에 기록한다.

## Topic HTTP 세부 결정

개발자가 승인한 A01-D01~D05는 [ADR 0010](adr/0010-topic-http-api.md)과 [Topic HTTP v1 계약](../contracts/api/topic_v1.md)에 기록한다.

## v0.0.3 개정 결정

2026-12-11 KST 개발자 요청에서 확정한 제품과 개발 방향이다. 적용은 R01부터 별도 승인 경계를 따른다.

| ID | 채택한 방향 | 적용 범위와 상세 결정 |
|---|---|---|
| D33 | 적격 기사 1건부터 Topic, N:M 소속과 관련 Topic | D02의 제품 방향과 기존 ID 철학을 이어받는다. ADR 0004의 발견 조건 및 ADR 0012의 Candidate 분기에서 v0.0.3 대상 사항을 부분 대체한다. 배정 임계값·소속 예산·계보 키는 실제 평가 후 결정한다. [ADR 0013](adr/0013-topic-and-trend-revision.md) |
| D34 | 모든 적격 Topic의 랭킹과 최소 1시간 조회 | D05·D10의 목표·가중합을 비교 기준으로 삼는다. ADR 0005의 단일 창·점수 계약은 새 버전을 검토한다. 조회 기간은 1시간부터 지원하고 집계 해상도·Coverage는 관측 근거에 맞춰 표시한다. [ADR 0013](adr/0013-topic-and-trend-revision.md) |
| D35 | Topic 중심 제공과 산업·검색의 독립적 제공 | D11·D17·D18과 ADR 0006~0011의 근거·읽기 경계를 이어받는다. I01과 F01은 정확한 G01에서 독립 검증하고 유효한 선택 결과를 Serving에서 제공한다. Event 위치와 통합 Topic 분석 세대는 단계적으로 전환한다. [ADR 0014](adr/0014-topic-serving-and-vertical-slices.md) |
| D36 | Vertical Slice와 개발자 실제 화면 검토 | D20·D26·D28·D32의 개발 순서와 수용 증거를 구체화한다. 구현·기능 통합·현장 수용을 장부에 각각 기록한다. D30의 기존 P0 항목을 인계한다. [ADR 0014](adr/0014-topic-serving-and-vertical-slices.md) |
| D37 | 실제 벡터 비교, 사람 라벨, 평가 재현 | D19·D28의 첫 실험 단계를 구체화한다. 모델과 운영 정책 변경은 라벨·품질·비용·권리 확인 이후의 별도 결정이다. [ADR 0015](adr/0015-evaluation-and-managed-inputs.md) |
| D38 | 개발자가 확보한 자료의 업로드와 운영 추적 | D06·D13·D14·D15·D27의 저장·복구·품질 원칙을 적용한다. 권리 설정 작성, 관리 권한, 진단 보존·표시 범위를 별도로 검토한다. [ADR 0015](adr/0015-evaluation-and-managed-inputs.md) |
| D39 | 비공개 운영의 분석 범위는 운영자가 선정한 소스로 관리 | 수집 조건은 운영자가 소스 선정 시 관리한다. 일반 분석은 소스 범위, 리비전, 모델과 산출물로 검증한다. 기존 권리 기반 게시물은 해당 계약으로 읽는다. [ADR 0016](adr/0016-source-scoped-private-analysis.md) |

v0.0.3의 일상 개발과 문서 수정은 기존 `main` 작업 디렉터리에서 검토 가능한 작은 단위로 진행한다. 격리가 필요한 대규모 변경·독립 실험은 개발자가 별도 브랜치·worktree 사용을 결정한다. 로컬 검토·커밋·push·배포의 승인 경계는 루트 지침을 따른다. [로컬 작업 규칙](../AGENTS.md#로컬-작업과-git)
