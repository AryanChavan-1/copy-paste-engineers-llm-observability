import asyncio
import hashlib
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from opentelemetry import context as otel_context
from opentelemetry import propagate, trace
from opentelemetry.trace import SpanKind, Status, StatusCode
from pydantic import BaseModel, Field

from .mcp_tools import router as mcp_router
from .telemetry import (
    emit_audit_log,
    estimate_cost_usd_inr,
    get_metrics,
    init_telemetry,
    redact_pii,
    safe_preview,
)

# ---------------------------------------------------------
# Configuration
# ---------------------------------------------------------

SERVICE_NAME = os.getenv("LLM_OBS_SERVICE_NAME", "customer-support-demo")
LLM_MODE = os.getenv("LLM_MODE", "mock").lower()
MCP_BASE_URL = os.getenv("MCP_BASE_URL", "http://127.0.0.1:8000")
OTLP_ENDPOINT = os.getenv("OTLP_ENDPOINT", "http://localhost:4317")

ACTIVE_CHAOS_PROFILE: str | None = None

tracer = trace.get_tracer(SERVICE_NAME)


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
        value = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[index] += value

    magnitude = sum(value * value for value in vector) ** 0.5
    if magnitude:
        vector = [value / magnitude for value in vector]

    return vector


def cosine_similarity(vector_a: list[float], vector_b: list[float]) -> float:
    """Calculate cosine similarity between two vectors."""
    return sum(a * b for a, b in zip(vector_a, vector_b))


def _record_request_pii_hygiene(request: AskRequest) -> list[str]:
    """Detect and count PII fields stripped before telemetry export."""
    found_types: set[str] = set()
    for field_val in (
        request.question,
        request.email,
        request.phone,
        request.pan,
        getattr(request, "customer_email", None) or "",
        getattr(request, "issue", "") or "",
    ):
        _, found = redact_pii(field_val)
        found_types.update(found)

    if found_types:
        m = get_metrics()
        for pii_type in found_types:
            m.pii_redactions.add(1, {"pii.type": pii_type})

    return sorted(found_types)


