# msp-ai jobs image (docs/architecture.md "Network", lily.srv D120).
# Runs as a non-root user with a read-only root filesystem; writable: /data (MSP_AI_HOME) and /tmp.
# Models (later) are baked in at build time - nothing is downloaded at runtime (D7).
FROM python:3.12-slim-trixie

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    MSP_AI_HOME=/data

# libgomp1: OpenMP runtime of the `train` extra (implicit's wheels link it, the slim image lacks it)
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --extra train --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --extra train \
    && rm /usr/local/bin/uv \
    && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin msp-ai \
    && mkdir -p /data && chown msp-ai /data

USER msp-ai
ENTRYPOINT ["/app/.venv/bin/msp-ai"]
CMD ["check"]
