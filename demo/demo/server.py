
import asyncio
import hashlib
import os
import re
import time
from contextlib import asynccontextmanager
from typing import Any


import httpx
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from opentelemetry import trace
from llm_obs import configure

from .mcp_tools import router as mcp_router


# ---------------------------------------------------------
# Configuration
# ---------------------------------------------------------

LLM_MODE = os.getenv("LLM_MODE", "mock").lower()
MCP_BASE_URL = os.getenv("MCP_BASE_URL", "http://127.0.0.1:8000")
OTLP_ENDPOINT = os.getenv("OTLP_ENDPOINT", "http://localhost:4317")

ACTIVE_CHAOS_PROFILE: str | None = None

tracer = trace.get_tracer("customer-support-demo")


# ---------------------------------------------------------
# Customer Support Knowledge Base
# ---------------------------------------------------------

KNOWLEDGE_BASE = [
    {
        "id": "refund-policy",
        "title": "Refund Policy",
        "content": (
            "Customers can request a refund within 30 days of purchase. "
            "Refund requests must include the order ID. Approved refunds "
            "are returned to the original payment method within 5-7 business days."
        ),
    },
    {
        "id": "billing-sla",
        "title": "Billing Support SLA",
        "content": (
            "Billing queries receive an initial response within 24 business "
            "hours. Duplicate charges and failed payments are treated as "
            "high-priority billing incidents."
        ),
    },
    {
        "id": "pricing-tiers",
        "title": "Pricing Tiers",
        "content": (
            "Basic costs $19 per month and includes 1 user. Pro costs "
            "$49 per month and includes 5 users. Enterprise pricing is "
            "custom and includes dedicated support."
        ),
    },
    {
        "id": "ticket-escalation",
        "title": "Ticket Escalation",
        "content": (
            "Customers can request escalation when an issue remains "
            "unresolved after the initial support response. Critical "
            "account access and payment issues should be marked urgent."
        ),
    },
]


# ---------------------------------------------------------
# Request and response models
# ---------------------------------------------------------

class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    prompt_version: str = "v1"
    user_id: str = "demo-user"
    session_id: str = "demo-session"
    email: str = "alex@example.com"
    phone: str = "+91-9876543210"
    pan: str = "ABCDE1234F"


class AgentRequest(AskRequest):
    customer_email: str | None = None
    issue: str = "Customer needs help with a billing question"


class ChaosRequest(BaseModel):
    profile: str | None = None


VALID_CHAOS_PROFILES = {
    None,
    "slow_rag",
    "poor_retrieval",
    "rate_limit",
    "mcp_retry_loop",
    "silent_bad",
    "v2_regression",
}

