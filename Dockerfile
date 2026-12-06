# Multi-stage build: dependencies resolve once, the runtime image stays lean and
# runs as a non-root user (09 §9). Only PyPI is required at build time.
FROM python:3.15-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app
RUN pip install --no-cache-dir "uv==0.11.19"

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
RUN uv sync --frozen --no-dev

FROM python:3.15-slim AS runtime

RUN useradd --create-home --uid 10001 appuser
WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/src /app/src
# Needed by the one-shot `migrate` compose service.
COPY alembic.ini ./alembic.ini

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    # PDF export (M30) needs a browser inside the image and appuser must read it.
    PLAYWRIGHT_BROWSERS_PATH=/app/.playwright

# Playwright's bundled node driver needs libatomic; slim images omit it.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN playwright install --with-deps chromium \
    && mkdir -p /app/workspace /app/reports \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health').read()"

CMD ["uvicorn", "reportify.main:app", "--host", "0.0.0.0", "--port", "8000"]
