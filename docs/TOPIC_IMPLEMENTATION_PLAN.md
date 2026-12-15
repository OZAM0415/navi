# Topic 전환 구현 계획과 승인 항목

이후 v0.0.3의 구현 순서와 실제 화면 수용은 [Vertical Slice 계획](NABI_0.0.3_PLAN.md)을 따른다. 아래 표는 기존 Topic 전환을 계획하고 검증할 때의 기록이다.

기준 `293cdc1`. [공식 클러스터링 설계](TOPIC_CLUSTERING_DESIGN.md)가 알고리즘·실험·게시 책임의 기준이다. 이 계획은 운영 소스에 적용하기 전 검토용이다. 기존 `Event v1` 경로와 출처 권리, Coverage, P0 10개를 보존한다.

## 영역별 변경 범위

| 영역·현행 진입점 | 재사용 | 수정·신규, 계약·영향 | 선행 조건·검증·롤백 |
|---|---|---|---|
| Collector · `collectors/nabi_collector/runner.py::run_collection`, `storage.py::CollectionStorage` | 기존 읽기·완료·동일 ID 재실행 | 기존 응답·Bronze 게시와 별도 Coverage 실행 명세를 연결한다. 수집 계약의 범위를 넓히는 것은 별도 승인 사항이다. | 출처 승인 → 0·불완전·재시도 fixture → 이전 Collector와 완료 파일을 그대로 사용한다. |
| Bronze · `collectors/nabi_collector/models.py::BronzeRecord` | JSONL·수집 ID·원천·수집일 | v1 유지. Coverage와 권리 기록은 독립 경로를 사용한다. | 저장 규칙 대조 → 이전 v1 및 복구 시험 → 기존 경로를 보존한다. |
| Silver · `jobs/streaming/bronze_to_silver.py::SilverWriter`, `read_current_documents` | 리비전 최신 선택, 확정 배치, 추적 키 | v1 계속 읽기. Topic 문맥·권리 판정과 소속은 별도 조인한다. | 권리 규칙 → 리비전·두 번 처리 검증 → 기존 체크포인트와 Silver를 사용한다. |
| Embedding Pending · `jobs/embedding_pending.py::read_items`, `ai/consumer.py::PendingConsumer` | 재시도·문서/리비전 키·원자 상태 | 현재 `real`은 점검만 한다. 용도·필드 승인, 신규 상태·철회 근거를 유효 권리에 연결한다. | 권한/추론 계약 → 철회·재실행 시험 → 승인 전송 경로를 비활성화하고 기존 영속 상태를 보존한다. |
| AI inference API · `ai/contract.py::parse_request`, `ai/service.py::EmbeddingService`, `ai/model.py::load_encoder` | BGE-M3 1,024차원 및 현행 모델 공간 | 권리 승인된 실제 요청과 사용자 질의 목적을 구분하는 계약 변경 후 기존 서버를 사용한다. 모델 교체는 이 전환에 필요하지 않다. | 출처·전송 승인 → CUDA/모델 공간·요청 차단 시험 → 이전 승인 이미지와 정책을 선택한다. |
| Event Catalog · `analysis/event_catalog.py::CatalogStore`, `analysis/events.py::rebuild` | 카탈로그·ID·기존 단일 소속 정책, Vector 검사 | 기존 `event_id`와 출력 보존. 공유 적격 리비전으로 Topic 링크를 별도 계산한다. 공통 순수 연산만 회귀 검증 후 추출한다. | 기존 합성 Fixture 고정 → 이벤트 ID·직접 링크 대조 → 기존 API·포인터를 사용한다. |
| Topic Catalog · 현행 없음 | Event의 입력 정렬·inbox·세대 보호 원리 | 신규 키·다대다 관계·`vector_sum`·기여 수·보조 Event 관계·이력 스냅샷을 추가한다. | Topic 계약 → 재실행·리비전 제거·철회·병합/분리 시험 → 독립 포인터를 되돌린다. |
| Structured Streaming · `jobs/streaming/bronze_to_silver.py::main`, `jobs/event_detection.py::spark_records` | Spark 정제와 고정된 확정 파일, Event 작업의 증분 아이디어 | Topic 할당용 불변 변경 입력·결정 키·분리 체크포인트를 설계한다. Event polling과 새로운 스트리밍 작업은 별개다. | Topic 카탈로그·임베딩 feed → 입력 순서 및 재시작 검증 → Topic 소비만 중지하고 기존 Silver를 유지한다. |
| Spark Batch · `analysis/events.py::rebuild`, `jobs/batch/trends.py::select_silver` | 그룹의 모든 구성원 검사·기준 시각 스냅샷 | 별도 Topic Batch가 그룹 승격·기존 ID 재비교·Centroid 정합성·포인터를 담당한다. | 입출력·임계값·예산 승인 → 상한과 검토 후보 검증 → 기존 Event Batch를 유지한다. |
| Gold · `jobs/batch/trends.py::build_gold`, `jobs/batch/scoring.py::score_windows` | 조인·창·`trend-v1` 요소·신뢰도·결측 | Topic 관계를 별도 집계에 연결한다. 현행 점수 함수는 `event_id`로 분할하므로 순수 점수 연산 또는 명시적 키 어댑터만 재사용한다. 기존 Event 출력에 `topic_id`를 덮어쓰지 않는다. | 실제 Coverage → 0·누락·다대다 집계 대조 → 기존 Gold와 읽기 설정을 보존한다. |
| Industrial Mapping · `jobs/batch/industry_mapping.py::build_outputs`, `analysis/industry.py`, `analysis/industry_mapping.py` | 산업 코드·공급/사용 방향·부호·단위·1~2홉 | Topic ID/세대와 동일 공간 산업 프로필의 관련성을 독립 출력으로 추가한다. 공식 거래표는 그대로 읽는다. | Topic Gold·프로필 권리 → 코드·셀·관계 방향 대조 → 기존 Event 산업 Gold를 사용한다. |
| FAISS · `jobs/batch/search_snapshot.py::project`, `analysis/vector_search.py::build_index` | `IndexFlatIP`, 단위 float32, 저장과 검증 | 별도 적격성의 후보 탐색 및 사용자용 Topic index를 구분한다. 문서 벡터를 다중 소속 횟수만큼 복제하지 않는다. | 카탈로그/검색권리 → 전수 대조·세대 해시·철회 시험 → Topic 인덱스 포인터를 원래 상태로 전환한다. |
| Serving · `jobs/batch/publish_serving.py::project`, `api/serving.py::publish` | 검증된 테이블·Manifest·세대 교체 | S01은 [별도 JSONL 출력](../contracts/serving/topic_v1.md)에 하나의 G01, 선택 I01·F01 및 현재 권리를 연결한다. Event Serving 포인터는 유지한다. | Gold·산업·Index → 부분 실패 및 포인터 대조 → 최신 권리가 맞는 이전 정상 세대만 사용한다. |
| Backend · `api/app.py::create_app`, `api/repository.py::load_view` | 단일 요청 스냅샷·기존 API | 새 Topic 목록·상세·검색 경로의 스키마를 별도 승인한다. 기존 `/api/v1/events`·`/trends`와 직접 링크는 보존한다. | Topic Serving → 기존 HTTP 계약 및 오류·철회 회귀 → Topic 라우트 노출을 되돌린다. |
| Frontend · `web/src/main.ts`, `web/src/pages/Dashboard.vue`, `EventDetail.vue` | 차트·점수·근거·산업 그래프 | 실제 상태를 표시하는 Topic 메인 순위·상세로 전환한다. Event 직접 링크는 유지한다. | API 승인 및 기존 화면과 병행 확인 → 비교 화면·결측·세대 대조 → 기존 Dashboard를 선택한다. |
| 운영 자동화 · `infra/spark/compose.yaml`, `infra/README.md` | 사설 Compose·자원·보존 정책과 CLI | 안정화 후 systemd timer·기존 CLI, 단일 작성자·실패 상태·마지막 성공 시각을 연결한다. 초기는 순차 배치이며 자원 실측 후 동시 실행을 검토한다. | 통합 AMD64·권한·재부팅 시험 → 자동 실행만 중지하고 수동 재현 경로를 유지한다. |
| 시험·복구 · `tests/test_events.py`, `tests/mvp_scenario.py`, `infra/spark/verify_mvp.sh` | Event 회귀와 격리한 합성 종단간 | 신규 소속·같은 배치 반복·권리 철회·JVM 재시작·세대 오류에 대한 독립 케이스와 승인된 실자료 품질 평가를 추가한다. | 각 단계의 fixture와 권리 증거 → 기존 P0와 결과를 병행 확인 → 합성 결과를 운영 경로에 승격하지 않는다. |

