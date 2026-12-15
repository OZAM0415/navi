# NABI 0.0.3 배포와 복구

`0.0.3`은 제안 버전이다. 기존 배포 기준은 `0.0.2`이고 운영자가 적용한 R01a 이미지의 실제 참조는 `docker compose images`로 확인한다. 이 절차는 개발자가 변경을 승인해 커밋한 뒤 Mac과 `nabi-data-01`에서 실행한다. 적용 전후에 기존 Compose 프로젝트, 영속 마운트, 데이터 작성 UID/GID, 모델 캐시를 사용한다. [이전 릴리스](RELEASE_0.0.2.md) · [운영 구성](README.md)

## Mac에서 이미지와 배포 파일 준비

| 이미지 이름 | Compose 변수 | Dockerfile과 타깃 |
| --- | --- | --- |
| `denny415/ozam-platform:nabi-collector-$tag` | `NABI_COLLECTOR_IMAGE` | `infra/ops/Dockerfile`의 `collector` |
| `denny415/ozam-platform:nabi-spark-$tag` | `NABI_SPARK_IMAGE` | `infra/ops/Dockerfile`의 `spark`. Master·Worker·Driver가 공유한다. |
| `denny415/ozam-platform:nabi-search-$tag` | `NABI_SEARCH_IMAGE` | `infra/ops/Dockerfile`의 `search`. `topic-indexer`가 사용한다. |
| `denny415/ozam-platform:nabi-backend-$tag` | `NABI_BACKEND_IMAGE` | `infra/backend/Dockerfile` |
| `denny415/ozam-platform:nabi-web-$tag` | `NABI_WEB_IMAGE` | `infra/web/Dockerfile`. `VITE_ALLOW_DEMO=false`를 지정한다. |
| `denny415/ozam-platform:nabi-ai-gpu-0.0.1` | `NABI_AI_GPU_IMAGE` | 기존 이미지 참조 예시. 새 문서 토큰 이름을 GPU 서버에서 쓰는 경우에만 `infra/ai/Dockerfile.gpu`로 교체한다. |

기존 GPU 이미지의 `/internal/v1/embeddings`는 `real`·`policy-news`·`title`과 동일한 고정 CUDA 모델을 받는다. GPU 서비스에는 이전 이름인 `NABI_AI_ENABLE_REAL_PREVIEW=1`, `NABI_AI_REAL_PREVIEW_TOKEN`을 사용한다. Driver에는 동일한 문서 자격 증명을 `NABI_AI_REAL_DOCUMENT_TOKEN`에 넣거나 기존 변수명을 유지할 수 있다. 기존 `NABI_AI_GPU_IMAGE`와 `NABI_AI_MODEL_VOLUME`을 확인한 뒤 재사용한다. 질의·산업 프로파일 토큰은 각 기능의 기존 별도 설정을 사용한다. [전송 계약](../../contracts/ai/embedding_v1.md) · [GPU Compose](compose.gpu.yaml)

기존 0.0.2와 같은 Buildx 절차를 사용한다. `NABI_APPROVED_COMMIT`과 `NABI_DATA_UID`, `NABI_DATA_GID`는 개발자가 확정한 커밋과 실제 데이터 소유 UID/GID다. 빌드 컨텍스트 `.`는 승인 커밋의 아카이브를 푼 전용 디렉터리다. 다섯 이미지는 같은 `0.0.3-<12자리 커밋>` 태그를 쓰고 이미 게시된 태그는 보존한다.

