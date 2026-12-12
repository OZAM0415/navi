# Topic Candidate v1

Candidate는 현재 Topic Input의 문서 중 Complete-link 조건으로 묶인 두 건 이상의 실험용 그룹이다. 같은 사본에 속한 모든 두 문서의 코사인 유사도가 설정값 이상이어야 한다. 단일 출처에서도 후보를 만들 수 있다. Confirmed Topic의 독립 기원 판정, `origin_ref`, `min_independent`, Catalog와 Gold/Serving 계약은 기존대로 적용한다.

## 생산과 게시

- `topic_candidates` Spark Batch는 현재 Topic Input의 최신 문서 리비전, 정확한 임베딩 키·벡터 해시, 전체 모델 공간을 사용한다. 문서 정렬과 Complete-link는 기존 구현을 재사용한다. 기존 정책의 문서 수와 쌍 비교 한도에서만 분석하고, 한도를 넘으면 게시하지 않는다.
- 운영 JSON의 `candidate_similarity_threshold`는 `(0, 1]` 범위의 숫자다. 생략 시 실험값 `0.60`을 쓴다. Confirmed Topic의 `discovery_min`을 읽거나 변경하지 않는다. 단독 문서는 게시하지 않는다. 각 그룹의 최소·최대는 그룹 안의 모든 문서 쌍을 기준으로 한다.
- 후보 저장 루트는 Topic Input의 형제 디렉터리 `candidates`다. `v1/<dataset>/<space_digest>/generations/<generation>.json`과 원자적으로 바꾸는 `current.json`을 쓴다. 후보 ID는 모델 공간과 순서가 고정된 정확한 문서 참조에, 세대 ID는 설정과 고정 Input을 포함한 전체 게시 결과에 연결된다. 동일한 정상 산출물은 재사용한다. 손상 또는 입력 불일치 시 제공을 중단한다. 같은 해시 주소의 손상 파일은 보존하며 자동 복구 범위에 포함하지 않는다.
- Job은 `topic_input` 이후에 실행한다. 이전 완료 결과는 정확한 Input과 현재 적격성을 검증한 뒤 재사용한다. 생성과 조회에 기존 실임베딩을 사용하며 Silver 재처리나 GPU 재추론을 요청하지 않는다. Candidate 처리 결과는 Catalog와 S01 실행의 선행조건에 넣지 않는다.
- 실제 API는 서버가 선택한 데이터 루트의 `topic-candidate-profile.json`을 사용한다. 새 프로필은 `input`, `silver`, `space`와 필요시 `silver_verification` 절대 경로를 가진다. 후보 Job의 완료를 검증한 뒤 게시한다. 이전 프로필은 기존 `rights` 경로를 읽을 수 있다.

## 소스 범위와 조회

제공 시 Spark 없이 Topic Input·Silver의 공유 잠금과 무결성 증거를 확인한다. 새 실제 후보는 현재 Input과 정확한 소스·문서 리비전·모델 공간을 사용한다. 기존 게시물은 이전 정책 기반 제공 계약을 적용한다. 최신 Silver와 Input이 불일치하면 후보 응답을 중단한다.

새 소스 범위 프로필에서는 정확한 Silver 리비전의 허용 메타데이터인 제목과 HTTP(S) 원천 링크를 제공한다. 이전 정책 기반 프로필에서 제목과 URL은 게시와 조회에서 각각 현재 `persist_metadata`·`display_evidence`를 충족한 경우에 표시한다. `source`·`doc_id`·`revision_id`를 함께 표시할 권리가 없으면 응답의 문서 ID와 리비전을 가린다. 제목과 URL은 개별 권리를 평가한다. 모두 표시 불가한 기사 행은 제외한다. 현재 분석 적격 그룹의 전체 문서 수는 권리로 가려진 표시 목록의 길이와 다를 수 있다. 최종 검증 도중 권리 효력 시각을 지나면 응답을 중단한다.

기존 Topic Catalog, 트렌드, 산업, 검색을 소비하는 경로는 이 산출물을 읽지 않는다. [HTTP 조회 계약](../api/topic_v1.md#topic-candidate-조회)