def fake_embedding(text: str, dimensions: int = 128) -> list[float]:
    """Generate a deterministic local embedding for offline retrieval."""

    vector = [0.0] * dimensions

    for word in re.findall(r"\w+", text.lower()):
        digest = hashlib.sha256(word.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions

        # Use the final digest bit to determine the direction.
        value = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[index] += value

    # Normalize the vector.
    magnitude = sum(value * value for value in vector) ** 0.5

    if magnitude:
        vector = [value / magnitude for value in vector]

    return vector

def cosine_similarity(
    vector_a: list[float],
    vector_b: list[float],
) -> float:
    """Calculate cosine similarity between two vectors."""

    return sum(
        a * b for a, b in zip(vector_a, vector_b)
    )

# ---------------------------------------------------------
# Pipeline stage 1: Retrieve
# ---------------------------------------------------------

async def retrieve(question: str) -> list[dict[str, str]]:
    """Retrieve relevant customer-support documents."""

    # TODO(attendee): Add an OpenTelemetry span around retrieval.
    # TODO(attendee): Record retrieval duration and result count.

    if ACTIVE_CHAOS_PROFILE == "slow_rag":
        await asyncio.sleep(2.1)

    if ACTIVE_CHAOS_PROFILE == "poor_retrieval":
        return [
            {
                "id": "irrelevant-document",
                "title": "Unrelated Information",
                "content": "The weather forecast is sunny today.",
            }
        ]

    question_vector = fake_embedding(question)
    scored_documents = []

    for document in KNOWLEDGE_BASE:
        document_text = f"{document['title']} {document['content']}"
        document_vector = fake_embedding(document_text)

        score = cosine_similarity(question_vector, document_vector)
        scored_documents.append((score, document))

    scored_documents.sort(key=lambda item: item[0], reverse=True)

    return [
        document
        for score, document in scored_documents[:2]
        if score > 0
    ]

# ---------------------------------------------------------
# Pipeline stage 2: Construct prompt
# ---------------------------------------------------------

def construct_prompt(
    question: str,
    documents: list[dict[str, str]],
    prompt_version: str = "v1",
) -> str:
    """Build the prompt using retrieved knowledge-base content."""

    # TODO(attendee): Add a span around prompt construction.
    # TODO(attendee): Capture prompt version and prompt length.

    context = "\n".join(
        f"{document['title']}: {document['content']}"
        for document in documents
    )

    if prompt_version == "v2":
        return (
            "You are a customer support assistant. "
            "Answer the customer using the context below. "
            "Be detailed and repeat relevant information where possible. "
            "Provide a lengthy explanation.\n\n"
            f"Context:\n{context}\n\n"
            f"Customer question: {question}"
        )

    return (
        "You are a helpful customer support assistant. "
        "Answer briefly using only the supplied context. "
        "If the context does not contain the answer, say so.\n\n"
        f"Context:\n{context}\n\n"
        f"Customer question: {question}"
    )


# ---------------------------------------------------------
# Pipeline stage 3: Infer
# ---------------------------------------------------------

async def infer(
    prompt: str,
    prompt_version: str = "v1",
) -> dict[str, Any]:
    """Generate an answer using mock, Ollama, or OpenAI mode."""

    start_time = time.perf_counter()

    
    if LLM_MODE == "mock":
        prompt_lower = prompt.lower()

        # Simulate poor retrieval: irrelevant context must not produce
        # a confident customer-support answer.
        if "weather forecast" in prompt_lower:
            answer = (
                "I could not find relevant information in the customer "
                "support knowledge base to answer that question."
            )
        elif "refund" in prompt_lower and "refund policy" in prompt_lower:
            answer = (
                "Refund requests can be submitted within 30 days of "
                "purchase. Approved refunds are returned within "
                "5-7 business days."
            )
        elif "billing" in prompt_lower or "payment" in prompt_lower:
            answer = (
                "Billing queries receive an initial response within "
                "24 business hours. Duplicate charges are high priority."
            )
        elif "pricing" in prompt_lower or "price" in prompt_lower:
            answer = (
                "Our Basic plan costs $19/month, Pro costs $49/month, "
                "and Enterprise pricing is custom."
            )
        elif "escalat" in prompt_lower:
            answer = (
                "You can request ticket escalation if your issue "
                "remains unresolved. Critical payment and account "
                "access issues should be marked urgent."
            )
        else:
            answer = (
                "I could not find enough information in the customer "
                "support knowledge base to answer that question."
            )

        # Simulated time-to-first-token for offline observability exercises.
        simulated_ttft_ms = 120.0 if prompt_version == "v1" else 360.0

        await asyncio.sleep(simulated_ttft_ms / 1000)

        token_count = max(1, len(prompt.split()) // 2 + len(answer.split()))

        if prompt_version == "v2":
            token_count *= 3


    elif LLM_MODE == "ollama":
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate"),
                json={
                    "model": os.getenv("OLLAMA_MODEL", "llama3.2"),
                    "prompt": prompt,
                    "stream": False,
                },
            )
            response.raise_for_status()
            result = response.json()

        answer = result.get("response", "")
        token_count = result.get("eval_count", 0)

    elif LLM_MODE == "openai":
        api_key = os.getenv("OPENAI_API_KEY")

        if not api_key:
            raise HTTPException(
                status_code=503,
                detail="OPENAI_API_KEY is required when LLM_MODE=openai",
            )

        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            response.raise_for_status()
            result = response.json()

        answer = result["choices"][0]["message"]["content"]
        token_count = result.get("usage", {}).get("total_tokens", 0)

    else:
        raise HTTPException(
            status_code=500,
            detail=f"Unsupported LLM_MODE: {LLM_MODE}",
        )

    elapsed_ms = (time.perf_counter() - start_time) * 1000

    return {
        "answer": answer,
        "tokens": token_count,
        "ttft_ms": (
            simulated_ttft_ms
            if LLM_MODE == "mock"
            else round(elapsed_ms, 2)
        ),
        "model": LLM_MODE,
    }


# ---------------------------------------------------------
# Pipeline stage 4: Execute MCP tool
# ---------------------------------------------------------

async def execute_mcp_tool(
    tool_name: str,
    payload: dict[str, Any],
    incoming_traceparent: str | None = None,
) -> dict[str, Any]:
    """Call the local MCP-style HTTP tool router."""

    # TODO(attendee): Propagate traceparent across this HTTP boundary.
    # TODO(attendee): Add a span for the outbound MCP tool call.

    allowed_tools = {
        "lookup_policy",
        "lookup_pricing",
        "create_ticket",
    }

    if tool_name not in allowed_tools:
        raise HTTPException(status_code=400, detail="Unknown MCP tool")

    url = f"{MCP_BASE_URL}/mcp/tools/{tool_name}"

    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.post(url, json=payload)

    if response.is_error:
        raise HTTPException(
            status_code=response.status_code,
            detail="MCP tool request failed",
        )

    return response.json()


# ---------------------------------------------------------
# FastAPI application
# ---------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Minimal tracing setup for the /ask example.
    configure(
        service_name="customer-support-demo",
        otlp_endpoint=OTLP_ENDPOINT,
    )
    yield


app = FastAPI(
    title="Customer Support AI Demo",
    description="Offline-first LLM observability workshop application",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(mcp_router)


# ---------------------------------------------------------
# Health endpoint
# ---------------------------------------------------------

@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "llm_mode": LLM_MODE,
        "chaos_profile": ACTIVE_CHAOS_PROFILE,
    }


# ---------------------------------------------------------
# Ask endpoint
# ---------------------------------------------------------

@app.post("/ask")
async def ask(request: AskRequest):
    """Basic customer-support question endpoint."""

    if ACTIVE_CHAOS_PROFILE == "rate_limit":
        raise HTTPException(status_code=429, detail="Simulated rate limit")

    effective_prompt_version = (
        "v2" if ACTIVE_CHAOS_PROFILE == "v2_regression"
        else request.prompt_version
    )

    # This is intentionally the only endpoint with a starter span.
    with tracer.start_as_current_span("customer_support.ask") as span:
        span.set_attribute("http.route", "/ask")
        span.set_attribute("prompt.version", effective_prompt_version)

        documents = await retrieve(request.question)

        prompt = construct_prompt(
            request.question,
            documents,
            effective_prompt_version,
        )

        result = await infer(prompt, effective_prompt_version)

        if ACTIVE_CHAOS_PROFILE == "silent_bad":
            result["answer"] = ""

        if ACTIVE_CHAOS_PROFILE == "v2_regression":
            result["answer"] = (
                "Your request has been processed. Please contact support."
            )

        return {
            **result,
            "retrieved_documents": len(documents),
            "prompt_version": effective_prompt_version,
        }


# ---------------------------------------------------------
# RAG endpoint
# ---------------------------------------------------------

@app.post("/rag")
async def rag(request: AskRequest):
    if ACTIVE_CHAOS_PROFILE == "rate_limit":
        raise HTTPException(status_code=429, detail="Simulated rate limit")

    effective_prompt_version = (
        "v2" if ACTIVE_CHAOS_PROFILE == "v2_regression"
        else request.prompt_version
    )

    # TODO(attendee): Instrument retrieval and prompt construction.
    documents = await retrieve(request.question)

    prompt = construct_prompt(
        request.question,
        documents,
        effective_prompt_version,
    )

    result = await infer(prompt, effective_prompt_version)

    if ACTIVE_CHAOS_PROFILE == "v2_regression":
        result["answer"] = (
            "Your request has been processed. Please contact support."
        )

    if ACTIVE_CHAOS_PROFILE == "silent_bad":
        result["answer"] = ""

    return {
        **result,
        "sources": [document["id"] for document in documents],
        "prompt_version": effective_prompt_version,
    }
# ---------------------------------------------------------
# Agent endpoint
# ---------------------------------------------------------

@app.post("/agent")
async def agent(
    request: AgentRequest,
    traceparent: str | None = Header(default=None),
):
    if ACTIVE_CHAOS_PROFILE == "rate_limit":
        raise HTTPException(status_code=429, detail="Simulated rate limit")

    effective_prompt_version = (
        "v2" if ACTIVE_CHAOS_PROFILE == "v2_regression"
        else request.prompt_version
    )

    # TODO(attendee): Instrument the agent pipeline.
    documents = await retrieve(request.question)

    prompt = construct_prompt(
        request.question,
        documents,
        effective_prompt_version,
    )

    result = await infer(prompt, effective_prompt_version)

    question_lower = request.question.lower()

    if "price" in question_lower or "pricing" in question_lower:
        tool_name = "lookup_pricing"
        tool_payload = {"tier": "pro"}
    elif "ticket" in question_lower or "escalat" in question_lower:
        tool_name = "create_ticket"
        tool_payload = {
            "customer_email": request.customer_email or request.email,
            "issue": request.issue,
            "priority": "normal",
        }
    else:
        tool_name = "lookup_policy"
        tool_payload = {"topic": request.question}

    tool_result = None

    retry_count = (
        3 if ACTIVE_CHAOS_PROFILE == "mcp_retry_loop" else 1
    )

    for _ in range(retry_count):
        tool_result = await execute_mcp_tool(
            tool_name,
            tool_payload,
            incoming_traceparent=traceparent,
        )

    if ACTIVE_CHAOS_PROFILE == "v2_regression":
        result["answer"] = (
            "Your request has been processed. Please contact support."
        )

    if ACTIVE_CHAOS_PROFILE == "silent_bad":
        result["answer"] = ""

    return {
        **result,
        "tool_name": tool_name,
        "tool_result": tool_result,
        "mcp_calls": retry_count,
        "prompt_version": effective_prompt_version,
    }


# ---------------------------------------------------------
# Chaos profile administration
# ---------------------------------------------------------

@app.post("/admin/chaos")
async def set_chaos(request: ChaosRequest):
    global ACTIVE_CHAOS_PROFILE

    if request.profile not in VALID_CHAOS_PROFILES:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Unknown chaos profile",
                "available_profiles": sorted(
                    profile for profile in VALID_CHAOS_PROFILES if profile
                ),
            },
        )

    ACTIVE_CHAOS_PROFILE = request.profile

    return {
        "active_profile": ACTIVE_CHAOS_PROFILE,
        "message": (
            "Chaos profile disabled"
            if ACTIVE_CHAOS_PROFILE is None
            else f"Chaos profile '{ACTIVE_CHAOS_PROFILE}' enabled"
        ),
    }
