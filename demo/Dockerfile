
FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy

# Copy the complete workspace so uv can resolve the local SDK dependency.
COPY pyproject.toml uv.lock ./
COPY sdk ./sdk
COPY demo ./demo

# Install the demo application and its workspace dependencies.
RUN uv sync --frozen --no-dev --package llm-obs-demo

EXPOSE 8000

CMD ["uv", "run", "--frozen", "--no-sync", "uvicorn", "demo.server:app", "--host", "0.0.0.0", "--port", "8000"]
