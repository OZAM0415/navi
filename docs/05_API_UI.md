# API 및 UI 설계

## API (Application Programming Interface)
| Method | Path | 기능 |
|---|---|---|
| GET | /api/v1/trends | 기간, 국가, 주제, 정렬, cursor 필터 |
| GET | /api/v1/trends/{id} | 트렌드 지표 및 요약 |
| GET | /api/v1/trends/{id}/timeline | 시간창별 관심도 및 기준선 |
| GET | /api/v1/trends/{id}/sentiment | 출처별 감성 및 표본 수 |
| GET | /api/v1/trends/{id}/graph?depth=2 | 영향 그래프, 최대 depth 3 |
| GET | /api/v1/relations/{id}/evidence | 관계 근거 및 검증 상태 |
| GET | /api/v1/nodes/{id}/neighbors | 연관 노드 확장 |
| GET | /health | 서비스 상태 |

응답은 UTC 시각, 스키마 버전, 데이터 최신 시각을 포함한다. 목록은 cursor 페이지네이션, 그래프는 노드 수 제한(초기 100개), 잘못된 입력은 400/422, 없는 리소스는 404로 처리한다.

## 그래프 응답 예시 (가상)
```json
{"nodes":[{"id":"t1","type":"Trend","label":"폭염"},{"id":"i1","type":"Industry","label":"수처리"}],"edges":[{"id":"r1","source":"t1","target":"i1","type":"INCREASES_DEMAND","status":"hypothesis","mechanism":"수질 악화에 따른 수요 가능성","evidence_ids":[]}],"truncated":false}
```
실제 그래프에서는 중간 현상 노드를 유지한다.

## 화면
- 대시보드: 급상승 트렌드, 최초 감지 시각, 증가율, 출처 수, 기간·국가 필터.
- 상세: 관심도와 기준선 그래프, 출처별 여론, 근거 기사 및 영상 링크.
- 산업 그래프: 중앙 사건, 1~3단계 영향, 방향 화살표, 노드 클릭 확장, 확대/축소, 관계 상세 패널. 수혜 가능성 녹색, 피해 가능성 적색, 불확실 회색; 가설은 점선과 텍스트로 구분. 색만으로 의미를 전달하지 않는다.
- 운영 화면: 마지막 수집 시각, 지연, 실패율, 처리량.

Vue Flow를 우선 사용한다. 그래프 레이아웃은 계층형을 기본으로 하고 마인드맵형 배치를 추가할 수 있다. 로딩/빈 결과/오류/오래된 데이터 상태를 구현한다.
