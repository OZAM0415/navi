# NABI Collector

대한민국 중심의 트렌드 분석에 필요한 원천 데이터를 수집하는 Python 프로젝트입니다. Mock 수집기와 정책브리핑 정책뉴스 수집기가 로컬 Bronze JSONL을 게시합니다. Spark가 Bronze를 읽어 후속 정제와 분석을 담당합니다.

정책뉴스는 NABI의 첫 실출처 검증 후보입니다. 현재 checkout의 테스트·실수집 재현 상태는 [개발 진행 장부](../docs/DEVELOPMENT_STATUS.md)에, 출처 이용 조건과 실표본 검증 범위는 [출처 등록부](../docs/SOURCE_REGISTRY.md)에 기록합니다. 기존 Bronze v1 계약은 유지하고 Spark에서 내부 데이터 모델로 매핑합니다.

## Mock 수집 실행

저장소 루트에서 아래 명령을 실행합니다. 가상환경이 이미 있으면 마지막 명령부터 실행하면 됩니다. Collector는 macOS와 Linux의 파일 잠금을 사용합니다.

```sh
cd collectors
python3 -m venv .venv
.venv/bin/python -m nabi_collector --source mock --collection-id demo-001
```

기본 저장 위치는 `collectors/.data/`입니다. `NABI_DATA_DIR`로 지정하거나 `--data-dir`로 우선 적용할 경로를 지정할 수 있습니다. 사용자 지정 경로는 Git 추적 대상 밖에 둡니다. Bronze 파일은 `bronze/v1/source=mock/ingest_date=<UTC 날짜>/demo-001.jsonl`에, 완료 기록은 `state/v1/mock/demo-001.json`에 생성됩니다.

같은 ID로 다시 실행하면 기존 파일에 대한 완료 결과를 반환합니다. 게시 직후 완료 기록 쓰기가 실패한 경우에는 기존 파일을 확인해 기록을 복구합니다. 새 파일을 수집하려면 새 ID를 사용합니다. ID는 소문자 ASCII 영숫자로 시작하고, 밑줄과 하이픈을 포함해 최대 64자까지 사용할 수 있습니다.

## 정책브리핑 정책뉴스 수집

공공데이터포털에서 정책뉴스 API 활용 승인을 받은 뒤, `collectors/.env`에 `NABI_POLICY_NEWS_END_POINT`와 `NABI_POLICY_NEWS_SERVICE_KEY`를 넣습니다. 파일 권한은 `600`으로 설정합니다. 같은 이름의 환경변수가 있으면 그 값이 우선합니다. 엔드포인트로는 `serviceKey` 쿼리가 붙기 전의 공식 HTTPS 주소를 사용합니다. [정책뉴스 API](https://www.data.go.kr/data/15095335/openapi.do)

새 작업 사본에서는 [환경 변수 예시](.env.example)를 참고합니다. 승인된 계정의 활용 상태와 쿼터를 확인한 뒤 로컬 환경변수 또는 권한이 제한된 `.env`에 직접 설정합니다. API 키는 명령 인자와 Git 기록에 남기지 않습니다. 이전 수집 파일의 위치는 [개발 진행 장부](../docs/DEVELOPMENT_STATUS.md)에 기록합니다.

`collectors/`에서 하루치 조회를 실행합니다. `--date`에는 API 조회 날짜를, `--collection-id`에는 해당 날짜를 식별할 안정적인 값을 지정합니다.

```sh
.venv/bin/python -m nabi_collector --source policy-news --date 2026-12-03 \
  --collection-id policy-news-2026-12-03 --data-dir .data/policy-news-live
```

macOS Python에 기본 CA가 없어 `tls_certificate_verification_failed`가 나오면, 위 명령 앞에 `SSL_CERT_FILE=/etc/ssl/cert.pem`을 붙여 시스템 CA로 검증합니다.

API의 XML 응답에서 공공누리 제1유형으로 표시된 기사의 ID, 제목, 원문 링크, 승인일, 부처 코드, 이용 유형과 출처를 저장합니다. `ApproveDate`는 원천 메타데이터에 보존합니다. 원문 본문과 편집자 식별자는 저장 대상에서 제외하며, `published_at`은 실제 게시 시각을 확인할 수 있을 때만 기록합니다. 파일은 지정한 데이터 폴더 아래 `bronze/v1/source=policy-news/ingest_date=<UTC 수집 날짜>/`에 생성됩니다. 같은 수집 ID를 다시 실행하면 파일을 재사용합니다. [정책브리핑 저작권정책](https://www.korea.kr/guide/copyRight.do)

승인된 과거 표본 조사는 `python -m nabi_collector.policy_news_history`를 사용합니다. `--data-dir`과 `--end-day`로 범위를 고정합니다. `--stage 1`은 단일 이틀과 범위·반복을 최대 4회 비교합니다. `--stage 2`는 같은 조사 원장의 검증 결과와 `--account-limit`·`--other-known-attempts`를 사용합니다. 각 요청 전에 호출을 기록하고, 불완전 응답·범위 불일치에서는 종료합니다. `source_reported_zero`는 원천 응답 상태로만 기록합니다. 기존 조사 결과와 중단 지점은 [출처 등록부](../docs/SOURCE_REGISTRY.md#2026-12-05-utc--승인된-정책뉴스-과거-조회)에 있습니다.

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
