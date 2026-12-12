FROM python:3.12.16-slim-bookworm

WORKDIR /workspace
COPY infra/backend/requirements.txt /tmp/backend-requirements.txt
RUN python -m pip install --no-cache-dir --only-binary=:all: -r /tmp/backend-requirements.txt \
    && python -m pip check

COPY api/*.py api/
COPY ai/contract.py ai/consumer.py ai/
COPY analysis/__init__.py analysis/event_catalog.py analysis/events.py analysis/search_contract.py analysis/search_query.py analysis/search_store.py analysis/vector_search.py analysis/
COPY analysis/source_rights.py analysis/source_scope.py analysis/topic_candidates.py analysis/topic_catalog.py analysis/topic_inputs.py analysis/topics.py analysis/
COPY analysis/real_preview.py analysis/topic_industry_rights.py analysis/
COPY analysis/topic_singletons.py analysis/
COPY analysis/topic_search.py analysis/topic_search_artifacts.py analysis/topic_search_store.py analysis/topic_serving_inputs.py analysis/topic_serving_store.py analysis/
COPY jobs/silver_snapshot.py jobs/
COPY jobs/batch/collection_coverage.py jobs/batch/scoring.py jobs/batch/topic_gold_inputs.py jobs/batch/topic_gold_publication.py jobs/batch/topic_industry_publication.py jobs/batch/topic_input.py jobs/batch/topic_search_inputs.py jobs/batch/
COPY collectors/nabi_collector/__init__.py collectors/nabi_collector/collection_runs.py collectors/nabi_collector/models.py collectors/nabi_collector/storage.py collectors/nabi_collector/

ARG NABI_DATA_UID=1000
ARG NABI_DATA_GID=1000
COPY infra/container_identity.py infra/
RUN python -B infra/container_identity.py register "$NABI_DATA_UID" "$NABI_DATA_GID"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 HOME=/tmp TMPDIR=/tmp
USER nabi
ENTRYPOINT ["python", "-B", "/workspace/infra/container_identity.py", "exec"]
CMD ["python", "-m", "uvicorn", "api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers", "--timeout-keep-alive", "5"]
