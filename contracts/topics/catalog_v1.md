# Topic Catalog v1

합성 Topic Input v1을 사용하는 별도 카탈로그다. 저장 경로는 `v1/mock/<space-policy-key>/generations/<generation>.json`과 `current.json`이다. Generation은 canonical JSON의 SHA-256이며 파일명과 포인터에 기록한다. 봉투에는 스키마·알고리즘·정책 버전과 키, 임베딩 공간, 현재 입력·권리 세대, 부모 세대를 보존한다. 정책 변경은 별도 카탈로그 경로에 격리한다.

| 레코드 | 필드와 의미 |
|---|---|
| `topics` | `topic_id`, 최초 Anchor 문서·리비전 `birth`, 현행 `anchor`·벡터, `centroid`, `vector_sum`, `eligible_count`, 대표 문서·제목, 상태, 첫 생성 기준과 최근 관측 |
| `members` | Topic과 현재 문서 리비전의 다대다 연결. 문서 키·벡터 해시, primary/secondary 및 할당 근거를 포함한다. |
| `topic_events` | 기존 Event generation과 `event_id`, 공통 적격 문서 리비전의 근거. |
| `pending`·`changes` | 미할당·미승격 및 보류 사유, 입력 v1 변경 ID, 소속 변경·리비전·권리 철회 근거. |

Topic ID는 최초 Anchor의 데이터셋·문서·리비전과 ID 버전에서 생성한다. 현행 Anchor·대표 제목·Centroid가 바뀌어도 ID는 유지한다. 적격 문서가 없는 비활성 Topic에는 점수용 Anchor와 Centroid, 대표 제목을 제공하지 않는다. 최초 Anchor의 식별자는 이력과 ID에 한해 남긴다. 원천 제목은 Topic Input v1에 없으므로 별도의 합성 근거와 제목 표시 허용을 확인한 경우에만 저장한다.

## Streaming 증거

`enqueue`는 권리 검증된 현재 입력, 안전하게 읽을 수 있는 고정 카탈로그 세대 또는 null, 정책 키를 통지 파일에 기록한다. Spark의 `readStream.text`는 새 통지 파일을 발견한다. `foreachBatch`는 스키마 파싱·상한 검증 뒤 Driver에서 두 코사인을 독립 계산하고 다중 소속 후보를 기록한다. 결과에는 문서·리비전 참조와 두 점수를 저장하고, 매칭이 비어 있으면 Pending 후보다. 카탈로그 포인터는 Batch에서만 변경한다.

통지와 증거 키는 입력·카탈로그·정책 조합으로 고정한다. 증거를 쓴 뒤 Spark 커밋이 실패하면 동일 콜백이 기존 바이트를 대조한다. 체크포인트와 증거 루트는 입력·카탈로그·권리·큐 경로와 정책에 바인딩한다. 이미 더 최신 입력이 게시된 통지는 이전 벡터를 처리하지 않고 건너뛴다. Batch는 증거의 입력·정책·기준 카탈로그가 다를 때 최신 기준으로 다시 계산한다.
