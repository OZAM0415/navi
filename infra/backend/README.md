# Backend 실행 및 개발 인계

Backend는 Spark가 게시한 Serving JSON과 선택된 FAISS 세대를 읽어 사용자용 `/api/v1/`을 제공한다. 내부 임베딩 API는 별도의 AI 서비스에서 제공한다. 현재 실제 HTTP 검증은 합성 사건·기존 Mock AI와 한국은행 실측 산업표를 사용했다. [HTTP 계약](../../contracts/api/backend_v1.md)

## 로컬 재현

저장소 루트에서 승인된 CPython 3.12.16을 `NABI_BACKEND_PYTHON_BASE`에 지정한다. 필요한 패키지는 [Backend 잠금 목록](requirements.txt)에 있다.

```bash
"$NABI_BACKEND_PYTHON_BASE" -m venv --copies .data/backend-dev/.venv
.data/backend-dev/.venv/bin/python -m pip install --only-binary=:all: -r infra/backend/requirements.txt
.data/backend-dev/.venv/bin/python -m pip check
bash infra/backend/prepare_fixture.sh
```

합성 준비 스크립트가 출력한 경로를 `NABI_BACKEND_FIXTURE`에 지정한다. 스크립트는 기존 `nabi-spark-dev:4.1.4` 이미지와 로컬 승인 한국은행 XLSX를 사용한다. 실제 Spark 입력에 대해서는 추세 Gold를 작성한 작업과 동일한 Silver 경로를 `jobs.batch.publish_serving`에 지정한다. Gold·산업 Gold의 `--gold-root`, `--industry-root`는 각자의 `v1/<settings-hash>` 경로다. `--catalog-root`, `--space`, `--event-policy`, `--silver-root`, `--output`은 같은 프로젝트 스냅샷에서 읽는다. `--search-root`로 고정 검색 게시본을 포함하고, `--source-status`에는 검토된 원천 메타데이터를 전달한다. 산업 또는 검색 입력을 선택하지 않으면 일반 사건 조회를 제공하는 부분 스냅샷을 만들 수 있다.

```bash
export NABI_SERVING_DATA="$PWD/$NABI_BACKEND_FIXTURE/serving"
export NABI_SEARCH_DATA="$PWD/$NABI_BACKEND_FIXTURE/index"
export NABI_API_UID="$(id -u)" NABI_API_GID=1000
export NABI_DATA_GID="$(id -g)"
export NABI_API_AI_ORIGIN=http://mock-ai:8000 NABI_AI_TOKEN=synthetic-ai-test-token
docker compose -p nabi-backend-verification \
  -f infra/backend/compose.yaml -f infra/backend/compose.verify.yaml up --build -d --wait
.data/backend-dev/.venv/bin/python -B -m api.tests.verify_fixture_http \
  http://127.0.0.1:18092 "$NABI_BACKEND_FIXTURE/http"
```

검증용 override는 기존 `nabi-ai-dev:0.1.0` 이미지를 같은 로컬 Compose 네트워크에 띄운다. 검색 문장 검증·직렬화·AI 모델 ID/revision 검사·Top-K·근거 조회가 실제 HTTP를 통과한다. `api/tests/test_backend_http.py`의 `ai.tests.http_peer.peer`는 같은 내부 계약으로 503, 타임아웃, 잘못된 모델 버전 및 대기 중 세대 전환을 주입한다. 사설 클라이언트 주소나 실제 토큰은 검증에 필요하지 않다.

개발용 Compose는 `NABI_API_UID`와 `NABI_API_GID`를 Backend 빌드 인수와 실행 ID에 함께 적용한다. `NABI_DATA_GID`는 합성 스냅샷을 읽을 때 쓰는 보조 그룹이다. 이미지에서 이미 사용 중인 그룹 번호를 기본 그룹으로 지정하면 빌드가 실패한다. 예를 들어 macOS의 기본 그룹 20은 Debian에서 `dialout`에 할당되어 있으므로, 위 예제는 기본 그룹을 1000으로 지정한다. 운영 Compose는 데이터 작성자의 UID와 GID를 Backend에도 적용하고 기존 볼륨의 읽기 전용 마운트를 유지한다. [운영 배포 인계](../ops/README.md)

```bash
postman collection lint api/tests/postman --fail-severity warning
postman collection run api/tests/postman --env-var base_url=http://127.0.0.1:18092 --no-report-events
docker compose -p nabi-backend-verification \
  -f infra/backend/compose.yaml -f infra/backend/compose.verify.yaml restart backend
```

