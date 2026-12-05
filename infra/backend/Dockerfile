FROM python:3.12.16-slim-bookworm

WORKDIR /workspace
COPY infra/backend/requirements.txt /tmp/backend-requirements.txt
RUN python -m pip install --no-cache-dir --only-binary=:all: -r /tmp/backend-requirements.txt \
    && python -m pip check

COPY api/*.py api/
COPY ai/contract.py ai/consumer.py ai/
COPY analysis/__init__.py analysis/event_catalog.py analysis/events.py analysis/search_contract.py analysis/search_query.py analysis/search_store.py analysis/vector_search.py analysis/

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
USER 1000:1000
CMD ["python", "-m", "uvicorn", "api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers", "--timeout-keep-alive", "5"]
