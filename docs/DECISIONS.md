# 의사결정 원장 — D01~D32

아래 32개 방향은 승인되었다. 개별 모델, 라이브러리 버전, 수치·스키마·경로의 세부 구현은 문서에 제안으로 명시한 경우 검증/승인 전 확정하지 않는다. D23/D24는 외부 포트포워딩을 철회한 최신 결정이다.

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