## 구현과 확인 순서

1. **권리와 입력 계약.** 합성 자료에서 권리·Coverage, 임베딩 변경 입력과 별도 게시 경로를 검증한다. 실제 출처와 AI 활성화는 별도로 승인한다. [1단계 v1 구현 및 검증](RIGHTS_INPUT_V1.md)
2. **Topic 알고리즘 독립 검증.** 기존 Event 경로 옆에서 고정 카탈로그 증분 할당 및 Batch Complete-link 조건을 비교한다. 산술·정렬·시간 경계와 재시작·중복·동일 가짜 이름·리비전/철회·표류·다중 소속을 검사한다. 실제 품질 측정은 권리 승인된 데이터에서 시간 순서로 보정·검증한다.
3. **산업·FAISS·Serving과 조회.** Topic Gold와 Coverage를 맞추고, 거래 방향·부호·원본 셀, 적격 검색 결과와 참조 세대를 검증한다. Topic API·UI를 기존 Event 경로와 병행 확인한 뒤 메인 전환을 결정한다.
4. **운영 수용.** 승인된 통합 릴리스에서 개발자가 AMD64 권한, A5000, 자동 실행·멱등성·재기동을 검증한다. 정책뉴스 추가 호출은 계속 중단 상태다. 신규 작업은 승인된 출처와 시간 범위를 사용한다.

