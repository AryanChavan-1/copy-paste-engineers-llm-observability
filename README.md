# LLM Observability & Cost Platform

This project is a practical observability stack for LLM applications that helps you monitor prompts, tool calls, latency, token usage, and cost in one place. It is designed for developers who want to understand and debug their AI workflows locally before scaling them to production.

## The Problem

Teams building AI features often fly blind once the app is live:

- **No visibility into spend.** AI API costs pile up silently until an unexpectedly large bill arrives, with no breakdown of which feature, team, or model caused it.
- **No way to explain slow or wrong answers.** When an AI response is slow, wrong, or fails, there's no record of what the app actually asked the model, what it got back, or where time was spent.
- **No shared dashboard for stakeholders.** Engineering, finance, and leadership have no common view of how AI features are performing or costing the business.
- **Vendor lock-in and data exposure.** Off-the-shelf SaaS monitoring tools require sending prompts and data to a third party.

## Outcomes You Can Achieve

| Outcome | What it means for the business |
|---|---|
| **Cost control** | See exactly how much every AI feature, route, and model costs — per hour, per day, per team — and catch runaway spend before the invoice does. |
| **Faster troubleshooting** | When something breaks or feels slow, see the full trace of what happened, step by step, instead of guessing. |
| **Reliability visibility** | Track error rates and latency trends over time, with alerts that fire automatically when something looks wrong. |
| **Data stays in-house** | Runs entirely on your own infrastructure — no prompts, responses, or usage data sent to an external vendor. |
| **Shared reporting** | One dashboard (Grafana) that engineers, product managers, and finance can all look at — no querying logs or writing code required. |

## How It Works (Flow Architecture)

```mermaid
flowchart LR
    A["🤖 Your AI App\n(LangChain / LangGraph)"] -->|"3-line SDK hook"| B["📡 Instrumentation SDK"]
    B -->|"sends traces"| C["🛰️ OTel Collector"]
    C -->|"writes"| D[("🗄️ ClickHouse\nTrace + Cost Store")]
    D --> E["🔌 Query API\ncost · latency · usage · errors"]
    D --> F["📊 Grafana Dashboards\n+ Alerts"]
    E --> F
    F --> G["👀 Engineers, PMs, Finance"]

    style A fill:#5B8DEF,color:#fff
    style B fill:#5B8DEF,color:#fff
    style C fill:#8B6FE8,color:#fff
    style D fill:#E8874A,color:#fff
    style E fill:#3FAE7A,color:#fff
    style F fill:#3FAE7A,color:#fff
    style G fill:#666,color:#fff
```

**In plain terms:** every time your AI app talks to a model, a lightweight hook records what happened (in 3 lines of code). That record flows through a collector into a database, and shows up automatically in cost, latency, and error dashboards — no manual logging, no separate billing exports, no guesswork.

## Quick Start

```bash
# 1. Bring up the local stack (ClickHouse + OTel Collector + Grafana + Query API)
docker compose up -d

# 2. Install Python deps
uv sync

# 3. Simulate traffic (no API key required)
uv run python demo/demo/simulate.py --spans 300 --routes 5

# 4. Open Grafana
open http://localhost:3000   # admin / admin
```

**Endpoints:**
- **Grafana:** http://localhost:3000 (admin / admin)
- **Query API:** http://localhost:8000/docs
- **OTel Collector:** grpc=4317, http=4318
- **ClickHouse HTTP:** http://localhost:8123

## Why this project is useful

This project shows how to build a self-hosted observability stack for LLM applications. It combines tracing, cost tracking, dashboards, and alerts in one local setup so you can demo production-style monitoring without relying on external SaaS tools.

## Publish it on GitHub

1. Create a new repository on GitHub.
2. In the project folder, run:

```bash
git init
git add .
git commit -m "Initial commit"
git branch -M main
git remote add origin https://github.com/<your-username>/<your-repo-name>.git
git push -u origin main
```

3. Enable GitHub Actions by pushing the repository. The included workflow will run tests automatically.

## Demo script for others

A simple 5-minute demo flow:

1. Start the stack with Docker.
2. Generate sample traffic with the simulator.
3. Open Grafana and show the dashboards.
4. Explain the architecture: app -> collector -> ClickHouse -> API -> Grafana.
5. Optionally show the interactive demo app with a real API key.

For a more detailed walkthrough, see [docs/demo-guide.md](docs/demo-guide.md).

---

## Instrumentation (3 lines)

```python
from llm_obs import configure, LlmObsCallbackHandler

tracer = configure(service_name="my-app", otlp_endpoint="http://localhost:4317")
handler = LlmObsCallbackHandler(tracer=tracer, route="/chat")

answer = chain.invoke({"question": "..."}, config={"callbacks": [handler]})
```

Every LLM call, chain step, and tool execution emits a span to ClickHouse via the OTel Collector.
See [docs/instrumentation.md](docs/instrumentation.md) for the full guide.

---

## Build Phases

| Phase | Status | Description |
|-------|--------|-------------|
| 0 | Done | Scaffold — repo layout, docker-compose, tooling config |
| 1 | Done | Instrumentation SDK — LangChain/LangGraph callback handler, pricing table |
| 2 | Done | Trace store + ingestion — ClickHouse schema, MV, OTel Collector wiring |
| 3 | Done | Query API — cost/latency/usage/errors/overview endpoints, 28 tests |
| 4 | Done | Grafana dashboards + alerts, provisioned as code |
| 5 | Done | Demo app, RAG demo, traffic simulator, instrumentation docs |

---

## Technical Architecture (detailed)

```
LangChain app
    │  LlmObsCallbackHandler (sdk/)
    ▼
OTel Collector (4317/4318)
    │  clickhouse exporter
    ▼
ClickHouse
  ├── otel_traces       raw OTel spans
  ├── llm_spans_mv      materialized view (filter + cast)
  ├── llm_spans         typed LLM span table (cost, latency, tokens)
  └── model_pricing     cost per 1M tokens per model
    │
    ├── Query API (8000)   FastAPI — /v1/cost, /v1/latency, /v1/usage, /v1/errors, /v1/overview
    └── Grafana (3000)     overview dashboard + alerts dashboard
```

---

## Layout

```
sdk/           instrumentation SDK (llm-obs-sdk)
  llm_obs/
    handler.py   LlmObsCallbackHandler
    pricing.py   22-model cost table
    tracer.py    configure() — BatchSpanProcessor + OTLP export
    attributes.py  OTel attribute constants

query_api/     FastAPI aggregation service
  app/
    routers/   cost, latency, usage, errors, overview

demo/          demo apps and traffic simulator
  demo/
    app.py       LangChain demo (needs OPENAI_API_KEY)
    rag_demo.py  RAG demo with context capture
    simulate.py  offline traffic simulator (no API key needed)

dashboards/    Grafana provisioning (datasources + JSON dashboards)
docker/        OTel Collector config, ClickHouse init SQL
docs/          instrumentation guide
```

---

## Running Tests

```bash
uv run pytest               # all 52 tests
uv run pytest sdk/          # SDK tests only (24)
uv run pytest query_api/    # Query API tests (28)
```