def _evaluate_quality_and_record(
    *,
    span: trace.Span,
    route: str,
    prompt_version: str,
    documents: list[dict[str, str]],
    result: dict[str, Any],
    elapsed_sec: float,
    mcp_calls: int = 0,
    pii_types: list[str] | None = None,
    question: str = "",
) -> list[str]:
    """Evaluate silent AI failures, record bounded-cardinality metrics with exemplars, and emit audit log."""
    m = get_metrics()
    issues: list[str] = []
    answer = result.get("answer", "") or ""
    answer_lower = answer.lower()

    if not answer.strip():
        issues.append("empty_answer")

    if not documents or any(doc.get("id") == "irrelevant-document" for doc in documents):
        issues.append("poor_retrieval")

    if prompt_version == "v2" and "your request has been processed. please contact support." in answer_lower:
        issues.append("v2_generic_regression")

    if mcp_calls > 1:
        issues.append("mcp_retry_loop")

    # Determine tokens & realistic USD/INR cost
    total_tokens = int(result.get("tokens", 0) or 0)
    input_tokens = max(1, int(total_tokens * 0.45))
    output_tokens = max(0, total_tokens - input_tokens)
    model_name = str(result.get("model", LLM_MODE))
    cost_usd, cost_inr = estimate_cost_usd_inr(model_name, input_tokens, output_tokens)
    ttft_sec = float(result.get("ttft_ms", 0.0) or 0.0) / 1000.0

    # Strictly bounded labels — NEVER user_id, session_id, prompt, email, phone, pan, or trace_id
    base_attrs = {
        "http.route": route,
        "prompt_version": prompt_version,
        "gen_ai.request.model": model_name,
    }

    # Record metrics INSIDE active span so Prometheus receives OTel Exemplars (trace_id)
    m.http_request_duration.record(
        elapsed_sec,
        {"http.route": route, "http.response.status_code": "200", "prompt_version": prompt_version},
    )
    m.ttft_seconds.record(ttft_sec, base_attrs)
    m.token_usage.add(input_tokens, {**base_attrs, "gen_ai.token.type": "input"})
    m.token_usage.add(output_tokens, {**base_attrs, "gen_ai.token.type": "output"})
    m.cost_usd.add(cost_usd, base_attrs)
    m.cost_inr.add(cost_inr, base_attrs)

    quality_score = 1.0
    for reason in issues:
        if reason != "mcp_retry_loop":
            m.quality_failures.add(
                1,
                {"http.route": route, "prompt_version": prompt_version, "reason": reason},
            )
        quality_score = min(quality_score, 0.2 if reason == "poor_retrieval" else 0.0)

    # Enrich span attributes for Tempo & quality-aware tail_sampling
    span.set_attribute("http.response.status_code", 200)
    span.set_attribute("gen_ai.usage.input_tokens", input_tokens)
    span.set_attribute("gen_ai.usage.output_tokens", output_tokens)
    span.set_attribute("gen_ai.usage.total_tokens", total_tokens)
    span.set_attribute("gen_ai.client.ttft_ms", round(ttft_sec * 1000.0, 2))
    span.set_attribute("llm_obs.cost_usd", round(cost_usd, 8))
    span.set_attribute("llm_obs.cost_inr", round(cost_inr, 6))
    span.set_attribute("llm.quality.score", quality_score)
    span.set_attribute("llm.quality.issues", ",".join(issues) if issues else "none")
    span.set_attribute("pii.redacted", bool(pii_types))
    if mcp_calls:
        span.set_attribute("mcp.retry.count", mcp_calls)

    # Signal quality-aware tail_sampling to retain 100% of interesting traces
    must_keep = bool(issues) or elapsed_sec >= 0.8 or prompt_version == "v2" or mcp_calls > 1
    span.set_attribute("llm.sample.keep", "true" if must_keep else "false")

    safe_q, _ = safe_preview(question, max_len=140)
    emit_audit_log(
        "llm_request_completed",
        level=logging.WARNING if issues else logging.INFO,
        http_route=route,
        status_code=200,
        prompt_version=prompt_version,
        model=model_name,
        ttft_ms=round(ttft_sec * 1000.0, 2),
        latency_ms=round(elapsed_sec * 1000.0, 2),
        tokens=total_tokens,
        cost_usd=round(cost_usd, 8),
        cost_inr=round(cost_inr, 6),
        docs_retrieved=len(documents),
        mcp_calls=mcp_calls,
        quality_issues=issues,
        chaos_profile=ACTIVE_CHAOS_PROFILE or "none",
        pii_redacted=bool(pii_types),
        pii_types_redacted=pii_types or [],
        question_preview=safe_q,
    )
    return issues


def _handle_rate_limit(route: str, prompt_version: str, start_time: float, span: trace.Span) -> None:
    elapsed_sec = time.perf_counter() - start_time
    span.set_attribute("http.response.status_code", 429)
    span.set_attribute("chaos.profile", "rate_limit")
    span.set_attribute("llm.sample.keep", "true")
    span.set_status(Status(StatusCode.ERROR, "Simulated 429 rate limit"))

    m = get_metrics()
    m.http_request_duration.record(
        elapsed_sec,
        {"http.route": route, "http.response.status_code": "429", "prompt_version": prompt_version},
    )
    emit_audit_log(
        "llm_rate_limited",
        level=logging.ERROR,
        http_route=route,
        status_code=429,
        prompt_version=prompt_version,
        chaos_profile="rate_limit",
        latency_ms=round(elapsed_sec * 1000.0, 2),
    )


# ---------------------------------------------------------
# Pipeline stage 1: Retrieve
# ---------------------------------------------------------