```bash
: "${NABI_APPROVED_COMMIT:?승인 커밋 지정}"
: "${NABI_DATA_UID:?기존 작성 UID 지정}"
: "${NABI_DATA_GID:?기존 작성 GID 지정}"
commit=$(git rev-parse --verify "${NABI_APPROVED_COMMIT}^{commit}")
tag="0.0.3-$(git rev-parse --short=12 "$commit")"
registry=denny415/ozam-platform
build_context=$(mktemp -d)
(
  set -euo pipefail
  git cat-file -e "$commit:analysis/source_scope.py"
  git cat-file -e "$commit:jobs/batch/topic_singletons.py"
  git cat-file -e "$commit:infra/ops/RELEASE_0.0.3.md"
  git archive "$commit" | tar -x -C "$build_context"
  cd "$build_context"
  for target in collector spark search; do
    docker buildx build --platform linux/amd64 --load \
      --label "org.opencontainers.image.revision=$commit" \
      --build-arg "NABI_DATA_UID=$NABI_DATA_UID" --build-arg "NABI_DATA_GID=$NABI_DATA_GID" \
      -f infra/ops/Dockerfile --target "$target" -t "$registry:nabi-$target-$tag" .
  done
  docker buildx build --platform linux/amd64 --load \
    --label "org.opencontainers.image.revision=$commit" \
    --build-arg "NABI_DATA_UID=$NABI_DATA_UID" --build-arg "NABI_DATA_GID=$NABI_DATA_GID" \
    -f infra/backend/Dockerfile -t "$registry:nabi-backend-$tag" .
  docker buildx build --platform linux/amd64 --load --build-arg VITE_ALLOW_DEMO=false \
    --label "org.opencontainers.image.revision=$commit" \
    -f infra/web/Dockerfile -t "$registry:nabi-web-$tag" .
  for service in collector spark search backend web; do
    image="$registry:nabi-$service-$tag"
    test "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image")" = linux/amd64
    test "$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image")" = "$commit"
  done
)
```

기존 레지스트리 인증이 완료된 뒤 `docker push "$registry:nabi-$service-$tag"`를 다섯 이미지에 실행하고 출력한 manifest digest를 기록한다. 운영 env의 이미지 참조는 이 태그 또는 `registry/repository@sha256:…`를 지정한다. 운영 서버의 `docker compose pull`은 이미지 전송을, 다음 아카이브는 Compose와 문서 전송을 담당한다.

```bash
bundle="nabi-ops-$tag.tar"
deploy_paths=(infra/ops/compose.yaml infra/ops/compose.gpu.yaml infra/ops/README.md
  infra/ops/RELEASE_0.0.3.md infra/ops/RELEASE_0.0.2.md infra/ops/check_compose.sh
  infra/ops/data.env.example infra/ops/gpu.env.example infra/ops/ai.env.example
  infra/ops/backend.env.example infra/ops/collector.env.example infra/ops/pipeline.env.example
  infra/ops/operations.example.json infra/ops/space.example.json infra/ops/topic-scoring.example.json)
git ls-tree -r --name-only "$commit" -- "${deploy_paths[@]}" > "$bundle.files.txt"
git archive --format=tar --output="$bundle" "$commit" -- "${deploy_paths[@]}"
test "$(git get-tar-commit-id < "$bundle")" = "$commit"
shasum -a 256 "$bundle" > "$bundle.sha256"
```

