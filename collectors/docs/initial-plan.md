# NABI Collectors 초기 개발 계획

## 프로젝트 정의

뉴스 등 출처마다 데이터 형식과 갱신 방식이 다르다. 수집기는 후속 파이프라인이 재처리하고 검증할 수 있도록 출처 데이터와 수집 메타데이터를 확보한다. 직접 사용자는 수집 파이프라인을 개발하고 운영하는 사람이며, 첫 사용 시나리오는 GDELT 파일 한 건의 접근 조건과 구조를 확인하고 동일 입력으로 수집 과정을 검증하는 것이다.

현재 작업 범위는 개발 환경과 운영할 작업 단위를 정리하는 초기 설정이다. 수집기 MVP는 GDELT 공개 파일에서 확보한 허용 범위의 데이터를 수집하고, 재실행 시 중복을 제어하며, 오류를 확인할 수 있는 단계까지로 제안한다. YouTube와 커뮤니티는 후속 출처이며, API·웹 화면·트렌드 분석은 NABI의 다른 컴포넌트가 담당한다.

## 요구사항

아래 요구사항은 [제품 요구사항 F01·F07](../../docs/01_PRD.md)과 [데이터 명세](../../docs/03_DATA_SPEC.md)를 기준으로 수집 작업에 구체화한 초안이다.

| ID | 구분 | 요구사항과 검증 기준 |
|---|---|---|
| COL-F01 | 기능 | GDELT 공개 파일의 접근 조건과 실제 형식을 확인하고, 허용 범위의 데이터를 샘플 단위로 처리한다. 확인한 필드와 접근 결과를 기록하고, 실제 연동 검증 여부를 명시한다. |
| COL-F02 | 기능 | 확인된 필드를 버전이 있는 수집 계약에 매핑한다. 필수 식별자, 발생 시각과 수집 시각의 구분, UTC 변환을 fixture로 검증한다. |
| COL-N01 | 정합성·복구 | 동일 파일 처리와 실패 후 재실행에서 중복 적재가 없음을 검증한다. 오류 레코드는 진단 가능한 원인 코드와 함께 격리한다. |
| COL-N02 | 운영 | 수집 결과와 오류 원인을 구조화 로그로 확인한다. 실제 표본 크기와 수집 지연을 측정한 뒤 운영 목표를 정한다. |
| COL-C01 | 제약 | 출처의 이용조건, 접근 권한, 보존 및 삭제 의무를 따른다. 약관 확인 결과와 데이터 저장 가능 범위를 기록한다. |

## 시스템 경계와 미결정 사항

계획상 데이터 흐름은 `GDELT 공개 파일 → Python 수집기 → Kafka 원천 토픽 → 후속 처리와 Bronze 저장`이다. 공통 스키마와 토픽은 상위 데이터 명세를 따른다. 첫 실행 방식은 단일 파일을 대상으로 한 수동 실행으로 제안한다. 스케줄링과 장기 실행 방식은 실제 갱신 주기와 장애 복구 요구가 확인된 후 결정한다.

GKG와 Events 중 우선 수집할 스트림, 소스 식별자, 레코드 시간 필드의 의미, 파일 크기와 접근 제약은 실제 표본 조사 뒤에 확정한다. 제공 시각과 사건 시각을 혼동하거나, 파일 재전송을 중복 적재하는 경우를 검증 대상으로 삼는다. 로컬 테스트 환경은 이 폴더에 두며, 배포 환경과 외부 인프라 연동은 각 단계에서 검토한다. Git 경계의 근거와 대안은 [ADR](adr/0001-collector-project-boundary.md)에 기록했다.

## 단계와 초기 Issue 목록

아래 Phase 번호는 [상위 로드맵](../../docs/06_ROADMAP.md)의 번호를 따른다. Issue 제목과 Milestone은 등록용 초안이다.

| 단계 | 선행 작업 | Issue 제목 | 산출물과 완료 기준 |
|---|---|---|---|
| 초기 설정 | 상위 문서 확인 | `chore(collectors): initialize local development workspace` | 폴더별 Python 설정과 개발 문서를 마련한다. 의존성 설치, pytest 실행, Git 경계를 확인한다. |
| Phase 0 · GDELT 조사 | 초기 설정 리뷰 | [`docs(collectors): verify GDELT sample and access conditions`](issues/verify-gdelt-sample.md) | 표본의 파일 형식, 크기, 관측된 갱신 간격, 접근·보존 조건, 식별자 후보를 기록한다. 접근 실패 시 관측한 오류와 미확인 항목을 남긴다. |
| Phase 1 · GDELT 수집기 | 표본 조사와 입력 계약 검토 | `feat(collectors): parse a GDELT sample offline` | 한 파일을 읽는 최소 수집기를 만든다. 허용된 fixture로 정상 레코드, 오류 레코드, 식별자와 UTC 변환을 검증한다. |
| Phase 1 · 전달과 저장 | 오프라인 수집기 검증 | `feat(collectors): publish GDELT records to the raw news topic` | 합의한 버전의 Kafka 메시지를 발행한다. 후속 Bronze 적재 작업과 함께 재전송, 재실행, 오류 격리를 통합 검증한다. |
| Phase 4 · 출처 확대 | GDELT 수집 흐름 검증과 상위 로드맵 선행 단계 | `docs(collectors): verify YouTube and community access requirements` | 공식 API나 RSS의 접근 조건과 사용 한도를 확인한 후 출처별 구현 Issue를 나눈다. |

## GitHub 작업 관리

기본 보기는 Table을 제안한다. Title, Status, Priority, Size, Milestone, Labels, Assignee를 표시하고 `collectors` 라벨로 수집기 작업을 조회한다. 각 Issue에는 관련 요구사항 ID, 선행 작업, 완료 기준, 검증 증거를 남긴다.

Status는 `Backlog`, `Ready`, `In Progress`, `In Review`, `Blocked`, `Done`을 사용한다. 우선순위는 `P0`–`P3`, 규모는 `XS`–`XL`을 사용한다. 구현과 검증 후 개발자 리뷰를 위해 `In Review`로 옮기고, 필요한 검증과 병합까지 완료되면 `Done`으로 옮긴다. 자동화가 필요해지면 Issue 추가와 재오픈부터 적용하고, 여러 PR이 연결된 Issue는 모든 완료 기준을 충족한 뒤 닫는다.
