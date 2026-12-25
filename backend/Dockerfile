# syntax=docker/dockerfile:1
# Backend API image. Build from the repository root:
#   docker build -f backend/Dockerfile -t semantic-cache-rag-backend .
# No secrets are baked in: AUTH_SECRET_KEY and provider keys come from the runtime environment.

FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
# CPU-only PyTorch first, so sentence-transformers does not pull the multi-GB CUDA build.
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch
WORKDIR /src
COPY pyproject.toml README.md ./
COPY backend ./backend
RUN pip install .

FROM python:3.12-slim
ARG PRELOAD_MODELS=1
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/app/.cache/huggingface
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
COPY --chown=app:app alembic.ini ./
COPY --chown=app:app backend ./backend
COPY --chown=app:app evaluation/datasets ./evaluation/datasets
# Sample documents only; a named volume mounted on /app/data starts with these files.
COPY --chown=app:app data/documents/*.txt ./data/documents/
RUN chown app:app /app && chown -R app:app /app/data
USER app
# Bake the public embedding model into the image so startup needs no network access.
RUN if [ "$PRELOAD_MODELS" = "1" ]; then \
      python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"; \
    fi
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=90s --retries=5 \
  CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"]
# One worker: tenant locks, the cache generation counter and the ingestion worker are in-process.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --workers 1"]
