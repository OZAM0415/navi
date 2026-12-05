# 사건·산업 분석 v1

## 입력과 세대

산업 Batch는 정상 추세 Gold의 `generation_id`와 `catalog_generation`을 읽고, 정확히 그 사건 카탈로그를 선택한다. 카탈로그가 이후 갱신돼도 Gold가 참조한 세대의 대표 문서를 사용한다. Gold의 사건 ID가 카탈로그와 다르거나 중복되거나 벡터 공간이 섞이면 게시를 중단한다. 벡터 공간은 데이터셋·모델 ID/revision·전처리 버전·실행 모드·차원이 모두 일치해야 한다. 현재 입력은 합성 `mock`에 한한다. [사건 카탈로그](../events/catalog_v1.md) · [추세 Gold](../gold/trends_v1.md)

- 공식 코드와 명칭은 한국은행 전국 2020년 실측 생산자가격 통합대분류표의 상품분류를 그대로 사용한다. KSIC 코드로 변환하려면 별도 대조표가 필요하다. [산업 거래 표 계약](bok_2020_v1.md)
- 프로파일에는 스키마 버전 1, `classification: BOK_2020_NATIONAL_PRODUCT_LARGE_CLASS`, 공간 정보 및 `profiles` 배열을 둔다. 각 항목은 `code`, `description`, `description_ref`, `vector`를 포함한다. 설명의 근거와 모델 버전을 고정하며 한 코드당 한 벡터를 받는다. 실제 모델을 호출하는 경로는 별도 승인 후 연결한다.
- 카탈로그 대표 문서 및 제품 설명 벡터를 L2 정규화한 공간에서 비교한다. `relevance_score`는 통과한 벡터의 코사인 값이다. 승인된 실험 임계값 이상을 점수 내림차순·코드 사전순으로 정렬하고 상한값까지만 보존한다. 커버리지로 비교한 코드 수와 공식 코드 수를 남긴다. 부분 프로파일에서 매칭이 없을 때는 비교한 범위의 `no_match`다.

## 네 개의 Parquet 테이블

| 테이블 | 주요 필드 |
|---|---|
| `event_industries` | `event_id`, `industry_code`, `industry_name`, 관련성 점수·순위, 상태, 프로파일 커버리지, 대표 `doc_id`·`revision_id`, 산업 설명과 증거 참조 |
| `industry_paths` | `event_id`, `anchor_industry_code`, `direction`, `hop_count`, `path_codes`, `route_id`, 경로별 공급·사용 코드와 거래액·셀을 포함하는 `links` |
| `industry_edges` | `event_id`, 공급·사용 코드, 원래 부호의 백만원 거래액, 원본 셀. 같은 사건에서 같은 거래 셀은 한 번만 기록한다. |
| `industry_nodes` | `event_id`, 실제 산업 코드 및 명칭, 의미 매핑에 직접 선택됐는지 여부 `is_mapped` |

모든 레코드는 `analysis_generation`, `gold_generation`, `catalog_generation`, `mapping_algorithm_version`, `classification`, 작성기관·배포처·원천 URL·기준 연도·가격·단위·시트·원본 SHA-256과 `limitations`를 보존한다. 산업 Gold 포인터는 추세 Gold와 별도 경로에 둔다. 추세와 산업을 함께 조회할 때 `event_id`와 `gold_generation`으로 연결한다.

## 방향과 경로

표의 행은 공급 상품, 열은 그 상품을 투입으로 사용하는 부문이다. 그래프의 실제 간선은 항상 **공급 → 사용** 순서로 저장한다. 기준 산업이 첫 공급이라면 `supply_downstream`, 마지막 사용자라면 `demand_upstream`이다. 자기 거래인 직접 1홉은 `within_industry`로 한 번 기록한다. 0인 셀은 원표에는 남고 그래프에서는 생략된다. 양·음의 거래액, 원래 셀과 백만원 단위를 유지한다. 2홉은 서로 다른 세 코드의 두 방향성 거래로 구성하며 합성 금액을 만들지 않는다.

메타데이터상 의미 유사도, 2020년의 실제 거래 기록, 향후 AI 영향 가설은 별도 근거다. 출력에는 예상 수혜·피해액이나 사건의 영향 방향 추정치를 넣지 않는다. 산업 점수는 기존 트렌드 점수 계산에 사용하지 않는다.

## 게시와 재실행

`<output-root>/v1/<settings-hash>/`에 Gold와 같은 게시 프로토콜을 쓴다. 설정 해시는 벡터 공간·임계값·경로 상한·프로파일 해시·한국은행 원본·상위 Gold 설정에 근거한다. 분석 세대의 정체성에는 상위 Gold/카탈로그 세대 및 원래 분석 시각을 포함한다. 네 테이블이 완료된 뒤 포인터를 교체하고, 같은 입력은 같은 세대를 재사용한다.
