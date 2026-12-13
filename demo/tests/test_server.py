
import pytest
import time
from fastapi.testclient import TestClient

from demo.server import app


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def reset_chaos(client):
    """Ensure each test starts without an active chaos profile."""
    client.post("/admin/chaos", json={"profile": None})
    yield
    client.post("/admin/chaos", json={"profile": None})


def sample_payload(**overrides):
    payload = {
        "question": "Can I get a refund for my recent purchase?",
        "user_id": "test-user-001",
        "session_id": "test-session-001",
        "email": "alex.sharma@example.com",
        "phone": "+91-9876543210",
        "pan": "ABCDE1234F",
        "prompt_version": "v1",
    }
    payload.update(overrides)
    return payload


def test_health_endpoint(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
    assert response.json()["llm_mode"] == "mock"


def test_ask_endpoint(client):
    response = client.post("/ask", json=sample_payload())

    assert response.status_code == 200
    assert "answer" in response.json()
    assert response.json()["model"] == "mock"


def test_rag_endpoint(client):
    response = client.post("/rag", json=sample_payload())

    assert response.status_code == 200
    assert "answer" in response.json()



async def test_agent_endpoint(client, monkeypatch):
    async def fake_execute_mcp_tool(*args, **kwargs):
        return {
            "found": True,
            "title": "Refund Policy",
            "content": "Refunds are available within 30 days.",
        }

    monkeypatch.setattr(
        "demo.server.execute_mcp_tool",
        fake_execute_mcp_tool,
    )

    response = client.post("/agent", json=sample_payload())

    assert response.status_code == 200
    assert "answer" in response.json()
    assert response.json()["tool_name"] == "lookup_policy"
    assert response.json()["mcp_calls"] >= 1



def test_enable_chaos_profile(client):
    response = client.post(
        "/admin/chaos",
        json={"profile": "mcp_retry_loop"},
    )

    assert response.status_code == 200
    assert response.json()["active_profile"] == "mcp_retry_loop"


def test_reset_chaos_profile(client):
    client.post(
        "/admin/chaos",
        json={"profile": "mcp_retry_loop"},
    )

    response = client.post(
        "/admin/chaos",
        json={"profile": None},
    )

    assert response.status_code == 200
    assert response.json()["active_profile"] is None


def test_rate_limit_chaos(client):
    client.post(
        "/admin/chaos",
        json={"profile": "rate_limit"},
    )

    response = client.post("/ask", json=sample_payload())

    assert response.status_code == 429


def test_missing_question(client):
    payload = sample_payload()
    payload.pop("question")

    response = client.post("/ask", json=payload)

    assert response.status_code == 422

def test_v2_regression_uses_v2_and_infers_once(client, monkeypatch):
    from demo import server

    inference_calls = []

    async def fake_infer(prompt, prompt_version="v1"):
        inference_calls.append(prompt_version)
        return {
            "answer": "Normal answer",
            "model": "mock",
            "tokens": 100,
            "ttft_ms": 50,
        }

    monkeypatch.setattr(server, "infer", fake_infer)

    client.post("/admin/chaos", json={"profile": "v2_regression"})
    response = client.post("/ask", json=sample_payload())

    assert response.status_code == 200
    assert response.json()["prompt_version"] == "v2"
    assert response.json()["answer"] == (
        "Your request has been processed. Please contact support."
    )
    assert inference_calls == ["v2"]

async def test_agent_passes_supplied_email_to_mcp(client, monkeypatch):
    from demo import server

    captured_payload = {}

    async def fake_execute_mcp_tool(tool_name, payload, **kwargs):
        captured_payload.update(payload)
        return {
            "found": True,
            "title": "Ticket Created",
            "content": "Ticket created successfully.",
        }

    monkeypatch.setattr(
        server,
        "execute_mcp_tool",
        fake_execute_mcp_tool,
    )

    response = client.post(
        "/agent",
        json=sample_payload(
            question="Please create a ticket for escalation",
            email="customer@example.com",
        ),
    )

    assert response.status_code == 200
    assert response.json()["tool_name"] == "create_ticket"
    assert captured_payload["customer_email"] == "customer@example.com"

async def test_v2_has_three_times_tokens_and_higher_ttft(monkeypatch):
    from demo import server

    monkeypatch.setattr(server, "LLM_MODE", "mock")

    prompt = "Can I get a refund for my purchase?"

    v1 = await server.infer(prompt, prompt_version="v1")
    v2 = await server.infer(prompt, prompt_version="v2")

    assert v1["tokens"] > 0
    assert v2["tokens"] == v1["tokens"] * 3

    assert v1["ttft_ms"] == 120.0
    assert v2["ttft_ms"] == 360.0

def test_mcp_lookup_policy(client):
    response = client.post(
        "/mcp/tools/lookup_policy",
        json={"topic": "refund"},
    )

    assert response.status_code == 200
    assert response.json()["found"] is True
    assert response.json()["title"] == "Refund Policy"


def test_mcp_lookup_unknown_policy(client):
    response = client.post(
        "/mcp/tools/lookup_policy",
        json={"topic": "shipping"},
    )

    assert response.status_code == 200
    assert response.json()["found"] is False


def test_mcp_lookup_pricing(client):
    response = client.post(
        "/mcp/tools/lookup_pricing",
        json={"tier": "pro"},
    )

    assert response.status_code == 200
    assert response.json()["found"] is True
    assert response.json()["monthly_price"] == 49


def test_mcp_lookup_unknown_pricing(client):
    response = client.post(
        "/mcp/tools/lookup_pricing",
        json={"tier": "premium"},
    )

    assert response.status_code == 200
    assert response.json()["found"] is False
    assert "available_tiers" in response.json()


def test_mcp_create_ticket(client):
    response = client.post(
        "/mcp/tools/create_ticket",
        json={
            "customer_email": "customer@example.com",
            "issue": "Unable to access account",
            "priority": "urgent",
        },
    )

    assert response.status_code == 200
    assert response.json()["created"] is True
    assert response.json()["priority"] == "urgent"
    assert response.json()["status"] == "open"
    assert response.json()["ticket_id"].startswith("TKT-")


def test_mcp_create_ticket_missing_issue(client):
    response = client.post(
        "/mcp/tools/create_ticket",
        json={"customer_email": "customer@example.com"},
    )

    assert response.status_code == 422


def test_rag_v2_regression(client, monkeypatch):
    from demo import server

    inference_calls = []

    async def fake_infer(prompt, prompt_version="v1"):
        inference_calls.append(prompt_version)
        return {
            "answer": "Normal answer",
            "model": "mock",
            "tokens": 100,
            "ttft_ms": 50,
        }

    monkeypatch.setattr(server, "infer", fake_infer)

    client.post("/admin/chaos", json={"profile": "v2_regression"})
    response = client.post("/rag", json=sample_payload())

    assert response.status_code == 200
    assert response.json()["prompt_version"] == "v2"
    assert response.json()["answer"] == (
        "Your request has been processed. Please contact support."
    )
    assert inference_calls == ["v2"]


def test_agent_v2_regression(client, monkeypatch):
    from demo import server

    inference_calls = []

    async def fake_infer(prompt, prompt_version="v1"):
        inference_calls.append(prompt_version)
        return {
            "answer": "Normal answer",
            "model": "mock",
            "tokens": 100,
            "ttft_ms": 50,
        }

    async def fake_execute_mcp_tool(*args, **kwargs):
        return {"found": True, "content": "Refund policy"}

    monkeypatch.setattr(server, "infer", fake_infer)
    monkeypatch.setattr(server, "execute_mcp_tool", fake_execute_mcp_tool)

    client.post("/admin/chaos", json={"profile": "v2_regression"})
    response = client.post("/agent", json=sample_payload())

    assert response.status_code == 200
    assert response.json()["prompt_version"] == "v2"
    assert response.json()["answer"] == (
        "Your request has been processed. Please contact support."
    )
    assert inference_calls == ["v2"]


def test_poor_retrieval_chaos(client):
    client.post(
        "/admin/chaos",
        json={"profile": "poor_retrieval"},
    )

    response = client.post("/rag", json=sample_payload())

    assert response.status_code == 200
    assert response.json()["sources"] == ["irrelevant-document"]
    assert (
        "could not find relevant information"
        in response.json()["answer"].lower()
    )


def test_silent_bad_chaos(client):
    client.post(
        "/admin/chaos",
        json={"profile": "silent_bad"},
    )

    response = client.post("/ask", json=sample_payload())

    assert response.status_code == 200
    assert response.json()["answer"] == ""

async def test_mcp_retry_loop_chaos(client, monkeypatch):
    from demo import server

    calls = []

    async def fake_execute_mcp_tool(*args, **kwargs):
        calls.append(args[0])
        return {"found": True, "content": "Mock result"}

    monkeypatch.setattr(
        server,
        "execute_mcp_tool",
        fake_execute_mcp_tool,
    )

    client.post(
        "/admin/chaos",
        json={"profile": "mcp_retry_loop"},
    )

    response = client.post("/agent", json=sample_payload())

    assert response.status_code == 200
    assert response.json()["mcp_calls"] == 3
    assert len(calls) == 3

def test_slow_rag_chaos(client):
    client.post("/admin/chaos", json={"profile": "slow_rag"})

    start = time.perf_counter()
    response = client.post("/rag", json=sample_payload())
    elapsed = time.perf_counter() - start

    assert response.status_code == 200
    assert elapsed >= 2.0