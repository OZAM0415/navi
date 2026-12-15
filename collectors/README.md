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

### DF03 부제목 관측

v0.0.4 개발본의 [공통 필드 선택](nabi_collector/policy_news.py)에서 단건·감사·운영 수집에 같은 [슬롯 정제기](nabi_collector/policy_subtitles.py)를 적용합니다. 기존 제목과 메타데이터를 유지하며 Bronze v1의 JSON 문자열 `payload` 안에만 세 키를 추가합니다.

```xml
<SubTitle1> <b>가</b> </SubTitle1>
<SubTitle3><![CDATA[<p>나 &amp; 다</p><img alt="제외">]]></SubTitle3>
```

합성 예시에서 추가되는 내부 객체의 일부입니다.

```json
{"SubTitle1": "가", "SubTitle2": null, "SubTitle3": "나 & 다"}
```

- XML 파서가 CDATA와 엔티티를 처리한 뒤 각 요소의 본문과 자식 뒤 텍스트를 순서대로 읽습니다. `HTMLParser`가 XML 본문과 각 자식 뒤 텍스트의 문자 참조를 각각 한 번 해석합니다. 예를 들어 `앞&amp;<b>copy</b>;뒤`는 `앞&copy;뒤`로 보존합니다. 인라인 텍스트는 이어 붙이고 단락·줄바꿈과 연속 공백은 한 칸으로 정리합니다. 스크립트, 스타일, 숨김 요소, 이미지와 태그 속성은 남기지 않습니다. HTML 문자열의 `<script/>`처럼 닫는 태그가 필요한 비표시 요소는 `/`만으로 숨김을 끝내지 않습니다. 실제 빈 XML 요소 `<script/>`는 뒤 텍스트를 보존합니다. 브라우저의 CSS 렌더링을 재현하지 않습니다.
- 누락·빈 슬롯은 null입니다. [미수집과 결측 판별](../contracts/silver/document_v2.md#정제와-품질)은 세 키의 존재를 사용합니다. 부제목을 제목에 붙이지 않습니다. 본문·편집자·이미지 및 `ModifyId`, `ModifyDate`, `ContentsStatus`는 제외합니다.
- 중복 슬롯, 잘린 태그 또는 비표시 영역 종료 누락 등 감지한 정제 오류는 `invalid_subtitle`로 중단합니다. 원문을 오류에 넣거나 결측으로 바꾸지 않습니다. 기존 단건 CLI의 적격 0건은 `no_eligible_articles`이고 운영 수집은 원천 0건과 적격 0건의 응답 증거를 구분합니다.
- 감사용 `eligible_revision_digest`는 세 키까지 포함해 바뀔 수 있습니다. 운영 복구는 기존 응답·Bronze 지문과 원장을 대조합니다. 완료 슬롯은 재호출하지 않습니다. 게시 전 중단으로 증거가 불완전하면 자동 재요청을 중지하고 요청 원장과 게시 상태를 대조합니다. 게시 후 완료 기록만 빠진 경우 승인과 증거가 유효해야 복구합니다.
- 실제 XML 형식, 부제목 정제 결과와 저장·분석 허용 범위는 운영 전 확인합니다. 이상이 있으면 신규 수집을 중지하고 이전 Collector와 기존 원장으로 복귀합니다. 기존·확장 Bronze, 완료 증거와 Spark 체크포인트를 보존합니다. [검증 결과](../docs/DEVELOPMENT_STATUS.md#df03-정책뉴스-부제목)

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
