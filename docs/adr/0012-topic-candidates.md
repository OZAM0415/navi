# ADR 0012 · 단일 출처 Topic Candidate

**결정** 2026-12-10, NABI 0.0.2 승인 범위.

0.0.1 운영 점검에서 단일 제공처의 유사 기사들이 독립 기원 기준을 충족하지 못했다. 사용자가 전달한 점검 결과는 실제 Topic Input 136건, Confirmed Topic 0개, `insufficient_independent_support` 136건이다. 사용자 유사도 실험에서 `0.60`의 다중 문서 그룹은 16개였으며 정식 임계값 평가 전의 관측이다.

Candidate는 별도 Spark Batch와 불변 게시물로 제공한다. 기존 Complete-link, Topic Input, 모델 공간, 권리 계약을 사용한다. 후보는 두 문서 이상이며 기본 유사도 설정은 실험용인 `0.60`이다. 실제 제공은 명시적으로 설정된 기존 실제 Topic 모드를 사용한다.

기존 Catalog에 상태를 추가하는 방안은 Gold와 S01의 모든 소비자에 의미 변경을 전파한다. 출처 기준을 낮추는 방안은 기존 Confirmed Topic의 근거 요구사항과 충돌한다. 별도 후보 경로로 두 변경을 피한다. 정식 트렌드, 산업 매핑, 의미 검색에는 후보를 투입하지 않는다.

[Candidate 저장 계약](../../contracts/topics/candidates_v1.md) · [HTTP 조회 계약](../../contracts/api/topic_v1.md#topic-candidate-조회)
