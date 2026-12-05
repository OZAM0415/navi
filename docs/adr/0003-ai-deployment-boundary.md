# ADR 0003 — AI 개발·운영 환경 분리

## 승인 근거

2026-12-05 Spark Streaming 병합 및 AI 추론 개발 지시에 따라 승인했다. D07, D22, D25와 D30의 방향과 수용 기준을 유지한다.

## 결정

- Mac M4의 Git 저장소를 소스의 기준으로 사용한다. API, 모델 로딩 코드, 이미지·Compose, 테스트와 배포 파일을 작성한다. Mac 검증 범위는 Mock과 별도 승인한 CPU 추론이다.
- 개발자가 Ubuntu 24.04 LTS / RTX A5000 서버에 SSH로 접속하고 운영 점검, 설치, 승인된 파일 전송, Docker 빌드, 가중치 준비, GPU 기동과 검증을 직접 한다. 운영 서버는 승인된 소스를 실행하며 소스 편집과 Codex 실행은 Mac에서 수행한다. Codex의 원격 접속·명령·전송·운영 설정 변경은 작업 범위 밖이다.
- Windows VMware Linux VM는 Collector, Spark Standalone, Streaming/Batch, Bronze/Silver/Gold, FAISS, FastAPI, Vue를 운영한다. 임베딩 요청은 별도 소비자가 사설 경로로 전송한다. Silver와 Collector는 추론 서비스 가용성에 의존하지 않는다.
- 초기 모델은 BGE-M3 Dense다. Sparse, ColBERT, Reranker, LLM, RAG는 후속 범위다. CUDA 운영 실패는 준비 상태에 표시하고 CPU는 명시적 분리 모드로 관리한다. 정책뉴스의 권리 확인 전에는 실제 데이터가 서버로 넘어갈 수 없다.

## 적용과 검증

사설 접속 경로는 개발자가 승인된 호스트 주소·VM 반환 경로·방화벽을 확인한다. 모델 가중치는 고정 revision의 영속 볼륨에서 재사용한다. P0-05는 실제 A5000 실행, 문서 벡터 및 사건 ID가 확인될 때 수용한다. Mac Mock 검증, A5000 합성 문장 결과, 실제 수집 문서 결과는 각각 별도 근거로 기록한다. [배포·검증 가이드](../../infra/ai/README.md)