Postman 설치 경로가 `PATH`에 없으면 설치된 실행 파일 절대 경로로 호출한다. 로컬 CLI 1.73.0에서 저장 요청 5개·assertion 5개가 통과했다. 로그인 보호가 있는 `--output`은 선택 사항이다. 로컬 터미널 표준 출력으로 실행 결과를 보관할 수 있다. [저장 컬렉션](../../api/tests/postman)

## 개발·운영 경계

Mac 검증은 루프백과 합성 입력을 사용한다. 운영 담당 개발자는 `.env.example`에서 검증된 릴리스의 읽기 전용 Serving·FAISS 경로와 해당 경로에 접근할 수 있는 UID/GID를 지정한다. 검색이 필요한 경우 기존 내부 AI origin과 토큰을 환경에서 주입한다. Compose는 기본 `127.0.0.1:18092`에 게시한다. 배포 주소를 지정할 때는 승인된 LAN 또는 WireGuard 주소와 방화벽, 접속 허용 장비를 함께 확인한다. HTTP 공개 포트포워딩은 D23/D24의 사설 접근 정책 범위 밖이다. GPU API와 Spark UI는 별도 사설 서비스다. [운영 결정](../../docs/DECISIONS.md)

`/health`는 프로세스 생존 검사이고 Compose Healthcheck가 호출한다. `/ready`는 정상 데이터 세대 유무를 보고한다. `NABI_API_REFRESH_SECONDS`, `NABI_API_AI_TIMEOUT`의 기본은 5초다. 선택적 개발 CORS는 쉼표로 구분한 구체적인 HTTP origin과 `GET`·`POST`만 허용한다. 운영 같은 origin 구성에서는 비워 둔다. 자동 원격 텔레메트리와 액세스 로그는 비활성화했다. 환경값·요청 본문을 포함하지 않는 오류 코드를 돌려준다. 운영 서버 설치·전송·빌드는 개발자 실행 범위다.

## 학습 순서

1. `jobs/batch/publish_serving.py`에서 Silver 최신 리비전과 고정된 Gold·카탈로그·산업 Gold를 연결한다. Parquet를 읽어 쓰는 작업은 Spark가 수행하고 Serving은 부모 세대와 파일 SHA-256을 보존한다. `api/serving.py`의 staging·rename·포인터 교체로 완성 세대만 게시한다.
2. `api/repository.py`는 검증이 끝난 스냅샷 객체를 한 번에 바꾼다. `api/app.py`의 의존성이 요청 시작 시 객체 참조를 고정한다. 읽기 작업이 진행 중일 때 새 세대를 적용해도 기존 응답과 새 응답은 각자의 세대를 사용한다. 잘못된 새 세대는 검증에서 제외하고 이전 세대로 읽는다.
3. REST 경로가 사건·문서 등의 자원을 선택하고 HTTP 상태는 요청과 가용성 결과를 나타낸다. FastAPI와 Pydantic이 요청 범위·UTC offset·응답 구조를 검증하고 같은 모델에서 `/openapi.json`을 생성한다. 웹에서는 `limit`·`offset`·`total`로 페이지를 구성하고 세대 헤더가 바뀌면 첫 페이지부터 읽는다.
4. `api/service.py`가 도메인 조회와 필터를 제공한다. 검색 전용 동시성 슬롯과 짧은 AI 타임아웃으로 장애를 검색 경로에 한정한다. CORS는 브라우저의 origin 간 요청 권한이며 실제 네트워크 접근은 LAN/WireGuard·방화벽으로 제어한다.

## API 문서와 응답 예시

실행 중 `/openapi.json`이 정본이다. 로컬 검증에서 받은 [OpenAPI 파일](../../contracts/api/openapi.v1.json), [트렌드](../../contracts/api/examples/trends.json), [시계열](../../contracts/api/examples/timeline.json), [산업 그래프](../../contracts/api/examples/industries.json), [검색](../../contracts/api/examples/search.json) 응답은 합성 세대의 실제 HTTP 결과다. `stale`, `dataset`, `insufficient_baseline`, `null` 점수, 그래프 `truncated`와 전체 개수를 기준으로 Vue 화면의 상태 표시를 구성한다.

`verify_fixture_http`는 준비 후 Linux ARM64 Docker Backend로 일반 조회와 의미 검색을 각 40회씩 순차 전송한다. 검색 지연에는 Mock AI 왕복, FAISS, 메타데이터 조합이 포함된다. 실측은 작은 합성 데이터의 로컬 수치이며 운영 AMD64나 실제 A5000의 성능을 나타내지 않는다. [실제 수치와 검증 장부](../../docs/DEVELOPMENT_STATUS.md)
