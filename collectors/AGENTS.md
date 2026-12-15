# Collector 개발 지침

- 루트 [AGENTS.md](../AGENTS.md)와 [의사결정 원장](../docs/DECISIONS.md)을 적용한다. 작업 전 루트 README와 `docs/`, 이 폴더의 [README](README.md)와 [Bronze v1 설계](docs/initial-plan.md)를 확인한다.
- 기존 `main` 작업 디렉터리에서 루트의 변경·검증 규칙을 적용한다. 개발자가 diff를 검토하고 승인한 뒤 영어 Conventional Commits 규칙으로 커밋한다. 별도 브랜치·worktree 사용과 원격 변경은 루트 지침의 승인 절차를 따른다. 초기 Collector의 `feat/collector-validation`과 환경 준비의 `chore/dev-environment`는 기존 개발 이력이다. 작업 단위와 검증 결과를 루트의 Issue·PR 절차로 연결한다.
- Collector는 수동 CLI, 원천 요청·검증, 수집 메타데이터와 동일 파일시스템의 원자적 게시, 완료·복구를 책임진다. 기존 Bronze v1의 경로·필드와 재실행 동작을 유지한다. 정책뉴스 부제목은 Collector에서 슬롯별 평문으로 정제한다. 슬롯 결합과 문서 표준화·분석은 Spark의 책임이다. 중요한 아키텍처·의존성·외부 연동·계약 변경과 위험한 작업은 루트 승인 규칙을 따른다.
- 입력·반환 값에 타입 힌트를 사용한다. 운영 로그는 출처, 작업 식별자, 결과·실패 원인 등 안전한 진단 메타데이터만 기록한다. 비밀값은 환경으로 주입한다. 실제 키·개인정보·원문은 로그와 Git에서 제외한다.
- 실제 표본과 권리에서 필드·쿼터·저장·임베딩·표시·보존 조건을 확인한다. 웹 수집은 약관, `robots.txt`, 접근 권한을 따른다. 네트워크가 없는 검증에는 별도 Mock이나 보존 권한이 있는 작은 표본을 쓴다. 발생·게시·수집 시각을 구분하고, 처리 시각은 Spark에서 별도로 기록한다.
- `collectors/`에서 `.venv/bin/python -m pytest -q -rs tests`를 실행한다. Spark 테스트는 호환 Java/PySpark 환경과 skip 사유를 기록한다. 통과·실패·skip·미실행을 구분해 변경 파일, 명령, 구현 원리, 재현 방법, 커밋과 다음 단계를 루트 진행 장부에 반영한다.
