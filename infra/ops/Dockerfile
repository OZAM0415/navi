# syntax=docker/dockerfile:1
ARG TARGETARCH

FROM scratch AS cron-amd64
ADD --checksum=sha256:cc232108374e8e2b537045f2d5eaa1229f619db314c3ba6a14d38b35dc0aa123 https://github.com/aptible/supercronic/releases/download/v0.2.51/supercronic-linux-amd64 /supercronic

FROM scratch AS cron-arm64
ADD --checksum=sha256:4ae22576a78223d8ccdf5f3b3660a5cbb5288416bf0ca96afc4a36d195932b94 https://github.com/aptible/supercronic/releases/download/v0.2.51/supercronic-linux-arm64 /supercronic

FROM cron-${TARGETARCH} AS cron-binary

FROM scratch AS source
COPY jobs/*.py /opt/nabi/jobs/
COPY jobs/batch/*.py /opt/nabi/jobs/batch/
COPY jobs/streaming/*.py /opt/nabi/jobs/streaming/
COPY analysis/*.py analysis/*.json /opt/nabi/analysis/
COPY ai/contract.py ai/consumer.py /opt/nabi/ai/
COPY api/serving.py /opt/nabi/api/
COPY collectors/nabi_collector/*.py /opt/nabi/collectors/nabi_collector/
COPY contracts/ /opt/nabi/contracts/
COPY infra/ops/entrypoint.py /opt/nabi/infra/ops/entrypoint.py

FROM python:3.12.16-slim-bookworm AS python312
ARG NABI_DATA_UID=10001
ARG NABI_DATA_GID=10001
RUN test "$NABI_DATA_UID" -gt 0 && test "$NABI_DATA_GID" -gt 0 \
    && (getent group "$NABI_DATA_GID" >/dev/null || groupadd --gid "$NABI_DATA_GID" nabi) \
    && useradd --uid "$NABI_DATA_UID" --gid "$NABI_DATA_GID" --home-dir /home/nabi \
        --no-log-init --shell /usr/sbin/nologin nabi
COPY --from=cron-binary --chmod=0555 /supercronic /usr/local/bin/supercronic
COPY --from=source /opt/nabi/ /opt/nabi/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/opt/nabi:/opt/nabi/collectors \
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 TZ=UTC
WORKDIR /opt/nabi
ENTRYPOINT ["python", "-B", "/opt/nabi/infra/ops/entrypoint.py"]

FROM python312 AS search
COPY infra/search/requirements.txt /tmp/search-requirements.txt
RUN python -m pip install --no-cache-dir --only-binary=:all: -r /tmp/search-requirements.txt \
    && python -m pip check
USER nabi
CMD ["cron", "index"]

FROM python312 AS spark
RUN apt-get update \
    && apt-get install -y --no-install-recommends openjdk-17-jre-headless \
    && rm -rf /var/lib/apt/lists/*
COPY infra/ops/requirements-spark.txt infra/search/requirements.txt /tmp/
# S01 uses the existing CPU FAISS reader to verify F01's exact physical vectors.
RUN python -m pip install --no-cache-dir -r /tmp/requirements-spark.txt \
    && python -m pip install --no-cache-dir --only-binary=:all: -r /tmp/requirements.txt \
    && python -m pip check
COPY infra/spark/spark-defaults.conf /opt/nabi/spark-defaults.conf
ENV PYSPARK_PYTHON=/usr/local/bin/python PYSPARK_DRIVER_PYTHON=/usr/local/bin/python \
    PYSPARK_SUBMIT_ARGS="--properties-file /opt/nabi/spark-defaults.conf pyspark-shell"
USER nabi
CMD ["cron", "process"]

FROM python:3.14.7-slim-bookworm AS collector
ARG NABI_DATA_UID=10001
ARG NABI_DATA_GID=10001
RUN test "$NABI_DATA_UID" -gt 0 && test "$NABI_DATA_GID" -gt 0 \
    && (getent group "$NABI_DATA_GID" >/dev/null || groupadd --gid "$NABI_DATA_GID" nabi) \
    && useradd --uid "$NABI_DATA_UID" --gid "$NABI_DATA_GID" --home-dir /home/nabi \
        --no-log-init --shell /usr/sbin/nologin nabi
COPY --from=cron-binary --chmod=0555 /supercronic /usr/local/bin/supercronic
COPY --from=source /opt/nabi/ /opt/nabi/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/opt/nabi:/opt/nabi/collectors TZ=UTC
WORKDIR /opt/nabi
USER nabi
ENTRYPOINT ["python", "-B", "/opt/nabi/infra/ops/entrypoint.py"]
CMD ["cron", "collect"]
