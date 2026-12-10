# Instrumentation Guide

Add LLM observability to any LangChain or LangGraph app in three lines.

## Quick Start

### 1. Install the SDK

```bash
pip install llm-obs-sdk
# or with uv:
uv add llm-obs-sdk
```

### 2. Instrument your app

```python
from llm_obs import configure, LlmObsCallbackHandler

# Call once at startup — sets up a batched OTLP exporter (non-blocking)
tracer = configure(
    service_name="my-app",
    otlp_endpoint="http://localhost:4317",   # your OTel Collector
)

# Attach a handler to any chain or LLM call
handler = LlmObsCallbackHandler(
    tracer=tracer,
    route="/chat",          # logical route/endpoint name (optional)
    redact_content=False,   # set True to suppress prompt/completion storage
)

# Pass it via LangChain's callbacks config
answer = chain.invoke({"question": "..."}, config={"callbacks": [handler]})
```

That's it. Every LLM call, chain step, and tool execution now emits an OTel span.

---

## What Gets Captured

| Attribute | Description |
|---|---|
| `gen_ai.system` | Provider (`openai`, `anthropic`, `google`, …) |
| `gen_ai.request.model` | Model name (`gpt-4o`, `claude-3-5-sonnet-…`) |
| `gen_ai.usage.input_tokens` | Prompt token count |
| `gen_ai.usage.output_tokens` | Completion token count |
| `llm_obs.cost_usd` | Computed cost in USD |
| `llm_obs.latency_ms` | Wall-clock time for the LLM call |
| `llm_obs.route` | Your endpoint/route label |
| `llm_obs.prompt` | Raw prompt text (redactable) |
| `llm_obs.completion` | Raw completion text (redactable) |
| `llm_obs.retrieved_context` | RAG documents (captured automatically) |

Chain steps appear as parent spans; LLM calls and tool calls are children — giving you full traces.

---

## Configuration

```python
tracer = configure(
    service_name="my-app",          # appears as ServiceName in ClickHouse
    otlp_endpoint="http://...:4317",
)

handler = LlmObsCallbackHandler(
    tracer=tracer,
    route="/api/chat",
    redact_content=True,    # strips prompt + completion from spans
)
```

All config also reads from environment variables via any OTel SDK env var
(`OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_SERVICE_NAME`, etc.).

---

## PII & Redaction

Prompts and retrieved context may contain PII. Set `redact_content=True` on
`LlmObsCallbackHandler` to exclude all text fields from spans. Token counts,
cost, and latency are still captured.

```python
handler = LlmObsCallbackHandler(tracer=tracer, redact_content=True)
```

You can also pass different handlers per route — redacting on sensitive routes
while keeping full content on internal ones.

---

## Span Export Architecture

```
Your LangChain app
      │  (callback handler emits spans synchronously into the SDK buffer)
      ▼
OTel BatchSpanProcessor  (async, non-blocking — does not slow your app)
      │
      ▼  OTLP/gRPC
OTel Collector (localhost:4317)
      │
      ▼
ClickHouse  →  llm_spans_mv  →  llm_spans table
      │
      ▼
Grafana dashboards
```

The export path is fully async. Your request latency is not affected.

---

## Pricing Table

The SDK computes cost at export time using a built-in pricing table. Supported models:

- **OpenAI:** `gpt-4o`, `gpt-4o-mini`, `gpt-4-turbo`, `gpt-4`, `gpt-3.5-turbo`
- **Anthropic:** `claude-3-5-sonnet-*`, `claude-3-5-haiku-*`, `claude-3-opus-*`, `claude-sonnet-4-6`, and more
- **Google:** `gemini-1.5-pro`, `gemini-1.5-flash`, `gemini-1.0-pro`

If your model isn't listed, `cost_usd` will be `NULL` in ClickHouse. Add it to
`sdk/llm_obs/pricing.py` and `docker/clickhouse/init/03_pricing.sql`.

---

## Demo App

```bash
# Simulate traffic (no API key required):
uv run python demo/demo/simulate.py --spans 500 --routes 5

# Real OpenAI calls:
OPENAI_API_KEY=sk-... uv run python demo/demo/app.py

# RAG demo with context capture:
OPENAI_API_KEY=sk-... uv run python demo/demo/rag_demo.py
```

Then open Grafana at **http://localhost:3000** (admin / admin).
