# NABI 0.0.2 빌드·교체·롤백

0.0.2는 단일 출처 Topic Candidate와 데이터 컨테이너의 빌드 시점 실행 계정을 추가한다. 아래 예는 운영 데이터 작성자가 `1000:1000`인 환경을 기준으로 한다. Collector, Spark, Search 및 Backend의 기본값도 `1000:1000`이다. 호스트 데이터 작성자가 다른 경우에는 네 이미지를 같은 비루트 ID로 다시 빌드하고 Compose 설정도 맞춘다. 베이스 이미지에 등록된 ID와 이름에 충돌하면 빌드가 실패한다.

## 이미지 빌드

승인된 후보를 체크아웃한 저장소 루트에서 실행한다. 모든 빌드 컨텍스트는 `.`이다. [이미지별 역할과 마운트](README.md)

```bash
registry=denny415/ozam-platform
tag=0.0.2
git rev-parse HEAD
for target in collector spark search; do
  docker buildx build --platform linux/amd64 --load \
    --build-arg NABI_DATA_UID=1000 --build-arg NABI_DATA_GID=1000 \
    -f infra/ops/Dockerfile --target "$target" -t "$registry:nabi-$target-$tag" . || break
done
docker buildx build --platform linux/amd64 --load \
  --build-arg NABI_DATA_UID=1000 --build-arg NABI_DATA_GID=1000 \
  -f infra/backend/Dockerfile -t "$registry:nabi-backend-$tag" .
docker buildx build --platform linux/amd64 --load --build-arg VITE_ALLOW_DEMO=false \
  -f infra/web/Dockerfile -t "$registry:nabi-web-$tag" .
for service in collector spark search backend web; do
  docker image inspect --format '{{.Os}}/{{.Architecture}} {{.Id}}' "$registry:nabi-$service-$tag"
done
```

다섯 이미지에서 `linux/amd64`와 이미지 ID를 확인한다. 레지스트리에 올릴 때 이미지와 Git 커밋, 릴리스 태그 및 digest를 함께 기록한다. 태그가 이미 사용 중이면 새 릴리스 참조를 사용한다. Spark 이미지 하나를 Master·Worker·Driver에 사용한다. GPU는 BGE-M3 revision, CUDA 모드, 1,024차원 및 요청 계약이 동일해 기존 `denny415/ozam-platform:nabi-ai-gpu-0.0.1`과 Named Volume을 유지한다.

```bash
# 레지스트리 인증 이후 사용자가 수행한다.
for service in collector spark search backend web; do
  docker push "$registry:nabi-$service-$tag" || break
done
```

## 운영 전 합성 컨테이너 점검

운영 데이터와 분리된 `1000:1000` 소유의 합성 볼륨을 준비한다. 테스트 루트는 750, 비공개 디렉터리와 파일은 각각 700, 600을 사용한다. 전용 `.nabi-volume-id`와 같은 설정값을 지정한다.

- Collector·Spark·Search는 엔트리포인트의 `exec` 하위 명령을, Backend는 엔트리포인트의 명령 인자를 사용한다. `id`, `id -u`, `id -g`, `whoami`, `getent passwd 1000`, `getent group 1000`에서 사용자·그룹 `nabi`와 ID `1000:1000`을 확인한다.
- 같은 경로에서 `python -c 'import os,pwd,grp,tempfile; print(pwd.getpwuid(os.getuid()).pw_name,grp.getgrgid(os.getgid()).gr_name,os.environ["HOME"],tempfile.gettempdir())'`를 실행한다. 기대 출력은 `nabi nabi /tmp /tmp`다. 읽기 전용 루트에서 `/tmp`에 파일이 생성돼야 한다.
- Spark Master의 Worker `ALIVE`를 확인한다. Driver에서 합성 Bronze → Silver AvailableNow 작업을 제출해 Worker 실행, Silver 레코드와 체크포인트를 대조한다. Backend는 같은 UID/GID로 600 파일을 읽고 데이터 마운트 쓰기는 거부돼야 한다.
- 실행 UID/GID의 불일치, 다른 유효한 비루트 빌드 UID/GID, 데이터 마운트 누락 및 식별자 불일치를 확인한다. 설정 불일치는 Job 또는 JVM 시작 전에 실패해야 한다. 해당 검사는 호스트 passwd/group의 연결 없이 수행한다.

