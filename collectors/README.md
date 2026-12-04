# NABI Collector

대한민국 중심의 트렌드 분석에 필요한 원천 데이터를 수집하는 Python 프로젝트입니다. 현재 Mock 수집기는 가상의 한국 뉴스와 영상 메타데이터를 로컬 Bronze JSONL로 게시합니다. Spark가 Bronze를 읽어 후속 정제와 분석을 담당합니다.

## Mock 수집 실행

저장소 루트에서 아래 명령을 실행합니다. 가상환경이 이미 있으면 마지막 명령부터 실행하면 됩니다. Collector는 macOS와 Linux의 파일 잠금을 사용합니다.

```sh
cd collectors
python3 -m venv .venv
.venv/bin/python -m nabi_collector --source mock --collection-id demo-001
```

기본 저장 위치는 `collectors/.data/`입니다. `NABI_DATA_DIR`로 지정하거나 `--data-dir`로 우선 적용할 경로를 지정할 수 있습니다. 사용자 지정 경로는 Git 추적 대상 밖에 둡니다. Bronze 파일은 `bronze/v1/source=mock/ingest_date=<UTC 날짜>/demo-001.jsonl`에, 완료 기록은 `state/v1/mock/demo-001.json`에 생성됩니다.

같은 ID로 다시 실행하면 기존 파일에 대한 완료 결과를 반환합니다. 게시 직후 완료 기록 쓰기가 실패한 경우에는 기존 파일을 확인해 기록을 복구합니다. 새 파일을 수집하려면 새 ID를 사용합니다. ID는 소문자 ASCII 영숫자로 시작하고, 밑줄과 하이픈을 포함해 최대 64자까지 사용할 수 있습니다.

## 검증

`collectors/`에서 실행합니다. 로컬 검증 기준은 Python 3.14이며, 개발 의존성 설치에는 pip 25.1 이상이 필요합니다.

```sh
.venv/bin/python -m pip install --group dev
.venv/bin/python -m pytest -q -rs tests
```

Spark 통합 테스트는 선택한 Python 환경에 PySpark와 호환되는 Java 런타임이 갖춰진 경우에 실행할 수 있습니다. 해당 환경에서 `python -m pytest -q -rs tests/test_spark_bronze.py`로 Batch 읽기와 Structured Streaming 신규 파일 발견을 각각 확인합니다. PySpark가 없으면 두 테스트는 건너뜁니다.

## 관련 문서

- [수집기 작업 지침](AGENTS.md)
- [Collector MVP 설계와 Bronze v1 계약](docs/initial-plan.md)
- [수집기 프로젝트 경계 ADR](docs/adr/0001-collector-project-boundary.md)
- [NABI 데이터 수집 및 모델](../docs/03_DATA_SPEC.md)
- [Python 가상환경](https://docs.python.org/3.14/library/venv.html), [pip 의존성 그룹](https://pip.pypa.io/en/stable/user_guide/#dependency-groups)
