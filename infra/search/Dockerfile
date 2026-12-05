FROM python:3.12.16-slim-bookworm

COPY requirements.txt /tmp/search-requirements.txt
RUN python -m pip install --no-cache-dir --only-binary=:all: -r /tmp/search-requirements.txt \
    && python -m pip check

ENV PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
WORKDIR /workspace