## 기존 데이터 서버 교체

1. 기존 `data.env`, 비공개 서비스 환경 파일, 프로젝트 이름, 운영 설정과 0.0.1 이미지 참조를 보관한다. 임시 `compose.override.yaml`과 `runtime-identity/`도 롤백용으로 보관한다. `findmnt --mountpoint /data`로 기존 영속 마운트를 확인한다. `/data/nabi`, 체크포인트, 수집 승인·원장, 벡터와 볼륨 ID의 기존 경로를 유지한다.
2. 기존 데이터를 연결하는 0.0.2 Compose와 환경 파일을 지정한다. 기존 파일을 보관하고 다섯 이미지 참조만 새 태그로 갱신한다. `NABI_DATA_UID=1000`, `NABI_DATA_GID=1000`, `NABI_SPARK_DATA_DIR=/data/nabi`를 확인한다. 실제 Topic은 기존 승인 범위의 `NABI_API_TOPIC_REAL_ROOT=/nabi/data`와 `NABI_WEB_TOPIC_DATASET=real`로 선택한다. 수집·임베딩·검색 권리 설정과 접속 바인드는 기존 승인 범위를 따른다.
3. `-f`로 기본 Compose만 선택해 정적 검사와 pull을 먼저 한다. 같은 프로젝트의 기존 작성자와 스케줄러를 정상 종료한 뒤 새 서비스를 기동한다. 변수는 배포 환경의 절대 경로로 지정한다.

```bash
data_compose=(docker compose --env-file "${NABI_RELEASE_DATA_ENV:?set the deployment env file}"
  -f "${NABI_RELEASE_COMPOSE:?set the 0.0.2 compose file}")
"${data_compose[@]}" config --quiet
"${data_compose[@]}" pull
# 기존 작성자와 스케줄러 정상 종료 후
"${data_compose[@]}" up -d
"${data_compose[@]}" ps
"${data_compose[@]}" logs --tail 50 spark-master spark-worker spark-driver backend
```

4. Worker 등록, Driver와 Backend·Web 상태를 확인한다. 일반 실제 모드에서 웹의 `/`가 `/topics`를 열고 확정 Topic과 후보를 각각 표시하는지 확인한다. 새 `topic_candidates` Job의 결과는 `/topics/candidates`에서 조회한다. 후보가 없으면 200 빈 결과가 가능하다. 독립 출처가 부족하면 확정 Topic 목록이 비어 있을 수 있다. `/status`에서 Backend 응답, Topic Serving의 활성 게시물과 Event Serving의 상태, 수집 주기와 마지막 Job을 대조한다. GPU 값은 배치가 남긴 마지막 준비 점검이다. [운영 상태 증거](../../contracts/api/operations_status_v1.md)
5. 새 이미지에서 사용자 조회, 비공개 데이터 읽기, Spark 처리, 후보 조회를 검증한 뒤 임시 override가 빠진 구성을 확정한다. 기존 override 파일과 이전 태그를 보관한다.

## 롤백

새 버전 작성자를 정상 종료하고 이전 Compose·0.0.1 이미지 참조·환경 파일과 이전 임시 override를 명시적으로 선택해 같은 프로젝트에서 기동한다. Candidate 전용 게시물과 실행 원장은 이전 경로에 영향을 주지 않는다. 기존 작성자 UID/GID, 볼륨 ID, 체크포인트 경로와 GPU 모델 볼륨이 이전과 맞는지 확인한다. 교체나 롤백을 위해 데이터 볼륨을 지우거나 소유권을 일괄 변경할 필요가 없다.
