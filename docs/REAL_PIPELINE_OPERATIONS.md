# 실제 데이터 파이프라인과 Cron 운영 검증

기준 `0998404172dd1cc7bf53d13f274d1e2ffda34106`, 개발 브랜치 `feat/real-pipeline-automation`. D01에서 O01의 최소 자동화를 먼저 구현한다. 기존 마일스톤 상태 18/24와 기존 P0 판정을 유지한다. 개발 환경은 합성 입력과 장애 주입을 검증한다. 이미지 수용과 실제 운영 수용은 각각 승인된 AMD64 빌드 및 A5000·실데이터 증거로 판단한다. [배포 인계와 환경 변수](../infra/ops/README.md) · [독립 Job 계약](../contracts/operations/job_execution_v1.md)

## 물리 서버와 데이터 흐름

```mermaid
flowchart LR
  Mac["Mac ARM64 개발·로컬 검증"] --> Images["사용자의 개인 레지스트리 릴리스"]
  Images --> Data["기존 AMD64 데이터 서버"]
  Images --> GPU["기존 AMD64 A5000 서버"]
  Data <-->|"승인된 사설 연결 · 고정 CUDA 공간"| GPU
  Data --> Web["기존 FastAPI·Vue · Event 기본 홈 유지"]
```

```mermaid
flowchart LR
  Source["정책뉴스 · 승인된 순방향 조회만"] --> Bronze["Bronze JSONL · 기존 불변 파일"]
  Bronze --> Silver["Spark AvailableNow · Silver Parquet · 체크포인트"]
  Silver --> Pending["Embedding Pending · 선택한 소스와 최신 리비전"]
  Pending -->|"문서 인증과 모델 검사"| AI["A5000 BGE-M3 CUDA"]
  AI -->|"반환 키·모델·벡터 검증과 저장"| Input["Topic Input"]
  Input --> Catalog["Topic Catalog · 기존 독립 기원"]
  Catalog --> Gold["G01 · trend-v1"]
  Gold --> Industry["I01 · 공식 거래표와 33개 승인 프로파일"]
  Gold --> Search["F01 · Spark 증거 및 FAISS"]
  Industry --> Serving["S01 · 정확한 G01 · 선택 기능 상태"]
  Search --> Serving
  Gold --> Serving
  Serving --> HTTP["Topic API → Vue"]
```

정책뉴스 11건과 별도로 수집된 과거 메타데이터 125건을 보존한다. 원천 수집 상태는 D01a의 원장과 제공기관 확인을 따른다. 일일 API 제한 1,000회와 별도로 과거 조회는 20/34회 사용, 14회 잔여다. 11월 24일 선언·반환 건수에 대한 불일치는 여전히 미해결이다. 기존 Silver의 `_stream.json`과 체크포인트의 경로·query ID를 복제하거나 편집해서 서로 다른 입력을 합치지 않는다. 125건의 과거 감사 Silver는 당시 컨테이너에 고정된 절대 경로가 필요하다. 같은 경로로 읽거나 기존 승인 Bronze에서 별도 Silver/체크포인트를 새로 검증하는 선택은 운영자가 승인한다. [D01a 전환 준비](D01_SOURCE_READINESS.md) · [Spark 실행](../infra/spark/README.md)

단일 정책뉴스 관측은 `collected_at`을 쓰며, 임의의 게시 또는 발생 시각을 설정하지 않는다. 관측 전용 `observation_only`와 `trend_score=null`을 유지한다. 게시 시간축으로 28개 비교창을 쓰려면 평가창을 포함해 29개 적격 닫힌 일창이 필요하다. 실제로 수집하지 않은 구간이나 제공기관이 완전성을 보장하지 않은 응답은 0건·완료 Coverage로 기록하지 않는다. Topic 제목, 독립 기원과 관계도 검증 가능할 때만 쓴다. 산업 관련성·검색 점수·공식 거래액을 각각 표시한다. [실제 관측 설정 예시](../infra/ops/topic-scoring.example.json) · [데이터 계약](03_DATA_SPEC.md)