기존 승인 전송 경로로 아카이브, SHA-256, 파일 목록, 전체 커밋 ID 및 이미지 digest를 인계한다. 대상의 실제 `data.env`, 서비스별 `.env`, `operations.json`, 수집 설정 원장, `space`·`policy`·`scoring` 설정, 선택 산업 자산, 모델 볼륨은 기존 것을 연결한다. 새 작업 설정이 필요하면 이전 파일과 다른 경로에 복사해 편집한다. `data.env`에서 서비스 env 파일과 운영 JSON은 기존 볼륨을 가리키는 절대 경로를 사용한다. 배포 번들에는 실제 설정과 데이터가 들어가지 않는다. [기존 아카이브 절차](../README.md#승인된-릴리스-전송)

## nabi-data-01에서 검증하고 기동

이후 명령은 운영자의 Bash에서 실행한다. `bundle`, `NABI_DEPLOY_DIR`는 전달받은 파일명과 새 릴리스 디렉터리다. `NABI_EXISTING_PROJECT`, `NABI_PREVIOUS_DATA_ENV`, `NABI_PREVIOUS_COMPOSE`, `NABI_PREVIOUS_OPERATIONS_CONFIG`는 현재 운영값이다. `NABI_NEXT_DATA_ENV`, `NABI_NEXT_OPERATIONS_CONFIG`는 별도 파일로 준비한 새 값이다. `NABI_HOST_DATA`는 운영 데이터의 호스트 경로이며 `NABI_BACKUP`은 새 비공개 백업 디렉터리다. `NABI_API_ORIGIN`과 `NABI_WEB_ORIGIN`은 기존 호스트의 승인된 Backend·Web 주소다. 운영 셸에서 `set -x`와 전체 `docker compose config` 출력을 끈다. 검증이 실패하면 해당 단계에서 원인을 확인한다.

```bash
sha256sum -c "$bundle.sha256"
diff -u <(LC_ALL=C sort "$bundle.files.txt") \
  <(tar -tf "$bundle" | sed '/\/$/d' | LC_ALL=C sort)
mkdir "$NABI_DEPLOY_DIR"
tar -xf "$bundle" -C "$NABI_DEPLOY_DIR"

previous=(docker compose -p "$NABI_EXISTING_PROJECT" --env-file "$NABI_PREVIOUS_DATA_ENV"
  -f "$NABI_PREVIOUS_COMPOSE")
if [[ -n ${NABI_PREVIOUS_OVERRIDE:-} ]]; then previous+=(-f "$NABI_PREVIOUS_OVERRIDE"); fi
current=(docker compose -p "$NABI_EXISTING_PROJECT" --env-file "$NABI_NEXT_DATA_ENV"
  -f "$NABI_DEPLOY_DIR/infra/ops/compose.yaml")

"${previous[@]}" ps --all
"${previous[@]}" images
findmnt --target "$NABI_HOST_DATA"
test -s "$NABI_HOST_DATA/.nabi-volume-id"
umask 077
mkdir -m 700 "$NABI_BACKUP"
cp -p "$NABI_PREVIOUS_DATA_ENV" "$NABI_BACKUP/data.env"
cp -p "$NABI_PREVIOUS_COMPOSE" "$NABI_BACKUP/compose.yaml"
cp -p "$NABI_PREVIOUS_OPERATIONS_CONFIG" "$NABI_BACKUP/operations.json"
if [[ -n ${NABI_PREVIOUS_OVERRIDE:-} ]]; then cp -p "$NABI_PREVIOUS_OVERRIDE" "$NABI_BACKUP/compose.override.yaml"; fi
"${previous[@]}" images > "$NABI_BACKUP/images.txt"
"${previous[@]}" config --images > "$NABI_BACKUP/image-refs.txt"
```

1. 현재 이미지와 컨테이너의 정상 상태, 마운트, 볼륨 ID, 작성 계정을 확인한다. 백업한 env·Compose가 가리키는 기존 `collector.env`, `pipeline.env`, `backend.env`, 이전 `rights` 파일 및 GPU 환경을 보존한다. 환경 파일 이름이 같아도 새 릴리스용 파일을 다른 경로에 둔다.
2. `NABI_SPARK_STATUS`는 기존 Spark Master의 호스트 UI URL과 `/json/` 경로다. 기본 UI 포트는 `18088`이다. Job 상태를 보고 Spark의 활성 앱과 Driver가 없는 시점을 선택한다. 스케줄 일시 정지는 `collector`, `spark-driver`, `topic-indexer`만 대상으로 한다.

```bash
"${previous[@]}" exec -T spark-driver python -B -m jobs.operations_runner --config /run/nabi/operations.json status
curl -fsS "$NABI_SPARK_STATUS" | python3 -c 'import json,sys; m=json.load(sys.stdin); print({"status": m["status"], "workers": sum(w["state"]=="ALIVE" for w in m["workers"]), "apps": len(m["activeapps"]), "drivers": len(m.get("activedrivers", []))})'
"${previous[@]}" stop collector spark-driver topic-indexer
for profile in topic-profile.json topic-candidate-profile.json; do
  if [[ -f "$NABI_HOST_DATA/$profile" ]]; then cp -p "$NABI_HOST_DATA/$profile" "$NABI_BACKUP/$profile"; fi
done
```

3. 기존 정상 G01/S01의 논리·물리 참조는 직전 HTTP 결과 또는 저장된 프로필이 가리키는 불변 게시물에서 기록한다. 설정은 `dataset=real`, 승인한 `scoring.sources=["policy-news"]`, `enable_document_embedding=false`로 준비한다. 기본 UI는 `NABI_WEB_TOPIC_CATALOG_VERSION=1`로 검증하고 `NABI_WEB_TOPIC_DATASET=real` 및 `NABI_API_TOPIC_REAL_ROOT=/nabi/data`를 유지한다. 새 Job의 `rights` 키는 생략해도 된다. `collection_approval`과 기존 수집 예산은 별개다. Spark·Indexer의 이미지는 반드시 같은 릴리스여야 한다.
4. 이미지를 내려받은 다음 Master·Worker와 읽기 서비스만 기동한다. 설정을 검증할 때는 `--quiet`를 사용한다. 아래 네 컨테이너가 정상이어도 Publisher는 아직 꺼진 상태다. `/ready`는 Event 데이터 상태이므로 Backend의 기본 기동은 `/health`로 확인한다.

```bash
"${current[@]}" config --quiet
"${current[@]}" pull collector spark-master spark-worker spark-driver topic-indexer backend frontend
"${current[@]}" up -d --wait --wait-timeout 120 --no-deps spark-master
"${current[@]}" up -d --wait --wait-timeout 120 --no-deps spark-worker backend frontend
"${current[@]}" ps --all
curl -fsS "$NABI_API_ORIGIN/health"
curl -fsS "$NABI_WEB_ORIGIN/healthz"
```

### 기존 문서의 소스 분포와 dry-run

`scoring.sources`의 위치는 운영 JSON의 `scoring` 경로가 가리키는 파일 안이다. Collector와 Bronze 파티션은 `policy-news`를 기록한다. Silver는 `source=policy-news`, `is_mock=false`를 보존한다. 대기열의 `pending` 및 이전 `blocked_source_rights`에서 같은 출처·문서 ID·최신 리비전을 선택한다. Topic Input과 하위 작업은 `real`·`policy-news`·고정 BGE-M3 CUDA 입력과 같은 상위 세대를 검증한다. 이전 161건은 운영에서 한 시점에 관찰한 값이다. 다음 명령은 현재 리비전 수, 저장된 고유 리비전 수와 대기열 표식 분포를 각각 집계한다. 제목·벡터·기사 ID는 출력하지 않는다. [소스 설정 예시](topic-scoring.example.json) · [최신 리비전 선택](../../jobs/streaming/bronze_to_silver.py)

```bash
local_driver() {
  "${current[@]}" run --rm --no-deps --pull never -T \
    -e SPARK_LOCAL_IP=127.0.0.1 \
    -e 'PYSPARK_SUBMIT_ARGS=--master local[1] --conf spark.ui.enabled=false --conf spark.sql.warehouse.dir=/tmp/nabi-warehouse pyspark-shell' \
    spark-driver exec "$@"
}
local_driver python -B - <<'PY'
from pathlib import Path
from pyspark.sql import SparkSession
from jobs.operations_pipeline import load, read
from jobs.silver_snapshot import batch_directories
from jobs.streaming.bronze_to_silver import read_current_documents

config = load(Path('/run/nabi/operations.json'))
target = config.silver_real
state = config.workspace / 'embeddings' / 'v1/real/cuda'
print({'dataset': config.dataset, 'scoring_sources': read(config.scoring)['scoring']['sources'],
       'silver_present': target.is_dir(), 'embedding_state_present': state.is_dir()})
batches = batch_directories(target)
if not batches:
    raise SystemExit('no_committed_silver_batches')
spark = SparkSession.builder.appName('nabi-silver-source-audit').getOrCreate()
try:
    def report(label, rows, *fields):
        print(label)
        rows.groupBy(*fields).count().orderBy(*fields).show(truncate=False)
    documents = spark.read.parquet(*(str(batch / 'documents') for batch in batches))
    queue = spark.read.parquet(*(str(batch / 'embedding_pending') for batch in batches))
    report('stored_revisions', documents.select('source', 'is_mock', 'doc_id', 'revision_id').distinct(),
           'source', 'is_mock')
    report('latest_documents', read_current_documents(spark, target, batches=batches), 'source', 'is_mock')
    report('queue_markers', queue, 'source', 'is_mock', 'status')
finally:
    spark.stop()
PY

: "${NABI_SILVER_ROOT:?운영 JSON의 컨테이너 silver 경로 지정}"
: "${NABI_TOPIC_WORKSPACE:?운영 JSON의 컨테이너 workspace 경로 지정}"
local_driver python -B -m jobs.embedding_pending --dataset real --dry-run \
  --silver-root "$NABI_SILVER_ROOT" --state-root "$NABI_TOPIC_WORKSPACE/embeddings"
```

조회 자체는 운영 데이터를 쓰지 않는다. `latest_documents`와 `stored_revisions`는 리비전 이력 때문에 차이가 날 수 있다. `queue_markers`는 저장된 행 수이며 분석 적격 대상은 dry-run의 `queue_candidates`다. `would_embed`는 새 처리가 필요한 수, `already_embedded`는 재사용할 수, `already_failed`와 `deferred`는 이전 영구 실패와 재시도 대기다. 없는 집계는 0일 수 있다. `legacy_queue_count`는 이전 Silver 표식의 수이며 `recoverable_blocked_state`는 소비자 상태의 예전 차단을 복구하는 수다. 이전 릴리스가 이미 영구 실패로 기록한 건은 이 복구에서 자동으로 초기화되지 않는다.

### A5000 인증, 순차 분석 및 게시 검증

GPU 서버의 기존 Compose에서 `ai-gpu`가 healthy이고 `nvidia-smi`에서 기존 A5000을 확인한다. 아래 명령은 기존 사설 연결로 `/ready`의 BGE-M3 모델과 문서 인증을 확인한다. 빈 요청의 `422 invalid_batch_size`는 인증·실제 소스·모델 검사를 통과했다는 응답이다. 이 확인에는 기사 전송과 GPU 추론이 들어가지 않는다.

```bash
local_driver python -B - <<'PY'
from pathlib import Path
from ai.consumer import DeliveryError, EmbeddingClient, document_embedding_token
from ai.contract import DIMENSION, model_for
from jobs.operations_pipeline import load, local_status

config = load(Path('/run/nabi/operations.json'))
token = document_embedding_token()
model = model_for('cuda')
if not token or not config.ai_origin:
    raise SystemExit('document_gpu_configuration_missing')
try:
    status = local_status(config.ai_origin.rstrip('/') + '/ready')
    expected = {**model.identity(), 'status': 'ready', 'dimension': DIMENSION, 'inference_mode': 'cuda'}
    if any(status.get(key) != value for key, value in expected.items()):
        raise SystemExit('document_gpu_model_mismatch')
    EmbeddingClient(config.ai_origin, token, timeout=3).verify_document_access(model)
except DeliveryError as error:
    raise SystemExit(str(error)) from None
except (OSError, ValueError):
    raise SystemExit('document_gpu_unavailable') from None
print('document_gpu_authenticated cuda 1024')
PY
```

새 운영 JSON의 `enable_document_embedding`을 `true`로 바꾼다. 아래 단발 컨테이너는 매 실행에 파일을 새로 마운트한다. Cluster Driver와 Worker가 통신할 수 있도록 기존 Spark 설정의 `spark-driver` 별칭을 사용한다. 스케줄러를 정지한 채 한 명령씩 실행하고, Spark UI의 활성 앱이 0으로 돌아온 뒤 다음 명령을 실행한다.

```bash
driver() { "${current[@]}" run --rm --no-deps --pull never --use-aliases -T spark-driver exec "$@"; }
process() { driver python -B -m jobs.operations_runner --config /run/nabi/operations.json process "$@"; }
process --job silver
process --job embedding
process
```

`--job silver`에서 현재 Bronze를 근거로 검증된 Silver 결과를 확보한다. 임베딩의 `embedded`, `already_embedded`, `retryable_error`, `permanent_error`를 dry-run과 대조한다. 상태 파일 복구 시 필요한 키만 새로 저장된다. `/status`와 Runner `status`에서 `topic_input`, `topic_candidates`, `catalog`, `gold`, `industry`, `search_export`, `serving`의 결과·세대를 확인한다. v1 확정 Topic은 근거가 부족하면 0개일 수 있다. 공식 산업 프로파일과 거래표를 설정한 경우에만 I01 결과를 기대한다. 선택 `search=true`인 경우 아래 순서로 F01을 생성한 뒤 같은 G01에 연결한다.

```bash
"${current[@]}" run --rm --no-deps --pull never -T topic-indexer exec \
  python -B -m jobs.operations_runner --config /run/nabi/operations.json index
process --job serving
local_driver python -B -m jobs.operations_runner --config /run/nabi/operations.json status
```

검증된 결과는 `<workspace>/source-scope-v1`의 `input`, `candidates`, `catalog`, `gold-captures`, `gold`, `industry-captures`, `industry`, `search-snapshots`, `search`, `serving`에 있다. F01의 `search-handoff.json` 및 `search-receipts`는 정확한 G01과 교환본을 가리킨다. `/nabi/data/topic-profile.json`은 성공한 S01의 루트를, 별도 `topic-candidate-profile.json`은 성공한 후보의 Input을 가리킨다. 두 프로필은 공통 `silver-verification`을 읽는다. S01의 G01·FAISS 참조와 논리·물리 게시물 ID를 HTTP로 대조한다. 서로 다른 게시물의 결과를 합쳐 판정하지 않는다.

```bash
curl -fsS "$NABI_WEB_ORIGIN/api/v1/operations/status" |
  python3 -c 'import json,sys; m=json.load(sys.stdin); print(m["dataset"]); [print(c["name"], c["state"], c.get("generation"), c.get("publication"), c.get("counts")) for c in m["components"]]'
for endpoint in 'topics?limit=1' 'topics/documents?limit=1' 'topics/candidates?limit=1'; do
  curl -fsS "$NABI_WEB_ORIGIN/api/v1/$endpoint" |
    python3 -c 'import json,sys; m=json.load(sys.stdin); print({k:m[k] for k in ("dataset","topic_gold_generation","topic_input_generation","serving_generation","serving_publication","candidate_generation","features") if k in m}); print({"total": m.get("data",{}).get("total")})'
done
```

`/pipeline/documents`, `/topics`, `/topics/candidates`, `/status`에서 같은 프로필과 데이터 범위를 확인한다. 산업·검색이 비활성이면 그 상태를 확인한다. 의미 검색이 승인·설정된 환경에서는 `/topics/search`의 검색 결과와 F01 게시 참조를 대조한다. R01b는 별도 단발 Spark 작업이다. 새 Input을 정확히 지정해 게시한 뒤 `/api/v2/topics?limit=1`을 조회한다. R01b 화면 검증에는 `NABI_WEB_TOPIC_CATALOG_VERSION=2`를 지정해 Frontend를 다시 만들고 `/topics`를 조회한다. 활성 Input이 갱신되면 R01b 게시를 다시 실행해야 하므로 자동 운영 화면의 기본값은 이 배포에서 `1`이다.

```bash
: "${NABI_ACTIVE_INPUT:?Topic HTTP 결과에서 확인한 topic_input_generation 지정}"
driver python -B -m jobs.batch.topic_singletons \
  --profile /nabi/data/topic-profile.json --input-generation "$NABI_ACTIVE_INPUT"
curl -fsS "$NABI_WEB_ORIGIN/api/v2/topics?limit=1" |
  python3 -c 'import json,sys; m=json.load(sys.stdin); print(m["dataset"], m["topic_input_generation"], m["serving_publication"], m["data"]["total"])'
```

명시적으로 `enable_document_embedding=true`인 운영 JSON을 확인한 뒤 작성자 스케줄을 재개한다. Collector는 이전에 운영자가 활성화한 경우에만 재개한다. 기동 시 즉시 Job이 실행된다. 가용 Worker, `verified_completion`, 같은 리비전·모델 벡터의 재사용을 확인한다. 새 수집이나 닫힌 분석 창이 생기면 관련 Job의 새 세대가 정상이다.

```bash
"${current[@]}" up -d --no-deps spark-driver topic-indexer
# 이전 운영에서 수집을 활성화한 경우
"${current[@]}" up -d --no-deps collector
"${current[@]}" exec -T spark-driver python -B -m jobs.operations_runner --config /run/nabi/operations.json status
```

## 상황별 롤백

| 상황 | 확인과 복구 |
| --- | --- |
| 컨테이너 시작 실패 또는 데이터 경로 불일치 | `ps --all`, 마운트, UID/GID, 볼륨 ID, 보호 환경 파일의 경로를 대조한다. 경로 확인 전 작성자를 재기동하지 않는다. 기존 환경과 이미지로 아래 복귀를 실행한다. |
| GPU 연결·인증·추론 실패 | Driver 스케줄을 정지하고 새 설정의 `enable_document_embedding=false` 상태로 전환한다. 이전 GPU 이미지에서 문서 자격 증명을 확인한다. GPU를 교체했던 경우에만 이전 GPU 이미지·Compose·모델 볼륨을 되돌린다. 정상 연결 후 dry-run을 다시 확인한다. |
| Embedding 실패 | Runner의 `status`, 다음 시도 시각, 리비전·모델을 확인한다. 커밋된 Silver와 벡터를 보존한다. 전환 중단이 필요하면 기존 프로필과 이미지로 복귀한다. |
| Topic·Gold·I01 또는 F01 실패 | 오류가 난 세대와 정확한 상위 참조를 기록한다. Silver·임베딩·기존 게시물에 해당하는 경로를 보존한다. F01 회복에는 기존 Gold를 사용해 `process --job search_export`, `index`, `process --job serving`을 순서대로 실행한다. |
| S01 게시 또는 Backend·Web 조회 실패 | 프로필, 논리·물리 참조, `/health`와 Topic HTTP를 대조한다. 아래 절차로 기존 프로필과 Backend·Web 이미지를 복원한다. R01b 화면만 멈춘 경우 기존 v1 화면 설정으로 복귀할 수 있다. |

이전 구성 파일은 처음 사용한 경로와 Compose 프로젝트에 유지한다. 원래 운영 JSON과 이전 정책 파일, 이전 앱 이미지 참조를 함께 사용한다. 읽기 서비스와 작성자를 멈춘 상태에서 새 프로필을 보관하고, 이전에 확보한 프로필을 복원한다. 아래 복원은 기존 권한으로 실행하며, 임시 파일과 교체 대상은 같은 데이터 마운트에 둔다.

```bash
"${current[@]}" stop collector spark-driver topic-indexer frontend backend
rollback_profiles=$(mktemp -d "$NABI_HOST_DATA/.rollback-profiles.XXXXXX")
for profile in topic-profile.json topic-candidate-profile.json; do
  if [[ -f "$NABI_HOST_DATA/$profile" ]]; then cp -p "$NABI_HOST_DATA/$profile" "$rollback_profiles/$profile"; fi
  if [[ -f "$NABI_BACKUP/$profile" ]]; then
    cp -p "$NABI_BACKUP/$profile" "$NABI_HOST_DATA/.$profile.rollback"
    mv -f "$NABI_HOST_DATA/.$profile.rollback" "$NABI_HOST_DATA/$profile"
  elif [[ -f "$NABI_HOST_DATA/$profile" ]]; then
    mv "$NABI_HOST_DATA/$profile" "$rollback_profiles/active-$profile"
  fi
done
"${previous[@]}" config --quiet
"${previous[@]}" up -d --no-deps --wait --wait-timeout 120 spark-master
"${previous[@]}" up -d --no-deps --wait --wait-timeout 120 spark-worker backend frontend
curl -fsS "$NABI_WEB_ORIGIN/api/v1/topics/documents?limit=1" |
  python3 -c 'import json,sys; m=json.load(sys.stdin); print(m["dataset"], m["serving_generation"], m["serving_publication"])'
# 기존 정상 게시를 확인한 뒤 원래 활성 상태에 맞춰 작성자 재개
"${previous[@]}" up -d --no-deps spark-driver topic-indexer
```

이전 Reader는 이전 권리와 현재 Silver 리비전도 검증한다. 배포 후 새 Silver가 게시돼 이전 프로필과 호환되지 않으면 이전 이미지로 기동해도 조회가 준비되지 않을 수 있다. 당시 데이터나 체크포인트를 덮어쓰는 대신 이전 버전에서 호환되는 게시를 검증해 재생성하거나 새 Reader와 검증된 게시를 복구한다. 새 `pending`을 처리할 수 없는 이전 Driver로 복귀한 경우 해당 행은 새 Driver에서 처리한다. 기존 HDFS 원본, Bronze·Silver·벡터, 체크포인트, Job 원장과 이전·신규 산출물은 보존한다.
