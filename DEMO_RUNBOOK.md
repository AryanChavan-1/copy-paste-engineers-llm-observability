# Copy Paste Engineers — Track 4 Live Judging Runbook

**Team:** Copy Paste Engineers  
**Track:** 4 — Observability for AI (`llm-observability-starter`)  
**Stack:** FastAPI + MCP Tools + OpenTelemetry (`gen_ai.*`) + `grafana/otel-lgtm` + `mcp-grafana`

---

## 1. Key URLs During Judging

| Component | URL | Login |
|---|---|---|
| **Track 4 Main Dashboard** | http://localhost:3000/d/copy-paste-engineers-track4 | `admin` / `admin` |
| **Grafana Unified Alerting** | http://localhost:3000/alerting/list | `admin` / `admin` |
| **Customer Support AI + MCP API** | http://localhost:8000/docs | — |
| **Prometheus** | http://localhost:9090 | — |
| **Loki** | http://localhost:3100 | — |
| **Tempo** | http://localhost:3200 | — |

---

## 2. 3-Minute Live Demo Flow

1. **Show One Connected Trace (W3C `traceparent`):**
   - Open Panel **Connected Traces** -> click an `/agent` trace containing `mcp.tool.create_ticket`.
   - Point out the single unbroken waterfall: `customer_support.agent` -> `rag.retrieve` -> `prompt.construct` -> `gen_ai.chat` -> `mcp.client.call` -> `mcp.tool.create_ticket`.
2. **Prove Zero PII Leaks (Tempo + Loki):**
   - Show the **PII-Scrubbed Audit Logs** panel and span attributes: emails, phone numbers, Indian **PAN IDs (`ABCDE1234F`)**, and API keys are masked at *both* the app layer and OTel Collector (`transform/pii_redact`).
3. **Prove Bounded Cardinality & Cost (USD + INR):**
   - Point out **TSDB Active Series (Bounded)** stat card (no `user_id`, `session_id`, `prompt`, or `trace_id` labels!).
   - Show **Avg Tokens / Req (`v1` vs `v2`)** — `v2` burns **3x tokens & 3x TTFT (`360ms` vs `120ms`)**.
4. **Prove Quality-Aware Tail Sampling Savings:**
   - Show **Tail Sampling: Before vs After Spans**: routine healthy `v1` baseline traces are sampled at **20%**, while **100%** of errors, slow RAG (`>800ms`), silent HTTP `200` failures, poor retrieval, MCP retry loops, and `v2` regressions are kept!
5. **Trigger Live Chaos & Diagnose via `mcp-grafana`:**
   - Run `python scripts/verify_track4.py` OR POST `/admin/chaos` with any profile (`slow_rag`, `poor_retrieval`, `rate_limit`, `mcp_retry_loop`, `silent_bad`, `v2_regression`).
   - Show the firing Unified Alert rule with direct Explore links to Tempo & Loki!

---

## 3. Ready-to-Use `mcp-grafana` Triage Prompts (for Judges' Mystery Fault)

1. *"List all currently firing Grafana alert rules and tell me which route and prompt_version are affected."*
2. *"Query Prometheus for the last 5 minutes of `gen_ai_quality_failure_total`, `mcp_tool_retries_total`, and 429/5xx rate by `http_route` and `prompt_version`."*
3. *"Search Tempo for the slowest or errored traces from `customer-support-demo` in the last 5 minutes and identify which span caused the issue."*
4. *"Query Loki for `{service_name=\"customer-support-demo\"}` logs matching that `trace_id` and confirm whether any raw email, phone, or PAN leaked."*
5. *"Compare `v1` vs `v2` average tokens per request and INR cost per request in Prometheus."*

---

## 4. Quick Chaos Commands

```powershell
# Enable a chaos profile
Invoke-RestMethod -Method Post http://127.0.0.1:8000/admin/chaos -ContentType "application/json" -Body '{"profile":"mcp_retry_loop"}'

# Generate traffic burst
uv run python demo/demo/traffic.py --requests 40 --interval 0.1

# Reset chaos
Invoke-RestMethod -Method Post http://127.0.0.1:8000/admin/chaos -ContentType "application/json" -Body '{"profile":null}'

# Full automated verification proof (all 5 deliverables)
uv run python scripts/verify_track4.py
```
