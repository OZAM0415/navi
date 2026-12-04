# 개발 로드맵 및 테스트

## 권장 저장소 구조
```
collectors/       # source adapters
schemas/          # versioned contracts
jobs/batch/       # historical processing
jobs/streaming/   # streaming processing
analysis/         # topic, sentiment, graph inference
api/              # FastAPI
web/              # Vue 3
infra/            # local and cluster config
orchestration/    # Airflow DAGs
tests/            # unit/integration/fixtures
```

## 단계별 작업
| 단계 | 작업 | 완료 기준 |
|---|---|---|
| 0 | 환경 조사 및 GDELT 샘플 탐색 | 실제 필드, 용량, 이용조건, 수집 방법 문서화 |
| 1 | GDELT 수집기 + Kafka + Bronze | 신규 파일 수집, 중복 실행 테스트, 오류 격리 |
| 2 | Silver 정제 및 과거 배치 | 1일치부터 시작, 기준선 생성, 품질 리포트 |
| 3 | Structured Streaming | 이벤트 재생으로 급상승 탐지, checkpoint 복구 |
| 4 | YouTube 및 커뮤니티 | 허용된 API 연동, 스냅샷 및 댓글 정제 |
| 5 | 산업 지식 그래프 | 산업 분류 매핑, 근거 있는 관계, 3-hop 조회 |
| 6 | AI 추론 및 여론 분석 | 구조화 결과 검증, 근거 없는 관계 가설 처리 |
| 7 | API 및 Vue UI | 트렌드 선택부터 관계 근거 확인까지 E2E |
| 8 | 분산 성능 및 사례 검증 | 로컬/클러스터 비교, 재처리 및 검증 리포트 |

## 테스트
- 단위: 파서, 중복 키, 시간 변환, 기준선, 점수, 그래프 검증.
- 통합: Kafka 재전송, Spark checkpoint 재시작, 저장소 upsert, 늦은 이벤트, API 계약.
- E2E (End-to-End): fixture 이벤트 → 트렌드 탐지 → 산업 그래프 → UI 근거 확인.
- 장애: API 429/5xx, 잘못된 JSON, 저장소 중단, LLM timeout, 재시도 후 복구.
- 성능: 실제 데이터 용량과 서버 자원에 맞춰 입력량을 증가시키고 처리 시간, shuffle, 메모리, backlog를 기록한다. 합성 부하 데이터는 실제 데이터와 구분한다.

## 첫 Codex 요청
AGENTS.md와 docs 전체를 읽고 현재 저장소와 실행 환경을 조사해. 단계 0부터 진행하되 실제 GDELT 파일 샘플을 확인하고 수집 가능 필드, 데이터 크기, 갱신 주기, 중복 처리 방법을 정리해. 확인 후 최소 수집기와 fixture 기반 테스트를 작성해. 다른 기능은 아직 구현하지 말고 변경 파일, 실행 방법, 테스트 결과, 미확인 사항을 보고해.
