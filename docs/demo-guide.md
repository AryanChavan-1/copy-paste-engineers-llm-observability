# Demo Guide

Use this short flow when showing the project to other people.

## 1. Start the stack

```bash
docker compose up -d
```

Wait a few seconds for ClickHouse, Grafana, and the query API to finish starting.

## 2. Generate sample traffic

```bash
uv run python demo/demo/simulate.py --spans 300 --routes 5
```

This creates synthetic LLM traces without needing an API key.

## 3. Open the dashboards

- Grafana: http://localhost:3000
  - Username: admin
  - Password: admin
- Query API docs: http://localhost:8000/docs

## 4. Walk through the story

Explain the flow:

1. An app emits LLM spans.
2. The OpenTelemetry collector forwards them to ClickHouse.
3. The query API exposes cost, latency, usage, error, and overview metrics.
4. Grafana turns that data into dashboards and alerts.

## 5. Optional: run the interactive demo app

If you want a live app example, set an OpenAI API key and run:

```bash
uv run python demo/demo/app.py
```

Then trigger a few requests and watch the traces appear in Grafana.
