# D01 실제 데이터 개발 미리보기

기준 `0998404172dd1cc7bf53d13f274d1e2ffda34106`, 작업 브랜치 `feat/d01-real-preview`. 루프백에서 제한된 현행 정책뉴스와 한국은행 2020년 전국 생산자가격 통합대분류 실측표를 사용하는 미리보기다. 공개 화면과 운영 전환은 D02 품질 평가 이후의 승인 대상이다. 신규 출처, 28일 기준선 확보, 후속 연도 거래표는 첫 미리보기와 별도로 진행한다. [D01a 준비 기록](D01_SOURCE_READINESS.md) · [Topic API 계약](../contracts/api/topic_v1.md)

## 기존 입력과 실행 승인

| 입력 | 재사용 범위와 상태 |
| --- | --- |
| 정책뉴스 11건 | 기본 저장소의 `.data/spark-dev/verify-real-silver.y5xpqB/silver/v1/real`에 별도 표본의 Silver 문서·계보·Pending이 있다. 승인 뒤 첫 실행은 이 작은 모집단으로 한다. |
| 과거 메타데이터 125건 | `.data/policy-news-history/silver-audit.meFQwG/silver/v1/real`에 별도 Silver가 있다. 두 배치 계열은 각각 선택한다. 체크포인트·번호가 다른 Silver 배치 디렉터리를 합치지 않는다. |
| 정책뉴스 이용 권리 | 기존 Pending은 136건 모두 `blocked_source_rights`다. 승인한 문서·리비전·필드에 한해 `embed(title)`, `persist_vector(vector)`와 분석 대상 필드의 `analyze`를 등록한다. F01에는 별도의 `index_search(vector)`가 필요하며 제목·링크에는 해당 필드의 `persist_metadata`와 `display_evidence`가 필요하다. 표시 필드는 현재 권리 내에서만 반환한다. 승인한 모델·전송 대상·보존과 철회 조건을 증거와 함께 기록한다. |
| 수집 원장 | 기존 실행과 별도로 11월 24일 응답 선언·반환 불일치가 미해결 상태다. 일일 계정 한도 1,000회와 과거 조회 승인 34회 중 20회 사용·14회 잔여를 구분한다. 미리보기에는 추가 조회가 필요하지 않다. |
| 한국은행 실측 거래표 | `.data/industry-validation/bok-national-2020-producer-price-large-class.xlsx`의 SHA-256은 `52ead6419ade844a6db720885bf8ef9e8212f73b3459f9cb6174879a1c2b3858`이다. 기존 정규화 파일의 상품코드 33개와 1,089개 거래 셀을 재사용한다. 산업 프로파일 권리는 별도로 확인한다. |

실제 임베딩은 개발자가 승인한 내부 추론 대상으로만 실행한다. 문서 전송 전에 현재 `embed`와 벡터 저장 권리를 확인하며, 응답 후 저장 직전에도 현재 권리를 확인한다. 실제 질의 문자열에 대한 추론 전송은 개발 미리보기에서 비활성 상태다. 권리가 승인된 문서에 대해 F01을 구축하고 같은 공간의 준비된 테스트 벡터로 내부 검증할 수 있다. [권리 입력 계약](../contracts/input/source_rights_v1.md) · [기관 문의 원본](POLICY_NEWS_INQUIRY.md)

## 산업 의미 프로파일 33개

2020년 정규화 파일에서 확인한 공식 코드는 `A`, `B`, `C01`–`C14`, `D`–`T`다. 예를 들어 `A`는 농림수산품, `C01`은 음식료품, `J`는 정보통신 및 방송서비스다. 원본 표의 상품명이 코드의 기준이다. 행은 공급, 열은 사용이며 거래액은 백만원이다. [2020 정규화 계약](../contracts/industry/bok_2020_v1.md)