async def retrieve(question: str, route: str = "/ask") -> list[dict[str, str]]:
    """Retrieve relevant customer-support documents."""
    start = time.perf_counter()
    safe_q, _ = safe_preview(question, max_len=120)

    with tracer.start_as_current_span("rag.retrieve") as span:
        span.set_attribute("http.route", route)
        span.set_attribute("rag.query", safe_q)

        if ACTIVE_CHAOS_PROFILE == "slow_rag":
            span.set_attribute("chaos.profile", "slow_rag")
            await asyncio.sleep(2.1)

        if ACTIVE_CHAOS_PROFILE == "poor_retrieval":
            span.set_attribute("chaos.profile", "poor_retrieval")
            docs = [
                {
                    "id": "irrelevant-document",
                    "title": "Unrelated Information",
                    "content": "The weather forecast is sunny today.",
                }
            ]
            elapsed = time.perf_counter() - start
            span.set_attribute("rag.docs_retrieved", len(docs))
            span.set_attribute("rag.retrieval.quality", "poor")
            span.set_attribute("rag.top_score", 0.05)
            span.set_attribute("llm.sample.keep", "true")
            m = get_metrics()
            m.rag_duration.record(elapsed, {"http.route": route, "quality": "poor"})
            m.rag_docs_retrieved.record(len(docs), {"http.route": route, "quality": "poor"})
            return docs

        question_vector = fake_embedding(question)
        scored_documents = []
        for document in KNOWLEDGE_BASE:
            document_text = f"{document['title']} {document['content']}"
            document_vector = fake_embedding(document_text)
            score = cosine_similarity(question_vector, document_vector)
            scored_documents.append((score, document))

        scored_documents.sort(key=lambda item: item[0], reverse=True)
        docs = [document for score, document in scored_documents[:2] if score > 0]
        top_score = scored_documents[0][0] if scored_documents else 0.0
        quality = "good" if docs else "empty"

        elapsed = time.perf_counter() - start
        span.set_attribute("rag.docs_retrieved", len(docs))
        span.set_attribute("rag.retrieval.quality", quality)
        span.set_attribute("rag.top_score", round(top_score, 4))
        if quality == "empty":
            span.set_attribute("llm.sample.keep", "true")

        m = get_metrics()
        m.rag_duration.record(elapsed, {"http.route": route, "quality": quality})
        m.rag_docs_retrieved.record(len(docs), {"http.route": route, "quality": quality})
        return docs


# ---------------------------------------------------------
# Pipeline stage 2: Construct prompt
# ---------------------------------------------------------


def construct_prompt(
    question: str,
    documents: list[dict[str, str]],
    prompt_version: str = "v1",
) -> str:
    """Build the prompt using retrieved knowledge-base content."""
    with tracer.start_as_current_span("prompt.construct") as span:
        context = "\n".join(
            f"{document['title']}: {document['content']}"
            for document in documents
        )

        if prompt_version == "v2":
            prompt_text = (
                "You are a customer support assistant. "
                "Answer the customer using the context below. "
                "Be detailed and repeat relevant information where possible. "
                "Provide a lengthy explanation.\n\n"
                f"Context:\n{context}\n\n"
                f"Customer question: {question}"
            )
        else:
            prompt_text = (
                "You are a helpful customer support assistant. "
                "Answer briefly using only the supplied context. "
                "If the context does not contain the answer, say so.\n\n"
                f"Context:\n{context}\n\n"
                f"Customer question: {question}"
            )

        safe_prompt, redacted = safe_preview(prompt_text, max_len=240)
        span.set_attribute("prompt.version", prompt_version)
        span.set_attribute("prompt.length_chars", len(prompt_text))
        span.set_attribute("prompt.context_docs", len(documents))
        span.set_attribute("prompt.preview", safe_prompt)
        span.set_attribute("pii.redacted", bool(redacted))
        return prompt_text


# ---------------------------------------------------------
# Pipeline stage 3: Infer
# ---------------------------------------------------------


async def infer(
    prompt: str,
    prompt_version: str = "v1",
) -> dict[str, Any]:
    """Generate an answer using mock, Ollama, or OpenAI mode."""
    start_time = time.perf_counter()

    with tracer.start_as_current_span("gen_ai.chat") as span:
        span.set_attribute("gen_ai.operation.name", "chat")
        span.set_attribute("gen_ai.system", "openai" if LLM_MODE == "openai" else LLM_MODE)
        span.set_attribute("gen_ai.request.model", LLM_MODE)
        span.set_attribute("prompt.version", prompt_version)

        if LLM_MODE == "mock":
            prompt_lower = prompt.lower()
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
        ttft_ms = simulated_ttft_ms if LLM_MODE == "mock" else round(elapsed_ms, 2)
        in_tok = max(1, int(token_count * 0.45))
        out_tok = max(0, token_count - in_tok)
        span.set_attribute("gen_ai.response.model", LLM_MODE)
        span.set_attribute("gen_ai.usage.input_tokens", in_tok)
        span.set_attribute("gen_ai.usage.output_tokens", out_tok)
        span.set_attribute("gen_ai.usage.total_tokens", token_count)
        span.set_attribute("gen_ai.client.ttft_ms", ttft_ms)

        return {
            "answer": answer,
            "tokens": token_count,
            "ttft_ms": ttft_ms,
            "model": LLM_MODE,
        }


