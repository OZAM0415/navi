# FAISS 정확 검색 개발 준비

## 검증 후보

검색 전용 CPython 3.12 환경에 `faiss-cpu==1.14.3`과 `numpy==2.5.2`를 제안한다. FAISS wheel의 PyPI 메타데이터 요구는 `numpy>=1.25` 및 `packaging`이다. 고정한 두 버전 모두 macOS ARM64와 Linux x86-64의 배포 파일이 있다. 조사한 최신 `faiss-cpu` 1.16.1은 Linux x86-64 배포 파일이 있지만 같은 버전의 macOS wheel을 확인하지 못했다. 1.14.3은 양쪽에 동일 버전의 바이너리 후보가 있다는 점을 우선했다. 런타임 import와 검색 검증은 별도 설치 승인 후 진행한다. [FAISS 1.14.3 의존성](https://pypi.org/pypi/faiss-cpu/1.14.3/json) · [FAISS 1.16.1 배포 파일](https://pypi.org/project/faiss-cpu/1.16.1/#files) · [NumPy 2.5.2 배포 파일](https://pypi.org/project/numpy/2.5.2/#files) · [FAISS 지원 플랫폼](https://github.com/facebookresearch/faiss/blob/main/INSTALL.md)

| 대상 | FAISS 1.14.3 | NumPy 2.5.2 | 확인할 점 |
|---|---|---|---|
| Mac ARM64 | `cp310-abi3-macosx_14_0_arm64` | `cp312-cp312-macosx_14_0_arm64` | 현 개발 Mac의 macOS 15.3.1과 CPython 3.12에서 import, 내적 검색, 저장·재로딩 확인 |
| Linux AMD64 | `cp310-abi3-manylinux_2_27_x86_64.manylinux_2_28_x86_64` | `cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64` | Windows VMware Linux 환경의 `uname -m`, `getconf GNU_LIBC_VERSION` 및 실제 wheel 링크·실행 확인 |

`abi3` 태그는 CPython 3.10부터 적용되는 안정 ABI를 표시하므로 이 wheel을 CPython 3.12 후보로 삼을 수 있다. 승인 후 `--only-binary=:all:`로 의존성을 해시와 함께 고정하고 `python -m pip check`, 실제 import 및 검증 시나리오를 두 플랫폼에서 실행한다. 검색 환경은 Collector, Spark, AI 추론과 독립적으로 관리한다. [Python 바이너리 호환성 태그](https://packaging.python.org/en/latest/specifications/platform-compatibility-tags/)

## 인덱스와 재구축

1. 현재 Gold와 일치하는 문서 리비전과 사건 ID를 확정한다. 데이터셋·모델 ID와 revision·전처리 버전·모드·차원이 같은 벡터만 하나의 공간으로 사용한다. 벡터와 근거의 기준 입력은 버전이 고정된 Parquet다. 현재 Pending 결과는 JSON이므로, 승인된 임베딩의 Parquet 게시 경로를 마련한 뒤 실제 검색 입력으로 연결한다. 정책뉴스 `blocked_source_rights`는 인덱스 입력에서 제외한다.
2. 연속된 `float32` 배열로 바꾼 후 차원, 유한값과 0이 아닌 L2 norm을 검증한다. 저장 벡터와 질의 벡터를 모두 단위 길이로 만들어 `IndexFlatIP`의 내적이 코사인 유사도가 되게 한다. 이 정확 검색은 저장 벡터를 직접 비교하므로 BGE-M3 1,024차원의 벡터 데이터만 항목당 4 KiB다. 실제 규모에서는 해당 메모리와 쿼리 지연을 측정한다. [FAISS 내적과 코사인](https://github.com/facebookresearch/faiss/wiki/MetricType-and-distances) · [FAISS 인덱스 종류](https://github.com/facebookresearch/faiss/wiki/Faiss-indexes)
3. `IndexIDMap2`에 해당 세대에서 고유한 `int64` 키를 전달한다. 정렬한 고유 키에 대한 문서·사건 유형, 문서 ID, 리비전, 사건 ID를 Parquet ID 매핑에 남긴다. 문서·사건의 원래 식별자는 재빌드 뒤에도 조회 근거다. 질의 비교는 같은 입력으로 NumPy 내적 정확 순위를 계산해 상위 K개 문서와 점수가 일치하는지 보고, 동률은 원천 ID로 정렬한다.
4. FAISS 파일과 ID 매핑을 함께 저장하고 차원, `ntotal`, 키 집합, 각 SHA-256, `gold_generation`, `catalog_generation`, 벡터 입력 세대를 manifest에 넣는다. 정상 생성·재로딩이 끝난 세대만 원자적으로 게시한다. 로더는 게시자가 만든 신뢰 가능한 파일의 해시와 참조 세대를 검사한 뒤 메모리에 올린다. 불완전 루트에서 이전 정상 세대를 읽을 수 있으며, 손상 파일은 해당 입력의 Parquet로 재구축한다. [FAISS 직렬화 및 I/O](https://github.com/facebookresearch/faiss/wiki/Index-IO,-cloning-and-hyper-parameter-tuning)
5. 조회 API는 요청마다 고정한 Gold와 인덱스 세대의 벡터 점수 및 출처 키를 읽는다. 산업 네트워크를 함께 제공할 경우 동일 `gold_generation`으로 연결한다. 필요한 접근·라이선스 점검은 인덱싱과 조회에 각각 적용한다. HNSW와 IVF는 정확 검색의 실측 시간이 목표를 넘을 때 Recall@K·지연·메모리를 비교할 후속 후보로 둔다.