승인된 기존 로컬 자료에서는 33개 상품 각각의 공식 정의·대표 상품과 의미 프로파일 용도에 대한 확인 근거를 확보하지 못했다. 공식 2020년 분류 설명의 해당 표·페이지 및 공개 이용 범위를 확인한 다음, 상품명·정의·대표 상품마다 공식 URL·위치·자료 SHA-256과 검토 근거를 등록한다. 공식 설명이 없는 항목은 추가 확인 대기다. 보관·AI 전송·벡터 저장·분석·근거 표시를 각각 확인한다. 기존 I01의 `synthetic_fixture`는 합성 프로필에서만 쓴다. [공식 분류 자료와 이용 조건 확인 계획](D01_SOURCE_READINESS.md#한국은행-2020년-실측표와-산업-프로파일)

실제 I01 입력은 `generation_method=approved_bok_cuda`를 사용한다. 프로파일 파일은 33개 코드 각각에 공식 상품명, 정의, 포함 범위, 대표 상품, 검토자·검토 근거와 필드별 출처를 담는다. 모델 입력은 상품명·정의·포함 범위·대표 상품을 줄바꿈으로 이은 설명이다. 고정 BGE-M3 CUDA 공간, 표 원본 해시, 입력·벡터 및 요청·응답 해시, UTC 추론 시각을 기록한다. 권리 저장소에서 `bok-2020-product-profile`을 출처로, 상품코드를 문서 ID로 사용한다. 리비전은 프로파일 버전, 원본 표 해시와 `vector`·`inference`를 제외한 소스 행의 해시다. 이 리비전을 AI 전송 전에 고정한다. 권리가 만료·철회되거나 파일이 불완전하면 산업 기능은 `unavailable`로 남고 코어·검색은 각각 판단한다. 실측 거래 금액의 방향·부호·원본 셀은 기존 규칙을 따른다. [I01 실행 계약](TOPIC_INDUSTRY.md) · [운영 자동화](REAL_PIPELINE_OPERATIONS.md)

## 승인 이후 로컬 실행

새 전용 디렉터리를 작업공간의 `.data` 아래에 준비한다. 디렉터리는 실제 절대 경로를 사용하고 쓰기 권한을 개발 계정으로 제한한다. 원본 데이터는 그대로 보관하고 승인된 Silver 계열 하나의 완료 배치, `_stream.json`, 기존 `.writer.lock`을 전용 경로의 `silver/v1/real`에 복사한다. 복사본을 새 Spark Streaming 타깃으로 사용하면 기존 원본 계보와 체크포인트가 달라지므로 Silver 작성은 여기서 실행하지 않는다. 원래 경로와 해시를 별도 작업 기록에 남긴다. 승인 전에는 아래 [합성 재현](#합성-재현)만 사용한다.

다음 명령은 저장소 루트에서 기존 Spark·FAISS·Backend 환경으로 실행한다. `PREVIEW`, `APPROVED_AI_ENDPOINT`, `SILVER_AS_OF`는 개발자가 선정한 전용 절대 경로, 승인된 내부 추론 URL, UTC 오프셋을 포함한 Silver 컷오프다. 권리 파일은 승인된 증거로 만든 기존 Rights v1 저장소 및 잠금 파일을 준비한다. `PREVIEW/topic-policy.json`은 기존 임계값과 조합 정책을 유지한다. 모델 JSON에는 `real`, `BAAI/bge-m3`, `5617a9f61b028005a4858fdac845db406aefb181`, `title-v1`, `cuda`, 1024 차원을 명시한다. 기존 Mock 모델·권리·출력은 재사용 경로에 포함하지 않는다.

```bash
# 점검 전용 실행은 AI 클라이언트를 구성하지 않는다.
python -B -m jobs.embedding_pending --dataset real --inference-mode cuda \
  --silver-root "$PREVIEW/silver" --state-root "$PREVIEW/embeddings"

# 승인된 문서·용도와 승인된 내부 추론 대상이 확보된 뒤 실행한다.
# AI 서버의 CUDA 모드에서 NABI_AI_ENABLE_REAL_PREVIEW=1 및 전용 토큰을 설정한다.
python -B -m jobs.embedding_pending --dataset real --inference-mode cuda \
  --silver-root "$PREVIEW/silver" --state-root "$PREVIEW/embeddings" \
  --enable-real-preview --rights "$PREVIEW/rights.json" --endpoint "$APPROVED_AI_ENDPOINT"

python -B -m jobs.batch.topic_input --silver-root "$PREVIEW/silver" \
  --embedding-state "$PREVIEW/embeddings" --rights "$PREVIEW/rights.json" \
  --space "$PREVIEW/space.json" --as-of "$SILVER_AS_OF" --output "$PREVIEW/input"
python -B -m jobs.batch.topic_catalog --input-root "$PREVIEW/input" \
  --rights "$PREVIEW/rights.json" --space "$PREVIEW/space.json" \
  --policy "$PREVIEW/topic-policy.json" --catalog "$PREVIEW/catalog" --unit d01-preview
```

AI 서버와 Pending 실행의 전용 `NABI_AI_REAL_PREVIEW_TOKEN`은 같은 값을 안전한 로컬 환경으로 전달한다. 기본 임베딩 서비스 토큰과 구분하고 커맨드·로그·문서에 기록하지 않는다. 분석에 필요한 독립 출처 근거가 확인된 경우에만 `--corroboration`의 데이터셋 `real` 파일을 추가한다. 반복 기사·한 원천의 재게시를 독립 기원으로 등록하지 않는다. 적격 근거가 부족하면 기존 알고리즘대로 후보가 보류되고 빈 목록을 반환할 수 있다.

Gold 설정은 `sources=["policy-news"]`, `time_basis="collected_at"`, 승인된 관측 범위를 사용한다. `ApproveDate`의 의미와 시간대가 확인되기 전에는 정책뉴스 게시·발생 시각으로 해석하지 않는다. 현재의 Silver 계보는 관측 하한을 보여 주며 완료 Coverage나 원천 0건을 증명하지 않는다. 관측 전용 결과의 `baseline_status=observation_only`와 `trend_score=null`을 유지한다. 게시 시각 기반 비교의 `insufficient_baseline`도 해제할 근거가 없다.

```bash
gold_inputs=(--silver-root "$PREVIEW/silver" --collection-root "$PREVIEW/collections"
  --input-root "$PREVIEW/input" --catalog "$PREVIEW/catalog" --rights "$PREVIEW/rights.json"
  --space "$PREVIEW/space.json" --policy "$PREVIEW/topic-policy.json")
# 검색을 함께 게시하는 경우 이 설정 캡처를 Gold보다 먼저 만든다.
python -B -m jobs.batch.topic_search_snapshot capture --capture-root "$PREVIEW/search-settings"
python -B -m jobs.batch.topic_gold capture "${gold_inputs[@]}" \
  --profile "$PREVIEW/scoring.json" --capture-root "$PREVIEW/captures"
python -B -m jobs.batch.topic_gold run "${gold_inputs[@]}" --capture "$GOLD_CAPTURE" \
  --gold-root "$PREVIEW/gold" --mode pit --active
```

`GOLD_CAPTURE`는 캡처 단계에서 반환한 경로다. `GOLD_PROFILE`은 `gold/v1/real/active/<settings_id>`, `GOLD_GENERATION`은 실행 출력의 정확한 64자리 generation이다. F01 사용 승인이 있으면 `SEARCH_CAPTURE`에 먼저 생성한 검색 설정 캡처의 경로를 넣고 다음 명령을 실행한다. 산업은 승인 프로파일이 있을 때 기존 I01 `capture --rights`, `run`으로 같은 Gold generation에 연결한다. I01/F01가 미승인이면 해당 선택 인자 없이 S01을 게시할 수 있다.

```bash
scope=(--silver "$PREVIEW/silver/v1/real" --collections "$PREVIEW/collections"
  --input "$PREVIEW/input" --catalog "$PREVIEW/catalog" --rights "$PREVIEW/rights.json"
  --space "$PREVIEW/space.json" --policy "$PREVIEW/topic-policy.json" --topic-gold-profile "$GOLD_PROFILE"
  --topic-gold-generation "$GOLD_GENERATION" --mode pit --active)

python -B -m jobs.batch.topic_search_snapshot export "${scope[@]}" \
  --capture "$SEARCH_CAPTURE" --snapshot "$PREVIEW/snapshots/first"
python -B -m jobs.batch.topic_search build "${scope[@]}" \
  --snapshot "$PREVIEW/snapshots/first" --search-root "$PREVIEW/search"
python -B -m jobs.batch.topic_serving "${scope[@]}" --serving-root "$PREVIEW/serving" \
  --search-root "$PREVIEW/search" --search-snapshot "$PREVIEW/snapshots/first" \
  --search-publication "$SEARCH_PUBLICATION"
```

`SEARCH_PUBLICATION`은 검색 빌드가 반환한 정확한 물리 ID다. 로컬 프로필은 `$PREVIEW/topic-profile.json`에 작성한다. 필수 필드는 `serving_root`, `topic_gold_profile`, `silver`, `collections`, `input`, `catalog`, `rights`, `space`, `policy`이며 모두 같은 전용 루트 아래의 절대 경로다. 선택 기능을 사용할 때만 `industry_profile`·`industry_captures` 또는 `search_root`·`search_snapshots`를 함께 지정한다. Backend는 상대 경로와 연결 파일을 거부하며, 일반 앱은 여전히 Mock Topic 프로필을 선택한다. [프로필 스키마](../api/topic_profile.py) · [S01 계약](../contracts/serving/topic_v1.md)

```bash
# Backend와 Web을 각각 별도 터미널에서 실행한다.
NABI_REAL_PREVIEW_ROOT="$PREVIEW" python -B -m api.real_preview
node web/serve.mjs --real-preview
```

기존 Node 환경에서 `npm --prefix web run build`로 생성한 정적 화면을 사용한다. 전용 API는 `127.0.0.1:18696`, 웹은 `http://127.0.0.1:18697/topics`에서 연다. 화면에는 **실제 데이터 미리보기 · 품질 미검증** 표지가 표시된다. 활성 게시물이 없으면 Topic 경로가 `503 topic_serving_not_ready`를 반환한다. 정상 미리보기에서도 `no-store`, 현재 권리 재검증, 정확한 논리·물리 게시물 고정 및 409 재시작을 적용한다. 기존 Event 홈과 DEMO는 기존 서버에서 실행한다.

## 합성 재현

`tests.real_preview_scenario`는 정책뉴스와 같은 스키마의 합성 Bronze를 실제 Spark로 읽고 임의로 구성한 검증용 벡터를 전용 루트에 저장한다. 독립 증거가 없는 후보의 보류, 근거를 가진 합성 Topic 한 건, 관측 전용 Gold, 실물 FAISS 검색 및 Serving, 실제 루프백 Topic HTTP를 확인한다. 별도 Pending 테스트가 전송 전 권리와 최신 리비전, 응답 뒤 저장 권리 및 원본 불변성을 확인한다. 이 시나리오에서 `real`은 실행 경계를 검사하는 슬롯이며 소재는 모두 합성이다.

```bash
python -B -m tests.real_preview_scenario "$SYNTHETIC_RUN_ROOT"
```

Spark와 FAISS·FastAPI 런타임이 모두 보이는 기존 로컬 환경에서 실행한다. `SYNTHETIC_RUN_ROOT`는 비어 있는 기존 디렉터리가 아닌 아직 존재하지 않는 전용 절대 경로다. 이 테스트의 가짜 권리·독립 기원·벡터는 실제 경로로 이동하지 않는다. [재현 코드](../tests/real_preview_scenario.py) · [검증 기록](DEVELOPMENT_STATUS.md)
