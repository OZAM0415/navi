# 수집기 개발 지침

- 저장소 루트 [AGENTS.md](../AGENTS.md)의 팀 공통 지침을 적용한다. 작업 전 루트 README와 `docs/`, 이 폴더의 [README](README.md)와 [Collector 설계](docs/initial-plan.md)를 확인한다. 아래의 간소화된 개발 절차와 로컬 Bronze 계약은 `collectors/`에 적용한다.
- 승인된 범위에서 단위 기능 선정 → 구현 → 테스트 → 결과 보고 → 영어 Conventional Commit 메시지 작성 순으로 진행한다. 이 절차에서 GitHub Issue, Milestone, Projects를 운영하지 않으며 기능별 브랜치와 PR은 선택 사항이다. 실제 Commit, Push, Merge는 개발자 요청에 따라 수행한다.
- 수동 CLI와 Mock을 우선 개발한다. Collector는 입력 형식 검증, 수집 메타데이터, Bronze 게시 및 완료 상태를 담당한다. 분석용 정제, 표준화, 트렌드 분석은 Spark에 둔다. Kafka, Hadoop/HDFS, Hive, Airflow는 초기 범위에서 제외한다.
- 중요한 아키텍처 변경, 신규 기술, 외부 서비스 연동, 위험한 작업 또는 팀 공통 계약 변경에는 개발자 승인을 받는다. 승인된 범위의 작은 구현 판단은 테스트와 함께 진행한다.
- 입력과 반환 값에 타입 힌트를 사용한다. 운영 로그는 구조화하고 출처, 작업 식별자, 결과, 실패 원인처럼 진단에 필요한 값만 남긴다. 비밀값, 개인정보, 원문은 로그와 커밋에서 제외한다. 비밀값은 환경변수로 주입한다.
- 실제 표본으로 출처 필드와 접근 조건을 확인한다. 웹 수집은 약관, robots.txt, 접근 권한을 지킨다. 오프라인 검증에는 저장 권한이 있는 소형 표본이나 합성 fixture를 사용한다.
- 원천 데이터는 보존 정책과 삭제 의무를 따른다. 실제 수집 데이터는 Git에 넣지 않는다. [Bronze v1 계약](docs/initial-plan.md#bronze-v1)에 따라 게시 파일을 보존하고, 재실행 시 중복 게시를 막으며, 발생·게시·수집 시각을 구분하여 UTC로 기록한다.
- `collectors/`의 `.venv`에서 `.venv/bin/python -m pytest tests`로 검증한다. Spark 통합 테스트는 기존 Spark·Java 환경을 사용한다. 변경 파일, 구현 판단, 실행 명령과 결과, 미검증 항목, 권장 커밋 메시지와 다음 작업을 보고한다.
