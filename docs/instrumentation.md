# Instrumentation Guide

Add LLM observability to your LangChain applications using the project's instrumentation SDK and OpenTelemetry.

## Prerequisites

- Python 3.11 or later.
- Project dependencies installed using `uv`.
- The local Grafana observability stack running.

From the repository root:

```bash
uv sync
docker compose up --build
```

## Quick Start

### 1. Import the SDK

The SDK is part of this repository. Run your application from the project environment rather than installing a separately published package.

```python
from llm_obs import configure, LlmObsCallbackHandler
```

### 2. Configure the tracer

Call `configure()` once during application startup.

```python
tracer = configure(
    service_name="my-app",
    otlp_endpoint="http://localhost:4317",
)
```

The tracer uses an OpenTelemetry batch span processor to export telemetry through OTLP.

### 3. Attach the callback handler

```python
handler = LlmObsCallbackHandler(
    tracer=tracer,
    route="/chat",
    redact_content=False,
)
```

Pass the handler through LangChain's callback configuration:

```python
answer = chain.invoke(
    {"question": "What is LLM observability?"},
    config={"callbacks": [handler]},
)
```

That's it. Supported LLM calls, chain steps, and tool executions emit OpenTelemetry spans.

---

## What Gets Captured

The SDK records available information about application execution, including:

| Attribute                    | Description                                     |
| ---------------------------- | ----------------------------------------------- |
| `gen_ai.system`              | Detected model provider                         |
| `gen_ai.request.model`       | Model name                                      |
| `gen_ai.usage.input_tokens`  | Input token count                               |
| `gen_ai.usage.output_tokens` | Output token count                              |
| `llm_obs.cost_usd`           | Estimated cost in USD when pricing is available |
| `llm_obs.latency_ms`         | LLM call latency                                |
| `llm_obs.route`              | Application route or logical endpoint           |
| `llm_obs.prompt`             | Prompt content, subject to redaction            |
| `llm_obs.completion`         | Completion content, subject to redaction        |
| `llm_obs.retrieved_context`  | Retrieved context when available                |

Actual attributes depend on the provider and information exposed by the application.

Chain steps can appear as parent spans, with LLM calls and tool executions represented as child spans.

---

## Configuration

You can configure the tracer and callback handler as follows:

```python
tracer = configure(
    service_name="my-app",
    otlp_endpoint="http://localhost:4317",
)

handler = LlmObsCallbackHandler(
    tracer=tracer,
    route="/api/chat",
    redact_content=True,
)
```

The `service_name` identifies your application in telemetry.

The `otlp_endpoint` specifies the OpenTelemetry Collector endpoint.

The `route` parameter provides a logical label for grouping application operations.

---

## PII and Content Redaction

Prompts and retrieved context may contain sensitive information.

Set `redact_content=True` to exclude supported prompt and completion text fields from spans.

```python
handler = LlmObsCallbackHandler(
    tracer=tracer,
    redact_content=True,
)
```

Token usage, latency, and available cost information can still be recorded.

Use appropriate redaction settings when instrumenting applications that handle sensitive data.

---

## Span Export Architecture

The telemetry export flow is:

```text
Your LangChain application
        |
        v
LlmObsCallbackHandler
        |
        v
OpenTelemetry TracerProvider
        |
        v
BatchSpanProcessor
        |
        v
OTLP Export
        |
        v
Grafana OTel LGTM Collector
        |
        v
Tempo / Prometheus / Loki
        |
        v
Grafana
```

The SDK uses a batch span processor so spans are exported asynchronously rather than requiring a synchronous export for every operation.

The tracer also registers shutdown cleanup to flush pending spans and shut down the provider when the application exits.

---

## Pricing and Token Usage

The SDK extracts token usage from supported LangChain response metadata, including:

- `llm_output` usage information.
- `AIMessage.usage_metadata`.

It calculates estimated model costs using the built-in pricing table in:

```text
sdk/llm_obs/pricing.py
```

Supported pricing entries include models from OpenAI, Anthropic, and Google.

Mock, demo, and Ollama models use a zero-cost fallback.

For models without a matching pricing entry, cost is unavailable rather than being guessed.

To add or update model pricing, modify the SDK pricing table and its associated tests.

---

## Running the Demo

Start the local stack:

```bash
docker compose up --build
```

Generate mixed offline traffic (no API key required when `LLM_MODE=mock`):

```bash
uv run python demo/demo/traffic.py --requests 100 --interval 0.2
```

Or hit `/ask`, `/rag`, and `/agent` directly via Swagger UI at **http://localhost:8000/docs**.

Then open Grafana:

http://localhost:3000

---

## Grafana MCP Integration

The project also supports the Grafana MCP server (`mcp-grafana`).

Teams are expected to configure their MCP-compatible client to connect to their local Grafana instance:

```text
http://localhost:3000
```

The Grafana stack must be running before connecting the MCP server.

For setup instructions, refer to the official [Grafana MCP repository](https://github.com/grafana/mcp-grafana).

---

## Further Reading

- [Project README](../README.md)
- [Demo Guide](demo-guide.md)
- [Problem Statement](../PROBLEM_STATEMENT.md)
