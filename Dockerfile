# syntax=docker/dockerfile:1

# --- Builder: resolve the locked dependency set with uv -------------------------------
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Install dependencies first (separate layer, cache-friendly across code-only changes).
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-install-project --no-dev

COPY pyproject.toml uv.lock ./
COPY app/ ./app/
COPY data/ ./data/
COPY README.md ./

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# Pre-warm the local embedding model into the image so pods don't need network egress to
# Hugging Face at startup (also makes cold start fast and identical across replicas).
# cache_dir must live under /app: it's the only path the runtime stage COPYs from here.
ENV EMBEDDING_CACHE_DIR=/app/.cache/fastembed
RUN uv run --frozen --no-dev python -c "\
from fastembed import TextEmbedding; \
TextEmbedding(model_name='BAAI/bge-small-en-v1.5', cache_dir='${EMBEDDING_CACHE_DIR}')"

# --- Runtime: slim image, non-root user, only the built venv + source ------------------
FROM python:3.12-slim-bookworm AS runtime

RUN groupadd --system --gid 1000 dtc && \
    useradd --system --uid 1000 --gid dtc --home-dir /app --shell /usr/sbin/nologin dtc

WORKDIR /app
COPY --from=builder --chown=dtc:dtc /app /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/app \
    EMBEDDING_CACHE_DIR=/app/.cache/fastembed \
    HF_HUB_OFFLINE=1
# HF_HUB_OFFLINE assumes the default EMBEDDING_MODEL (pre-warmed into EMBEDDING_CACHE_DIR
# above). Override both EMBEDDING_MODEL and HF_HUB_OFFLINE=0 if you need a different
# fastembed model -- it will then need one-off network egress to Hugging Face.

USER dtc

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)" || exit 1

ENTRYPOINT ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
