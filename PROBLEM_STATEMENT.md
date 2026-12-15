# Track 4 Challenge: Observability for AI (Agent + MCP + Customer Support LLM Stack)

## Context

You are given a working AI-powered customer support assistant (`demo-app`) with a RAG knowledge base, prompt templates, a local MCP tool server, and an empty Grafana LGTM stack (`Grafana`, `Prometheus`, `Tempo`, `Loki`, `OpenTelemetry Collector`).

Right now, you have zero visibility:

- Only `/ask` emits a single minimal starter span.
- `/rag` and `/agent` (covering retrieval, prompt construction, model inference, and MCP tool execution) have no cross-boundary tracing, Prometheus metrics, or Loki log correlation.
- Grafana has no dashboards or alert rules.
- The app contains hidden issues: slow RAG retrieval, poor retrieval quality (empty or off-topic docs causing inconsistent answers), `429` bursts, runaway MCP tool retry loops, PII in user prompts, HTTP 200 silent hallucinations, and a bad `v2` prompt regression.

AI coding tools are allowed, so we expect real engineering depth, clean telemetry tradeoffs, and live verification at the judging table.

## Mandatory Deliverables (3 to 4 Hours Target)

1. **Cross-Boundary OTel Instrumentation & PII Guardrails:**
   - Instrument retrieval, prompt construction, model inference, and MCP tool execution across `/rag` and `/agent` using OpenTelemetry (`gen_ai.*` semantic conventions — via raw OTel SDK, `sdk/llm_obs`, or optional **OpenLLMetry** / **OpenLIT**) so an entire request (`API -> Retrieval -> Prompt -> MCP tool -> LLM`) renders as one connected Tempo waterfall.
   - Redact PII (emails, phone numbers, PAN/IDs) before spans or logs reach Tempo and Loki. Judges will query Loki and Tempo directly to verify zero raw PII leaks.

2. **Bounded-Cardinality Metrics & Exemplars (Prometheus):**
   - Export RED metrics, TTFT / p95 / p99 latency, token consumption, USD/INR inference cost, and `prompt_version` (`v1` vs `v2`) metrics with exemplars.
   - Keep metric cardinality strictly bounded (no `prompt`, `user_id`, or `trace_id` labels on Prometheus metrics).

3. **Quality-Aware Tail Sampling (OTel Collector / Alloy):**
   - Configure tail-based sampling so routine healthy traces are sampled down while 100% of errored, slow, high-cost, and low-quality traces are kept. Show before vs. after span/byte savings.

4. **Silent Failure & Drift Detection + Grafana Alerting:**
   - Detect HTTP 200 silent failures (empty/ungrounded answers), runaway MCP retry loops, and `v2` prompt cost/quality regressions.
   - Build real Grafana Unified Alerting rules (with noise guards so low traffic does not false-page) that link directly to Tempo traces and Loki logs.

5. **Grafana MCP (`mcp-grafana`) Setup & Live Mystery Fault Demo:**
   - Set up the official Grafana MCP server (`mcp-grafana`) connected to your local Grafana stack so an AI assistant can query live Prometheus, Loki, and Tempo telemetry during incident triage.
   - During judging, we will trigger a live fault scenario on your stack. You must detect it, drill down via Grafana + MCP, and explain the root cause from live traces, logs, and metrics.

### Grafana MCP Setup

Teams are expected to configure the official [Grafana MCP server (`mcp-grafana`)](https://github.com/grafana/mcp-grafana) to connect to their local Grafana instance.

- **Grafana URL:** `http://localhost:3000`
- **Prerequisite:** Start the local stack using `docker compose up --build`.
- **Purpose:** Allow an AI assistant to query live Grafana data sources, including Prometheus, Loki, and Tempo, during incident investigation.

Refer to the official `mcp-grafana` documentation for installation, authentication, and client configuration.

> **Rule:** Running `docker compose up` on the unmodified starter repo without custom instrumentation, PII redaction, tail sampling, dashboards, alerts, and Grafana MCP triage will not qualify.
