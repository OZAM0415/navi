# FAISS 정확 검색 개발 준비

## 검증 후보

검색 전용 CPython 3.12 환경에 `faiss-cpu==1.14.3`과 `numpy==2.5.2`를 승인받아 설치했다. FAISS wheel의 PyPI 메타데이터 요구는 `numpy>=1.25` 및 `packaging`이다. 1.14.3은 macOS ARM64와 Linux x86-64에 동일 버전의 wheel을 제공한다. 조사 당시 1.16.1의 macOS wheel은 확인되지 않았다. Mac ARM64와 Linux ARM64 Docker의 실제 실행 결과 및 재현은 실행 문서에 있다. [FAISS 1.14.3 의존성](https://pypi.org/pypi/faiss-cpu/1.14.3/json) · [NumPy 2.5.2 배포 파일](https://pypi.org/project/numpy/2.5.2/#files) · [실행과 측정](../infra/search/README.md)

| 대상 | FAISS 1.14.3 | NumPy 2.5.2 | 확인할 점 |
|---|---|---|---|
| Mac ARM64 | `cp310-abi3-macosx_14_0_arm64` | `cp312-cp312-macosx_14_0_arm64` | 현 개발 Mac의 macOS 15.3.1과 CPython 3.12에서 import, 내적 검색, 저장·재로딩 확인 |
| Linux AMD64 | `cp310-abi3-manylinux_2_27_x86_64.manylinux_2_28_x86_64` | `cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64` | Windows VMware Linux 환경의 `uname -m`, `getconf GNU_LIBC_VERSION` 및 실제 wheel 링크·실행 확인 |

`abi3` 태그는 CPython 3.10부터 적용되는 안정 ABI를 표시하므로 CPython 3.12가 해당 wheel을 사용할 수 있다. `--only-binary=:all:`와 고정 버전으로 설치하고 `python -m pip check`로 의존성을 검증한다. 검색 환경은 Collector, Spark, AI 추론과 독립적으로 관리한다. [Python 바이너리 호환성 태그](https://packaging.python.org/en/latest/specifications/platform-compatibility-tags/)

## 인덱스와 재구축

1. 현재 Gold와 일치하는 문서 리비전과 사건 ID를 확정한다. 데이터셋·모델 ID와 revision·전처리 버전·모드·차원이 같은 벡터만 하나의 공간으로 사용한다. 벡터와 근거의 기준 입력은 버전이 고정된 Parquet다. 현재 Pending 결과는 JSON이므로, 승인된 임베딩의 Parquet 게시 경로를 마련한 뒤 실제 검색 입력으로 연결한다. 정책뉴스 `blocked_source_rights`는 인덱스 입력에서 제외한다.
2. 연속된 `float32` 배열로 바꾼 후 차원, 유한값과 0이 아닌 L2 norm을 검증한다. 저장 벡터와 질의 벡터를 모두 단위 길이로 만들어 `IndexFlatIP`의 내적이 코사인 유사도가 되게 한다. 이 정확 검색은 저장 벡터를 직접 비교하므로 BGE-M3 1,024차원의 벡터 데이터만 항목당 4 KiB다. 실제 규모에서는 해당 메모리와 쿼리 지연을 측정한다. [FAISS 내적과 코사인](https://github.com/facebookresearch/faiss/wiki/MetricType-and-distances) · [FAISS 인덱스 종류](https://github.com/facebookresearch/faiss/wiki/Faiss-indexes)
3. 초기 설계에서 별도 FAISS ID 매핑을 검토했다. 구현은 `IndexFlatIP`의 조밀한 행 번호를 JSONL 줄에 대응해, 같은 벡터를 공유하는 여러 근거를 한 줄에 저장한다. Spark가 재구축용 Parquet를 생성한다. 검색 빌더는 이 데이터의 JSONL 교환본을 읽어 Arrow를 추가로 설치하지 않는다. 질의 비교는 NumPy 내적의 상위 K·점수와 대조한다. [검색 구현 계약](../contracts/search/faiss_v1.md)
4. FAISS 파일과 ID 매핑을 함께 저장하고 차원, `ntotal`, 키 집합, 각 SHA-256, `gold_generation`, `catalog_generation`, 벡터 입력 세대를 manifest에 넣는다. 정상 생성·재로딩이 끝난 세대만 원자적으로 게시한다. 로더는 게시자가 만든 신뢰 가능한 파일의 해시와 참조 세대를 검사한 뒤 메모리에 올린다. 불완전 루트에서 이전 정상 세대를 읽을 수 있으며, 손상 파일은 해당 입력의 Parquet로 재구축한다. [FAISS 직렬화 및 I/O](https://github.com/facebookresearch/faiss/wiki/Index-IO,-cloning-and-hyper-parameter-tuning)
5. 조회 API는 요청마다 고정한 Gold와 인덱스 세대의 벡터 점수 및 출처 키를 읽는다. 산업 네트워크를 함께 제공할 경우 동일 `gold_generation`으로 연결한다. 필요한 접근·라이선스 점검은 인덱싱과 조회에 각각 적용한다. HNSW와 IVF는 정확 검색의 실측 시간이 목표를 넘을 때 Recall@K·지연·메모리를 비교할 후속 후보로 둔다.
