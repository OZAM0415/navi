# NABI Collectors

NABI의 트렌드 분석에 필요한 뉴스, 영상, 커뮤니티 데이터를 수집하는 Python 프로젝트입니다. 첫 대상은 GDELT 공개 파일에 담긴 뉴스 메타데이터입니다.

## 현재 상태

`collectors/`에 개발 환경 설정과 초기 계획을 마련했습니다. 실제 수집기, 실행 명령, 운영 연동은 후속 단계에서 추가합니다.

NABI의 Git 저장소를 공유하고, Python 의존성은 이 폴더의 `pyproject.toml`과 `.venv/`에서 관리합니다. 전체 설계에서 수집기는 출처별 데이터를 Kafka의 원천 토픽으로 전달하며, 정제와 분석은 후속 파이프라인이 담당합니다.

## 로컬 개발 환경

저장소 루트에서 아래 명령을 실행합니다. 로컬 검증 기준은 Python 3.14입니다. `pip install --group`에는 pip 25.1 이상이 필요합니다.

```sh
cd collectors
python3 -m venv .venv
.venv/bin/python -m pip install --group dev
.venv/bin/python -m pip check
.venv/bin/python -m pytest --version
```

마지막 두 명령은 설치된 의존성의 일관성과 pytest 실행을 확인합니다. 수집기 테스트가 추가되면 같은 폴더에서 `.venv/bin/python -m pytest tests`로 실행합니다.

## 관련 문서

- [수집기 작업 지침](AGENTS.md)
- [초기 개발 계획](docs/initial-plan.md)
- [수집기 프로젝트 경계 ADR](docs/adr/0001-collector-project-boundary.md)
- [첫 Issue 초안](docs/issues/verify-gdelt-sample.md)
- [NABI 데이터 수집 및 모델](../docs/03_DATA_SPEC.md)
- [Python 가상환경](https://docs.python.org/3.14/library/venv.html), [pip 의존성 그룹](https://pip.pypa.io/en/stable/user_guide/#dependency-groups)