# ---------------------------------------------------------
# Pipeline stage 4: Execute MCP tool (with W3C traceparent)
# ---------------------------------------------------------


async def execute_mcp_tool(
    tool_name: str,
    payload: dict[str, Any],
    incoming_traceparent: str | None = None,
    attempt: int = 1,
    total_attempts: int = 1,
) -> dict[str, Any]:
    """Call the local MCP-style HTTP tool router with W3C traceparent propagation."""
    allowed_tools = {"lookup_policy", "lookup_pricing", "create_ticket"}
    if tool_name not in allowed_tools:
        raise HTTPException(status_code=400, detail="Unknown MCP tool")

    url = f"{MCP_BASE_URL}/mcp/tools/{tool_name}"
    start = time.perf_counter()
    m = get_metrics()

    with tracer.start_as_current_span("mcp.client.call", kind=SpanKind.CLIENT) as span:
        span.set_attribute("mcp.tool.name", tool_name)
        span.set_attribute("mcp.server.url", url)
        span.set_attribute("mcp.retry.attempt", attempt)
        span.set_attribute("mcp.retry.count", total_attempts)
        span.set_attribute("peer.service", "mcp-tools")
        if total_attempts > 1:
            span.set_attribute("mcp.retry.loop", True)
            span.set_attribute("llm.sample.keep", "true")

        headers: dict[str, str] = {}
        # Propagate active span context as W3C traceparent (plus tracestate if set)
        propagate.inject(headers)
        if "traceparent" not in headers and incoming_traceparent:
            headers["traceparent"] = incoming_traceparent

        status_label = "ok"
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.post(url, json=payload, headers=headers)
            span.set_attribute("http.response.status_code", response.status_code)
            if response.is_error:
                status_label = "error"
                span.set_status(Status(StatusCode.ERROR, f"MCP tool HTTP {response.status_code}"))
                raise HTTPException(
                    status_code=response.status_code,
                    detail="MCP tool request failed",
                )
            return response.json()
        except Exception as exc:
            status_label = "error"
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            raise
        finally:
            elapsed = time.perf_counter() - start
            m.mcp_tool_calls.add(1, {"mcp.tool.name": tool_name, "status": status_label})
            m.mcp_tool_duration.record(elapsed, {"mcp.tool.name": tool_name, "status": status_label})
            if attempt > 1:
                m.mcp_tool_retries.add(1, {"mcp.tool.name": tool_name})


# ---------------------------------------------------------
# FastAPI application + W3C traceparent extraction middleware
# ---------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    global tracer
    tracer = init_telemetry(
        service_name=SERVICE_NAME,
        otlp_endpoint=OTLP_ENDPOINT,
    )
    yield


