FROM python:3.12.16-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends openjdk-17-jre-headless \
    && rm -rf /var/lib/apt/lists/*

COPY requirements-dev.txt /tmp/requirements-dev.txt
RUN python -m pip install --no-cache-dir -r /tmp/requirements-dev.txt

ARG NABI_DATA_UID=10001
ARG NABI_DATA_GID=10001
RUN test "$NABI_DATA_UID" -gt 0 && test "$NABI_DATA_GID" -gt 0 \
    && (getent group "$NABI_DATA_GID" >/dev/null || groupadd --gid "$NABI_DATA_GID" spark) \
    && useradd --uid "$NABI_DATA_UID" --gid "$NABI_DATA_GID" --home-dir /home/spark \
        --create-home --no-log-init --shell /usr/sbin/nologin spark

ENV PYSPARK_PYTHON=/usr/local/bin/python \
    PYSPARK_DRIVER_PYTHON=/usr/local/bin/python \
    SPARK_LOCAL_IP=127.0.0.1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
    HOME=/home/spark

WORKDIR /workspace/collectors
USER spark
CMD ["python", "-B", "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", "tests/test_spark_bronze.py"]
