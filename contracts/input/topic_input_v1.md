# Topic 입력 세대 v1

기존 Silver v1의 확정 배치와 완료 임베딩을 읽는 독립 Batch 입력 빌더다. `dataset=mock`과 `source=mock`의 합성 자료만 게시한다.

- 현재 문서의 최신 리비전을 먼저 고르고 전체 모델 공간이 일치하는 완료 벡터와 조인한다. 최신 리비전 차단 시 이전 리비전으로 대체하지 않는다.
- 멤버는 `dataset`, `source`, `doc_id`, `revision_id`, 원천·수집 ID, Bronze 해시, 관측 시각, 임베딩 키와 벡터 해시, `persist_vector` 및 `analyze`의 판정 ID를 가진다. 제목과 URL은 게시하지 않는다.
- `generations/<generation>/`에 manifest, 멤버, 벡터, 변경 JSONL을 게시한다. Manifest는 Silver·권리 세대·임베딩 공간, 입력 해시, 부모 세대와 파일 체크섬을 고정한다. 이전 멤버와 비교해 추가·교체·제거·판정 변경을 기록한다.
- 세 JSONL의 각 행은 필수 키가 있는 JSON 객체여야 한다. `members.jsonl`은 위의 문서·출처·권리 필드를, `vectors.jsonl`은 `embedding_key`와 `vector`를 가진다. `changes.jsonl`은 `change_id`, `dataset`, `source`, `doc_id`, `kind`, `previous_revision_id`, `revision_id`를 가지며 제거 행에는 `reason`과 `decision_id`도 필요하다. 이전·현재 리비전이 없는 경우 해당 키의 값은 `null`이다.
- 읽기는 물리 체크섬을 대조한 뒤 행의 객체 형식과 필수 키를 확인하고 기존 변경 ID와 논리 다이제스트를 검증한다. 구조가 잘못된 행이 있으면 해당 세대의 입력 검증이 실패한다. `read_current()`는 기존 기준으로 적격 이전 세대를 검증하며 제공 가능한 세대가 없으면 `None`을 반환한다. 정확 참조를 사용하는 호출자는 지정 세대를 검증한다.
- 비공개 staging에서 완성한 뒤 정책 락 아래 최신 권리를 재검증하고 포인터를 교체한다. 동일 활성 입력은 같은 세대를 재사용한다. 실패 시 이전 포인터가 유지된다. 읽기·복구 전에 최신 권리와 무결성을 확인하며, 교체·제거가 있었다면 이전 세대를 자동 제공하지 않는다.
- 출력은 기존 Silver/임베딩 경로와 분리한다. 검증 상한 초과 시 전체 게시를 보류한다. 기존 Event·Gold·HTTP 계약과 Topic 군집화는 이 Batch의 범위 밖이다.
