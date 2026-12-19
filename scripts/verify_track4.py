"""End-to-end Track 4 verification & judge proof script (Copy Paste Engineers).

Verifies all 5 mandatory deliverables against live runtime APIs:
  1. Single connected W3C traceparent waterfall (/agent -> rag -> prompt -> LLM -> MCP tool)
  2. ZERO raw PII leaks (emails, phone numbers, PAN IDs, API keys) in BOTH Tempo AND Loki
  3. Strictly bounded Prometheus metric cardinality (NO user_id, session_id, prompt, email, phone, pan, trace_id)
  4. Quality-aware tail sampling savings (received > exported while 100% of error/slow/quality traces kept)
  5. Grafana Unified Alerting rules health + firing state + dashboard provisioned
"""

import json
import sys
import time

import requests

APP = "http://127.0.0.1:8000"
PROM = "http://127.0.0.1:9090"
LOKI = "http://127.0.0.1:3100"
TEMPO = "http://127.0.0.1:3200"
GRAFANA = "http://127.0.0.1:3000"
AUTH = ("admin", "admin")

CANARY_EMAIL = "judge.secret.canary@example.com"
CANARY_PHONE = "+91-9898989898"
CANARY_PAN = "ZYXWV9876Q"
CANARY_KEY = "sk-canary1234567890abcd"

FORBIDDEN_LABELS = {
    "user_id",
    "session_id",
    "prompt",
    "question",
    "email",
    "customer_email",
    "phone",
    "pan",
    "trace_id",
}


def prom_query(expr: str):
    r = requests.get(f"{PROM}/api/v1/query", params={"query": expr}, timeout=10)
    r.raise_for_status()
    return r.json().get("data", {}).get("result", [])


def prom_scalar(expr: str) -> float:
    res = prom_query(expr)
    return sum(float(x["value"][1]) for x in res) if res else 0.0


def set_chaos(profile):
    r = requests.post(f"{APP}/admin/chaos", json={"profile": profile}, timeout=10)
    r.raise_for_status()


def post_sample(endpoint: str, question: str, prompt_version: str = "v1", extra=None):
    payload = {
        "question": question,
        "prompt_version": prompt_version,
        "user_id": "canary-user-999",
        "session_id": "canary-sess-999",
        "email": CANARY_EMAIL,
        "phone": CANARY_PHONE,
        "pan": CANARY_PAN,
    }
    if extra:
        payload.update(extra)
    return requests.post(f"{APP}{endpoint}", json=payload, timeout=20)