## 구현 전 승인 표

| 항목 | 권장안 | 선정 근거 | 대안 | 위험 및 영향 | 승인 필요 여부 |
|---|---|---|---|---|---|
| Topic ID·다중 소속 | 최초 Anchor 해시와 별도 링크 테이블 | 대표명 변경에도 ID 보존 | 범용 Issue 키 | 변경 시 인용·집계 연결이 변함 | 계약 승인 |
| 신규 승격 | 실험 문서 수·응집·기존 재비교를 조합한 자동 승격 | 미등록 이슈 발견과 중복 방지 | 모든 신규 후보 수동 승인 | 너무 느슨하면 가짜 이슈, 너무 엄격하면 누락 | 정책·품질 하한 승인 |
| 병합·분리 | 자동 제안 후 운영자 승인과 효력 세대 | 기존 ID와 구간 보호 | 자동 효력 또는 판단 보류 | 기존 화면·통계의 재해석 | 정책 및 개별 실행 승인 |
| Anchor·Centroid | 최초 근거 보존 범위 내 ID 고정, 적격 `S,n` 증분 후 재집계 대조 | 철회 및 재시작 일관 | Batch 전수 재계산만 | 부동소수 오차·권리 철회 뒤 잔여 신호 | 자료 계약 승인. 동률 정렬·허용 오차 선택은 구현 검증으로 결정 |
| 단일 작성자 | Streaming 근거, Batch만 게시 | 앞 세대 고정과 재시작 복구 | Streaming에서 동시 갱신 | 동시 게시 시 권리·ID 불일치 | 상세 게시 계약 승인. 방향은 이번에 확정 |
| 시간축·Coverage | 검증된 시각과 완전성 근거, 결측 유지 | 잘못된 시간별 기준선 억제 | 관측 시각만 표시 | 수집 시각을 발생 시각으로 오해할 수 있음 | 출처별 정의·범위 승인 |
| 실제 자료 이용 | 문서·필드·용도·철회 판정 | 승인과 가용성 분리 | 합성 입력으로 제한 | 실자료 품질 평가·게시 제약 | 실제 이용·호출 승인 |
| 품질 하한 | 시간 순서 분할 후 기존 할당·발견의 정밀도·재현율과 지연 기준 | 단일 전체 평균 편향 억제 | 탐색 화면만 유지 | 소수 주제/일부 출처 오탐 | 실자료 하한 승인. 비교 실험의 시작점은 설계안 |
| API·화면 전환 | 독립 Topic 경로와 기존 Event 병행, 메인만 단계 전환 | 호출자·직접 링크 호환 | 같은 API의 식별자 변경 | OpenAPI·사용자 링크 영향 | 계약·전환 승인 |
| 기존 Event 보존 | 저장 형식·포인터·ID·P0 유지 | 기존 증거와 롤백 보장 | 후속 별도 이관 설계 | 임의 통합 시 역할과 ID 변형 | 현재 보존 지침 적용. 폐기·이관은 별도 승인 |
| 롤백 | Topic 출력·화면 전환만 복귀하고 최신 권리를 재검증 | 기존 데이터와 체크포인트 보호 | 전체 릴리스 복귀 | 이전 상태에 철회 자료가 남을 수 있음 | 운영 전환·권리 조건 승인 |
| 운영 자동화 | 기존 Compose·systemd/작은 실행 래퍼, 실제 기능 안정화 후 | 추가 인프라 비용 없음 | 기존 수동 CLI 운영 | 중복 실행·재부팅·동시성 | 주기·재시도·자원과 배포 승인. 로그 이름 등은 구현 검증으로 결정 |
