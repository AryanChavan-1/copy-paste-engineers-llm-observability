"""Traffic simulator: generates realistic fake spans directly into ClickHouse.

Useful for testing dashboards without an OpenAI key.

Run:
    uv run python demo/demo/simulate.py --spans 200 --routes 3
"""

import argparse
import random
import time
import uuid
from datetime import UTC, datetime, timedelta

import clickhouse_connect

MODELS = [
    ("gpt-4o", 2.50, 10.00),
    ("gpt-4o-mini", 0.15, 0.60),
    ("claude-3-5-sonnet-20241022", 3.00, 15.00),
    ("claude-3-5-haiku-20241022", 0.80, 4.00),
]

ROUTES = ["/chat", "/summarise", "/classify", "/rag/ask", "/agents/run"]
STATUSES = ["STATUS_CODE_OK"] * 19 + ["STATUS_CODE_ERROR"]


def rand_span(route: str, ts: datetime) -> dict:
    model_name, input_price, output_price = random.choice(MODELS)
    input_tok = random.randint(50, 2000)
    output_tok = random.randint(10, 500)
    cost = (input_tok * input_price + output_tok * output_price) / 1_000_000
    latency = int(random.lognormvariate(6.5, 0.6))  # ~650 ms median
    status = random.choice(STATUSES)
    return {
        "timestamp": ts,
        "trace_id": uuid.uuid4().hex,
        "span_id": uuid.uuid4().hex[:16],
        "parent_span_id": "",
        "service_name": "llm-obs-demo",
        "route": route,
        "model": model_name,
        "system": "openai" if "gpt" in model_name else "anthropic",
        "input_tokens": input_tok,
        "output_tokens": output_tok,
        "latency_ms": latency,
        "cost_usd": cost,
        "prompt": "demo prompt",
        "completion": "demo completion" if status == "STATUS_CODE_OK" else "",
        "status_code": status,
        "error_message": "timeout" if status == "STATUS_CODE_ERROR" else "",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spans", type=int, default=100)
    parser.add_argument("--routes", type=int, default=3)
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--hours-back", type=int, default=6)
    args = parser.parse_args()

    client = clickhouse_connect.get_client(host=args.host, port=8123, database="llm_obs")
    routes = ROUTES[: args.routes]
    now = datetime.now(UTC)

    rows = []
    for _ in range(args.spans):
        delta = timedelta(seconds=random.randint(0, args.hours_back * 3600))
        rows.append(rand_span(random.choice(routes), now - delta))

    cols = list(rows[0].keys())
    data = [[r[c] for c in cols] for r in rows]

    client.insert("llm_obs.llm_spans", data, column_names=cols)
    print(f"Inserted {args.spans} spans across routes: {routes}")
    print("Open Grafana at http://localhost:3000 to see the data.")


if __name__ == "__main__":
    main()