## 권리와 GPU 요청

CUDA는 고정 BGE-M3 revision, `title-v1`, Dense 1,024차원 및 L2 계약을 사용한다. 문서·산업 프로파일·사용자 질의는 용도별 자격 증명으로 요청한다. 운영자가 수집과 분석에 사용할 소스를 선정한다. 일반 실행은 선택한 소스, 리비전, 응답의 모델과 벡터를 검증한다. F01과 S01은 고정한 입력 범위와 정확한 게시 세대를 사용한다. 질의 문자열과 반환 벡터는 이 경로의 저장소에 기록하지 않는다. [임베딩 전송 계약](../contracts/ai/embedding_v1.md) · [기존 권리 저장소의 읽기 호환](../contracts/input/source_rights_v1.md)

```mermaid
sequenceDiagram
  participant Job as Pending 또는 산업 프로파일 Job
  participant AI as 승인된 CUDA API
  participant Store as 격리된 Actual 산출물
  Job->>AI: 용도별 자격 증명과 고정 모델 공간
  AI-->>Job: 같은 키와 공간의 단위 벡터 또는 오류
  Job->>Store: 검증 완료 산출물 확정
```

I01은 한국은행 2020년 기존 원본과 `bok_2020_v1`의 33개 코드·1,089개 거래 셀·부호·단위·공급 행에서 사용 열의 방향을 유지한다. 승인된 기존 자료에 확인된 공식 코드는 A, B, C01–C14, D–T다. 검토한 상품명·정의·포함 범위·대표 상품 및 필드별 원천 위치와 해시가 있어야 `topic_industry_embeddings`로 프로파일을 준비할 수 있다. 프로파일 리비전은 공식 텍스트와 근거로 확정하고 생성 벡터 해시·요청·응답 해시는 별도 증거다. 해당 정의와 이용 범위를 아직 확보하지 못한 항목은 미확인 상태를 유지한다. 공식 거래표만 있는 경우 산업 의미 매핑은 `unavailable`이다. [프로파일 준비와 2020 실측표](D01_REAL_PREVIEW.md#산업-의미-프로파일-33개) · [산업 데이터 계약](../contracts/industry/bok_2020_v1.md)

## 실제 문서 대기열과 완료 증표

Silver는 정상 리비전을 `pending`으로 기록하고, Driver는 과거 실제 `blocked_source_rights` 행도 같은 대기열에서 읽는다. `legacy_queue_count`는 이전 표식 수다. `already_embedded`는 정확한 리비전과 모델을 검증하여 재사용한 벡터 수이며 `already_failed`는 종결한 실패 수다. 운영 페이지에서 각 수치와 Topic 할당 대기를 확인한다. [복구 및 운영 명령](../infra/ops/README.md#실제-문서-임베딩-대기열-복구)

비공개 실제 분석은 `scoring.sources`의 등록 소스에 한정한다. 수집의 자격 증명, 허용 응답 형식, 예산과 원장을 유지한다. 기존 임베딩 저장소를 공유하고 새 Topic Input부터 S01까지의 파생물은 `workspace/source-scope-v1`에 게시한다.

운영 실행 참조에는 실행 버전, 검증한 Silver, 소스 범위 및 모델과 도래한 재시도가 포함된다. 완료 증표는 결과 합계와 실제 상태 파일의 지문을 확인한다. 이전 증표나 파일 유실을 발견하면 기존 완료는 재사용하면서 필요한 작업을 진행한다. Topic Input 실행 참조는 입력 벡터와 소스 범위에 연결하며 후속 게시에는 정확한 세대를 사용한다. v1 Catalog의 임계값과 독립 기원 조건에 따라 확정 Topic 수가 결정된다.

## 기동, 실행과 장애 복구

```mermaid
flowchart TD
  Start["Compose init → 데이터 마운트·볼륨 식별 확인"] --> Lanes["Collector · Spark Driver · FAISS Cron"]
  Lanes --> Tick["서비스 시작 시 즉시 실행 · UTC 30/10/10분"]
  Tick --> Lock["단일 작업 잠금 · 미완료 시도 대조"]
  Lock --> Probe["Bronze·커밋·소스 범위·입력·산출물 확인"]
  Probe -->|변경 없음| Skip["기존 정상 산출물 재사용"]
  Probe -->|적격 작업| Job["독립 CLI · 시간 제한"]
  Job -->|성공| Verify["Manifest·소스 범위·정확 참조 검증"]
  Verify --> Commit["불변 산출물과 활성 참조 · 영속 실행 기록"]
  Job -->|일시 실패| Retry["제한 백오프 · 다음 Cron에서 재확인"]
  Job -->|중단| Reconcile["살아 있는 작업·체크포인트·기존 산출물 대조"]
  Reconcile --> Lock
  Probe -->|입력·모델·서비스 부적격| Blocked["단계별 차단 및 상태 기록"]
```

Collector는 독립 Lane을 사용한다. 분석 Lane은 Bronze와 커밋된 Spark 체크포인트를 가볍게 대조하고, 필요할 때만 Master·Worker 및 남아 있는 앱을 확인한 뒤 AvailableNow 또는 Batch를 시작한다. 일반 처리 과정은 Silver 확정, 승인된 Pending, Input/Catalog, G01 순이며 I01과 F01은 선택 기능이다. F01은 Driver가 검증한 Parquet와 교환 스냅샷을 CPU 인덱스 Lane에 넘긴다. 새 F01 실제 게시 ID는 같은 G01에서 다음 제공 확인에 반영한다. 먼저 준비된 코어는 선택 기능과 별도로 게시할 수 있다.

`jobs.operations_runner`의 `collect`, `process`, `index`, `status`를 Cron 또는 승인된 수동 확인에서 동일하게 쓴다. 기존 개별 CLI로 해당 작업만 재현할 수 있으며 결과 게시 시 기존 작성자 잠금이 적용된다. 향후 오케스트레이터는 실행 시점과 대조 흐름을 제어하고 순수 분석 Job은 재사용한다. 동일 데이터 스냅샷과 시간창에서 정상 산출물은 재사용한다. 새 Spark 앱을 시작하기 전에 Worker 등록과 기존 실행 목록을 확인한다. 명령 실행은 프로세스 그룹으로 제한하고, 종료에 남은 잠금은 자식이 종료된 뒤 다시 확보할 수 있다. [독립 실행·타임아웃 계약](../contracts/operations/job_execution_v1.md)

수집 자동화는 `collection_approval` 미설정 시 차단된다. 승인 문서는 원천·순방향 범위·기간·제공기관 확인 근거·쿼터 시간대·일일 자체 한도와 다른 계정 사용에 남겨 둘 예약량을 등록한다. 소급 호출은 이 경로에서 실행하지 않는다. 자동 요청은 현재 승인 수집일 하나만 처리한다. 슬롯마다 네트워크 호출 전에 영속 시도 및 증거를 예약하며, 인증 오류·응답 불일치·중단으로 결과가 불명확하면 후속 요청 대신 대조한다. 명시적 검토를 거친 시도는 승인 문서의 `resume_after_attempts`에 시도 ID를 적는다. 기존 과거 조회 로그는 계속 별도로 보존한다.

| 실패 지점 | 복구 경계 |
| --- | --- |
| Collector·순방향 예산 | 이미 존재하는 Bronze는 독립 처리한다. 불명확한 외부 호출은 자동 재발행하지 않는다. |
| Spark의 Master·Worker·Driver | 동일 경로·query ID의 커밋 및 오프셋을 확인한다. 실행이 남아 있으면 대기하며, 중단된 AvailableNow는 기존 체크포인트에서 재개한다. |
| GPU 및 벡터 쓰기 | 현재 Pending을 유지한다. 명시된 일시 오류는 제한된 재시도와 backoff를 적용한다. 반환 리비전과 모델 공간 및 벡터를 검증한 뒤 저장한다. |
| G01·I01·F01·S01 | 기존 세대 원본을 보존한다. 유효한 참조만 원자적으로 게시한다. S01의 fallback은 동일 G01과 현재 적격성을 전제로 한다. 새 G01은 준비됐지만 동일 G01의 S01 공통 코어가 부적격하면 Topic 조회는 503이다. |
| Backend·Vue·Cron | Backend가 선택한 프로필과 현재 게시 참조를 검증한다. 이전 정책 기반 게시물은 기존 권리 판정을 적용한다. Vue는 409에서 정확 참조를 새로 고정한다. Restart Policy 후 Job은 남은 실행 기록을 대조한다. |

## 검증과 배포 승인

0.0.2의 Spark Driver는 Topic Input 뒤에 독립 `topic_candidates` Job을 실행한다. 동일한 적격 Input에서 기존 벡터와 유효한 후보 세대를 재사용한다. 개별 실행은 `python -B -m jobs.operations_runner --config /run/nabi/operations.json process --job topic_candidates`를 사용한다. 컨테이너에서 실행할 때 기존 UID/GID 및 마운트 사전 검사를 포함한다. [Candidate 실행 계약](../contracts/topics/candidates_v1.md) · [0.0.2 빌드·교체·롤백](../infra/ops/RELEASE_0.0.2.md)

- 합성 로컬 검증은 기존 Collector·Spark·FAISS·Backend·Vue 회귀와 자동화의 중단·중복·권리·체크포인트 경계를 대상으로 한다. 환경의 실제 Docker 서비스 상태를 모사한 테스트와 실제 컨테이너 실행은 서로 다른 증거다.
- 배포 릴리스는 동일 커밋의 `linux/amd64` 이미지를 사용자 레지스트리에 올려 인계한다. 운영 서버는 빌드 없이 승인된 기존 프로젝트 이름, 이미지·포트·볼륨 설정으로 기동한다. [서비스별 빌드 경로와 볼륨](../infra/ops/README.md#이미지-빌드-정보)
- 이전 태그로 복귀할 경우 해당 Reader와 현재 저장 형식의 호환성 및 권리·활성 세대 상태를 먼저 확인한다. 현재 데이터·원장과 모델 캐시는 보존하고, 이전 검증 구성의 이미지 참조·서버 프로필로 복귀한다. [운영 수용과 롤백](../infra/ops/README.md#빌드와-배포-수용)

합성 재현에는 기존 JVM·Spark와 CPU FAISS·Backend Python 패키지가 있는 로컬 환경을 사용한다. 아래 두 변수에는 새 출력 디렉터리의 절대 경로를 지정한다. 첫 실행은 권리 파일 없이 합성 소스와 루프백 테스트 인코더를 사용해 벡터 생성·재사용, 고정 Topic과 검색을 확인한다. 두 번째 실행은 첫 출력의 합성 Bronze와 완료 벡터를 복사해 자동 실행, GPU 미준비, 미변경 재실행, 손상된 F01 교환본의 복구를 확인한다. 기존 한국은행 표를 시험에 연결하려면 첫 명령에 `--workbook`으로 로컬 경로를 전달한다.

```bash
python -B -m tests.real_preview_scenario "$SYNTHETIC_PREVIEW"
python -B -m tests.operations_scenario "$SYNTHETIC_OPERATIONS" "$SYNTHETIC_PREVIEW"
```

[개발 장부의 실행 증거](DEVELOPMENT_STATUS.md#d01-실제-데이터-파이프라인과-cron-준비)

### 독립 검토 후 확정 경계

이 절과 아래의 기존 권리 가드는 이전 정책 기반 릴리스의 검토 이력이다. 새 일반 경로는 [ADR 0016](adr/0016-source-scoped-private-analysis.md)의 소스 범위와 운영 수집 설정을 사용한다.

정책뉴스 제목·산업 프로파일 설명의 소켓 쓰기 직전에 권리를 확인하고 정책 공유 잠금 안에서 전송을 시작한다. 응답 대기는 잠금 밖에서 진행하며 벡터 저장 권리를 별도로 확인한다. Collector는 원천 작성자 잠금 아래에서 Bronze와 완료 기록 각각의 이름 교체 직전에 저장 권리를 확인한다. 이미 확정한 전송과 원자 게시의 순서는 보존한다. 실제 Topic의 Catalog는 독립 기원 판단에 적용한 문서·리비전·필드에 고정되며 해당 권리가 철회되면 Catalog를 재평가한다. [이용 권한 계약](../contracts/input/source_rights_v1.md) · [Catalog 계약](../contracts/topics/catalog_v1.md)

Silver는 완료 표지와 네 테이블의 실제 바이트를 체크포인트 커밋과 대조한다. 증거 도입 이전 배치는 필요한 Spark 입력 로그와 Bronze 원본이 남아 있으면 원본으로부터 재검증하고 별도 경로에 증거를 기록한다. 원본이 손상됐거나 복원에 필요한 증거가 부족하면 기존 데이터와 체크포인트를 보존한 채 해당 처리 단계를 차단한다. Topic Input은 같은 실행 참조로 검증된 완료 게시물이 있으면 추가 Spark 실행 없이 남은 실행 기록을 복구한다. F01 교환본을 재사용할 때는 정확한 G01의 독립 Parquet 읽기 증거까지 대조한다. 새 교환본과 검색 게시물은 손상 사본과 구별되는 물리 경로를 쓴다. [Silver 계약](../contracts/silver/bronze_to_silver_v1.md) · [F01 계약](../contracts/search/topic_faiss_v1.md)

`process --job serving`과 `process --job search_export`는 이미 활성화된 동일한 G01 캡처를 검증하여 사용한다. I01 상태가 달라져도 현재 공통 입력과 일치하는 G01에서 검색과 코어 제공을 계속 검증한다. 상위 Topic Input·Catalog·권리·설정이 다르면 해당 수동 Job을 차단한다. Cron은 종료 시 기동·정기 Job을 함께 기다리며 유예 시간 초과를 오류로 기록한다. 수동 명령과 Cron의 마운트 전제조건은 배포 안내를 따른다. [배포 인계와 종료 시간](../infra/ops/README.md#기동과-복구)

### Collector 완료 복구, 독립 색인, Cron 종료 확인

수집 Slot의 호출 예약과 응답 근거를 보존한다. 전체 응답에 대한 선언·반환 건수와 적격 건수를 확인하고, Bronze 게시 전 정확한 파일 해시를 응답 근거에 결합한다. 중단으로 Collector 완료 파일만 빠졌다면 원천 Writer 잠금과 현재 권리를 확인한 뒤 누락된 완료 파일을 동기화하고 다시 읽는다. 준비 증거가 부족하거나 파일이 손상됐으면 같은 외부 요청을 보내지 않고 차단 상태를 남긴다. [출처 권리와 복구 경계](../contracts/input/source_rights_v1.md)

독립 `index`는 완료 기록을 채택할 때도 G01, 원본 스냅샷, Parquet 읽기 증거 및 실제 FAISS 좌표를 대조한다. 증거가 빠졌다면 `search_export`가 동일 G01의 검증된 새 사본을 게시할 때까지 기다린다. S01은 정확한 물리 게시물의 증거를 다시 확인하며, 유효한 공통 코어와 선택 검색을 각각 판단한다. [F01 계약](../contracts/search/topic_faiss_v1.md)

Cron 종료는 신호 시점의 단조 시계로 계산한 공통 마감을 Job 래퍼와 실행기에 전달한다. 자식 그룹 정리와 원장 동기화에 24초, 두 Cron 실행 경로 전체에 30초를 할당한다. Compose의 유예 시간은 45초다. 정리가 확인된 실행 중단은 원장에 `143`을 남기고 Cron은 `0`으로 끝난다. 정리 한도를 넘겨 강제 종료한 경우에는 `124`를 전달한다. 준비 검사나 실행 확정 전에 종료를 확인하면 새 실행 없이 이전 시도 기록을 보존한다. [종료 검증](../tests/test_ops_container_entrypoint.py) · [배포 시간 계약](../infra/ops/README.md#기동과-복구)

### 완료 확정과 종료의 공통 경계

Collector의 최초 완료와 재대조는 원천 Writer와 권리 공유 잠금을 유지하며 동일한 검증 절차를 따른다. Bronze·응답·슬롯·Collector 완료 파일을 확인하고 상위 원장 파일을 준비해 동기화한 뒤, 첫 원자적 교체 직전에 현재 권리 유효 기간을 확인한다. 권리가 만료되거나 철회된 실행은 차단하고 기존 기록을 보존한다. [출처 권리 계약](../contracts/input/source_rights_v1.md) · [수집 복구 회귀](../tests/test_operations_collection_recovery.py)

Cron은 설정 검사부터 자신이 시작한 세션을 관리하고, 종료 신호 시각으로 계산한 마감 안에서 남은 Job 실행기와 스케줄러를 함께 확인한다. 리더를 회수한 그룹에 살아 있는 자식이 남아 있어도 확인이 끝날 때까지 상위 실행은 완료를 기록하지 않는다. Linux의 강제 종료는 소유 세션의 실제 구성원을 조회하고 pidfd로 프로세스 식별자를 고정한다. [설정 검사 종료 회귀](../tests/test_ops_startup_shutdown.py) · [세션 및 그룹 정리 회귀](../tests/test_operations_worker_groups.py)

### 0.0.2 실제 운영 상태 확인

일반 실제 모드의 `/status`는 Backend 응답, Event와 Topic의 게시 상태, 배치 실행 기록을 각각 보여 준다. Topic이 0개로 정상 게시된 경우의 0을 유지한다. UI를 새로 열거나 갱신할 때마다 고정 Job 목록의 `latest.json`과 `last-success.json`만 읽는다. 활성 Topic의 정확한 G01 포인터와 S01 Manifest를 비교하지만 원본, Parquet, 전체 인덱스를 재검증하는 작업은 기존 분석 조회 경로에 맡긴다. 원장 시각은 시작·종료·마지막 성공을, 게시물 시각은 분석 기준·게시 시각을 각각 뜻한다.

GPU는 기존 Spark Driver의 `/ready` 점검에서 검사 시각과 정해진 결과만 남긴다. 자격 증명이나 연결 주소를 복사하지 않는다. 점검 자체가 실행되지 않았으면 미확인이고 기록이 있으면 마지막 확인 시각과 상태를 표시한다. 수집 슬롯 건수, Silver 처리 입력과 리비전 건수, Embedding의 마지막 실행에서 관측한 건수는 서로 다른 집계 범위다. [운영 상태 HTTP](../contracts/api/operations_status_v1.md) · [배포 설정](../infra/ops/README.md#설정과-데이터-경로)

`tests.operations_scenario`에 같은 합성 실제 프로필을 쓰는 일반 Backend 상태 확인을 포함한다. 정적 Web을 실제 모드로 띄워 `node web/scripts/topic-browser-smoke.mjs "$NABI_LOCAL_WEB_ORIGIN" "$NABI_BROWSER_RESULTS" operations`를 실행하면 기본 이동, 후보·확정 Topic, 기능 비활성 시 요청 차단, 상태 갱신, 별도 Event 진입을 검증한다. 기존 루프백 Chrome CDP 주소는 `NABI_CHROME_DEBUG_URL`로 지정한다. [로컬 브라우저 기동](TOPIC_DASHBOARD.md#합성-브라우저-재현)
