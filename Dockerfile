FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN groupadd -r axiara && useradd -r -g axiara -m axiara

WORKDIR /app
COPY pyproject.toml ./
COPY axiara ./axiara
COPY alembic.ini ./
COPY migrations ./migrations

RUN pip install --no-cache-dir . && \
    mkdir -p /data/storage && \
    chown -R axiara:axiara /app /data

USER axiara

FROM base AS api
EXPOSE 8000
CMD ["uvicorn", "axiara.api.app:app", "--host", "0.0.0.0", "--port", "8000"]

FROM base AS worker
CMD ["python", "-m", "axiara.workflow.worker_main"]

FROM base AS checker
EXPOSE 8090
CMD ["uvicorn", "axiara.verify.runner_service:app", "--host", "0.0.0.0", "--port", "8090"]

FROM base AS egress-gateway
EXPOSE 8091
CMD ["uvicorn", "axiara.reason.gateway_service:app", "--host", "0.0.0.0", "--port", "8091"]