app = FastAPI(
    title="Customer Support AI Demo",
    description="Offline-first LLM observability demo (Copy Paste Engineers — Track 4)",
    version="1.0.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def w3c_traceparent_middleware(request: Request, call_next):
    """Extract inbound W3C traceparent only if FastAPI native tracing didn't already set a valid span."""
    current = trace.get_current_span()
    if current and current.get_span_context().is_valid:
        return await call_next(request)
    carrier = {k.lower(): v for k, v in request.headers.items()}
    ctx = propagate.extract(carrier)
    token = otel_context.attach(ctx)
    try:
        return await call_next(request)
    finally:
        otel_context.detach(token)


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
    """Customer-support question endpoint with full OTel instrumentation."""
    req_start = time.perf_counter()
    effective_prompt_version = (
        "v2" if ACTIVE_CHAOS_PROFILE == "v2_regression" else request.prompt_version
    )
    pii_types = _record_request_pii_hygiene(request)

    with tracer.start_as_current_span("customer_support.ask", kind=SpanKind.SERVER) as span:
        span.set_attribute("http.route", "/ask")
        span.set_attribute("prompt.version", effective_prompt_version)
        span.set_attribute("chaos.profile", ACTIVE_CHAOS_PROFILE or "none")

        if ACTIVE_CHAOS_PROFILE == "rate_limit":
            _handle_rate_limit("/ask", effective_prompt_version, req_start, span)
            raise HTTPException(status_code=429, detail="Simulated rate limit")

        documents = await retrieve(request.question, route="/ask")
        prompt = construct_prompt(request.question, documents, effective_prompt_version)
        result = await infer(prompt, effective_prompt_version)

        if ACTIVE_CHAOS_PROFILE == "silent_bad":
            result["answer"] = ""

        if ACTIVE_CHAOS_PROFILE == "v2_regression":
            result["answer"] = "Your request has been processed. Please contact support."

        _evaluate_quality_and_record(
            span=span,
            route="/ask",
            prompt_version=effective_prompt_version,
            documents=documents,
            result=result,
            elapsed_sec=time.perf_counter() - req_start,
            pii_types=pii_types,
            question=request.question,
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
    req_start = time.perf_counter()
    effective_prompt_version = (
        "v2" if ACTIVE_CHAOS_PROFILE == "v2_regression" else request.prompt_version
    )
    pii_types = _record_request_pii_hygiene(request)

    with tracer.start_as_current_span("customer_support.rag", kind=SpanKind.SERVER) as span:
        span.set_attribute("http.route", "/rag")
        span.set_attribute("prompt.version", effective_prompt_version)
        span.set_attribute("chaos.profile", ACTIVE_CHAOS_PROFILE or "none")

        if ACTIVE_CHAOS_PROFILE == "rate_limit":
            _handle_rate_limit("/rag", effective_prompt_version, req_start, span)
            raise HTTPException(status_code=429, detail="Simulated rate limit")

        documents = await retrieve(request.question, route="/rag")
        prompt = construct_prompt(request.question, documents, effective_prompt_version)
        result = await infer(prompt, effective_prompt_version)

        if ACTIVE_CHAOS_PROFILE == "v2_regression":
            result["answer"] = "Your request has been processed. Please contact support."

        if ACTIVE_CHAOS_PROFILE == "silent_bad":
            result["answer"] = ""

        _evaluate_quality_and_record(
            span=span,
            route="/rag",
            prompt_version=effective_prompt_version,
            documents=documents,
            result=result,
            elapsed_sec=time.perf_counter() - req_start,
            pii_types=pii_types,
            question=request.question,
        )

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
    req_start = time.perf_counter()
    effective_prompt_version = (
        "v2" if ACTIVE_CHAOS_PROFILE == "v2_regression" else request.prompt_version
    )
    pii_types = _record_request_pii_hygiene(request)

    with tracer.start_as_current_span("customer_support.agent", kind=SpanKind.SERVER) as span:
        span.set_attribute("http.route", "/agent")
        span.set_attribute("prompt.version", effective_prompt_version)
        span.set_attribute("chaos.profile", ACTIVE_CHAOS_PROFILE or "none")

        if ACTIVE_CHAOS_PROFILE == "rate_limit":
            _handle_rate_limit("/agent", effective_prompt_version, req_start, span)
            raise HTTPException(status_code=429, detail="Simulated rate limit")

        documents = await retrieve(request.question, route="/agent")
        prompt = construct_prompt(request.question, documents, effective_prompt_version)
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
        retry_count = 3 if ACTIVE_CHAOS_PROFILE == "mcp_retry_loop" else 1

        for attempt in range(1, retry_count + 1):
            tool_result = await execute_mcp_tool(
                tool_name,
                tool_payload,
                incoming_traceparent=traceparent,
                attempt=attempt,
                total_attempts=retry_count,
            )

        if ACTIVE_CHAOS_PROFILE == "v2_regression":
            result["answer"] = "Your request has been processed. Please contact support."

        if ACTIVE_CHAOS_PROFILE == "silent_bad":
            result["answer"] = ""

        _evaluate_quality_and_record(
            span=span,
            route="/agent",
            prompt_version=effective_prompt_version,
            documents=documents,
            result=result,
            elapsed_sec=time.perf_counter() - req_start,
            mcp_calls=retry_count,
            pii_types=pii_types,
            question=request.question,
        )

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
    emit_audit_log(
        "chaos_profile_changed",
        level=logging.WARNING if ACTIVE_CHAOS_PROFILE else logging.INFO,
        active_profile=ACTIVE_CHAOS_PROFILE or "none",
    )

    return {
        "active_profile": ACTIVE_CHAOS_PROFILE,
        "message": (
            "Chaos profile disabled"
            if ACTIVE_CHAOS_PROFILE is None
            else f"Chaos profile '{ACTIVE_CHAOS_PROFILE}' enabled"
        ),
    }