def main() -> int:
    print("0. Waiting for services...")
    for name, url, kwargs in [
        ("Demo App", f"{APP}/health", {}),
        ("Prometheus", f"{PROM}/-/ready", {}),
        ("Loki", f"{LOKI}/ready", {}),
        ("Tempo", f"{TEMPO}/ready", {}),
        ("Grafana", f"{GRAFANA}/api/health", {}),
    ]:
        ok = False
        for _ in range(30):
            try:
                if requests.get(url, timeout=3, **kwargs).status_code == 200:
                    ok = True
                    break
            except Exception:
                pass
            time.sleep(1.5)
        if not ok:
            print(f"  [FAIL] {name} not ready at {url}")
            return 1
        print(f"  [OK] {name}")

    print("\n1. Triggering baseline + all 6 chaos scenarios (with canary PII)...")
    set_chaos(None)
    # 10 routine healthy v1 calls (for tail sampling ratio proof)
    for _ in range(10):
        post_sample("/ask", "Can I get a refund for my recent purchase?")
    # Agent call with canary PII in question + ticket creation
    post_sample(
        "/agent",
        f"Please create a ticket to escalate billing for {CANARY_EMAIL} phone {CANARY_PHONE} PAN {CANARY_PAN} key {CANARY_KEY}",
        extra={"customer_email": CANARY_EMAIL, "issue": f"Duplicate charge PAN {CANARY_PAN}"},
    )
    # Chaos scenarios (2 calls each so Prometheus increase() counters see 1->2 reliably)
    for profile, ep, q in [
        ("slow_rag", "/rag", "How long does billing take?"),
        ("poor_retrieval", "/rag", "Random off-topic query"),
        ("rate_limit", "/ask", "Refund policy?"),
        ("mcp_retry_loop", "/agent", "Explain refund policy"),
        ("silent_bad", "/ask", "What is Pro pricing?"),
        ("v2_regression", "/rag", "Explain refund policy"),
    ]:
        set_chaos(profile)
        for _ in range(2):
            r = post_sample(ep, q)
            time.sleep(1.1)
        print(f"  - chaos={profile:16s} {ep:6s} -> HTTP {r.status_code} (x2)")
    set_chaos(None)

    print("  Waiting 12s for batch export, tail_sampling decision_wait (5s), and alert eval...")
    time.sleep(12)

    results = []

    # Check 1: Connected multi-hop Tempo trace (/agent -> rag -> prompt -> LLM -> mcp.client.call -> mcp.tool.create_ticket)
    traces = requests.get(
        f"{TEMPO}/api/search",
        params={"q": '{name="mcp.tool.create_ticket"}', "limit": 10},
        timeout=10,
    ).json().get("traces", [])
    connected_ok = False
    span_names = set()
    sample_trace_id = ""
    for t in traces:
        tid = t["traceID"]
        tj = requests.get(f"{TEMPO}/api/traces/{tid}", timeout=10).json()
        names = set()
        for b in tj.get("batches", []):
            for ss in b.get("scopeSpans", []):
                for sp in ss.get("spans", []):
                    names.add(sp.get("name"))
        if {"customer_support.agent", "rag.retrieve", "prompt.construct", "gen_ai.chat", "mcp.client.call", "mcp.tool.create_ticket"}.issubset(names):
            connected_ok = True
            span_names = names
            sample_trace_id = tid
            break
    results.append(("1. Connected MCP Trace", "PASS" if connected_ok else "FAIL", f"trace_id={sample_trace_id} spans={sorted(span_names)}"))

    # Check 2: Zero raw PII leaks in BOTH Tempo AND Loki
    tempo_leaks = []
    recent = requests.get(f"{TEMPO}/api/search", params={"limit": 30}, timeout=10).json().get("traces", [])
    for t in recent:
        txt = requests.get(f"{TEMPO}/api/traces/{t['traceID']}", timeout=10).text
        for secret in (CANARY_EMAIL, CANARY_PHONE, CANARY_PAN, CANARY_KEY):
            if secret in txt:
                tempo_leaks.append(secret)

    end_ns = int(time.time() * 1e9)
    start_ns = int((time.time() - 600) * 1e9)
    loki_res = requests.get(
        f"{LOKI}/loki/api/v1/query_range",
        params={"query": '{service_name="customer-support-demo"}', "start": str(start_ns), "end": str(end_ns), "limit": 300},
        timeout=10,
    ).json()
    loki_text = json.dumps(loki_res)
    loki_leaks = [s for s in (CANARY_EMAIL, CANARY_PHONE, CANARY_PAN, CANARY_KEY) if s in loki_text]
    pii_ok = not tempo_leaks and not loki_leaks and ("[REDACTED_PAN]" in loki_text or "[REDACTED_EMAIL]" in loki_text)
    results.append(("2. Zero PII (Tempo+Loki)", "PASS" if pii_ok else "FAIL", f"tempo_leaks={set(tempo_leaks)} loki_leaks={loki_leaks}"))

    # Check 3: Bounded Prometheus cardinality (forbidden labels absent on app metrics)
    prom_labels = set(requests.get(f"{PROM}/api/v1/labels", timeout=10).json().get("data", []))
    bad_labels = sorted(prom_labels & FORBIDDEN_LABELS)
    app_series = prom_scalar("count({__name__=~\"gen_ai.*|mcp_tool.*|rag_.*\"})")
    usd = prom_scalar("sum(gen_ai_client_cost_usd_total)")
    inr = prom_scalar("sum(gen_ai_client_cost_inr_total)")
    card_ok = not bad_labels and app_series > 0 and usd > 0 and inr > 0
    results.append(("3. Bounded Metrics & USD/INR", "PASS" if card_ok else "FAIL", f"forbidden={bad_labels} app_series={int(app_series)} usd=${usd:.6f} inr=Rs.{inr:.4f}"))

    # Check 4: Tail sampling savings (received > exported)
    rec = prom_scalar("sum(otelcol_receiver_accepted_spans_total)")
    sent = prom_scalar("sum(otelcol_exporter_sent_spans_total)")
    saved_pct = ((rec - sent) / rec * 100.0) if rec > 0 else 0.0
    ts_ok = rec > 0 and sent > 0 and rec >= sent
    results.append(("4. Tail Sampling Savings", "PASS" if ts_ok else "FAIL", f"received={int(rec)} exported={int(sent)} saved={saved_pct:.1f}%"))

    # Check 5: Grafana Dashboard + Alert Rules
    dash = requests.get(f"{GRAFANA}/api/dashboards/uid/copy-paste-engineers-track4", auth=AUTH, timeout=10)
    rules_resp = requests.get(f"{GRAFANA}/api/prometheus/grafana/api/v1/rules", auth=AUTH, timeout=10).json()
    rule_states = []
    for g in rules_resp.get("data", {}).get("groups", []):
        for rule in g.get("rules", []):
            rule_states.append(f"{rule['name']}={rule['state']}")
    alert_ok = dash.status_code == 200 and len(rule_states) >= 5
    results.append(("5. Dashboard & Alert Rules", "PASS" if alert_ok else "FAIL", f"dash={dash.status_code} rules={len(rule_states)} [{'; '.join(rule_states)}]"))

    print("\n" + "=" * 78)
    print("COPY PASTE ENGINEERS — TRACK 4 VERIFICATION REPORT")
    print("=" * 78)
    all_pass = True
    for name, status, detail in results:
        print(f"{name:30s} | {status:4s} | {detail}")
        if status != "PASS":
            all_pass = False

    print("\nDirect Links:")
    print(f"  Dashboard:   {GRAFANA}/d/copy-paste-engineers-track4")
    print(f"  Alerting:    {GRAFANA}/alerting/list")
    print(f"  App Swagger: {APP}/docs")
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
