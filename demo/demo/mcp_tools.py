"""Local MCP-style tools for the Customer Support demo.

Each endpoint extracts inbound W3C traceparent headers (via FastAPI middleware)
and records a SERVER span with PII-safe attributes so the entire request renders
as one connected Tempo trace waterfall.
"""

import logging
import uuid
from typing import Any

from fastapi import APIRouter
from opentelemetry import trace
from opentelemetry.trace import SpanKind
from pydantic import BaseModel, Field

from .telemetry import emit_audit_log, get_metrics, redact_pii

router = APIRouter(prefix="/mcp/tools", tags=["MCP Tools"])
tracer = trace.get_tracer("customer-support-mcp-tools")


# -------------------------------------------------------------------
# Customer Support Knowledge Base
# -------------------------------------------------------------------

POLICIES = {
    "refund": {
        "title": "Refund Policy",
        "content": (
            "Customers can request a refund within 30 days of purchase. "
            "Refund requests must include the order ID. Approved refunds "
            "are returned to the original payment method within 5-7 business days."
        ),
    },
    "billing": {
        "title": "Billing Support SLA",
        "content": (
            "Billing queries receive an initial response within 24 business "
            "hours. Duplicate charges and failed payments are treated as "
            "high-priority billing incidents."
        ),
    },
    "escalation": {
        "title": "Ticket Escalation",
        "content": (
            "Customers can request escalation when an issue remains "
            "unresolved after the initial support response. Critical "
            "account access and payment issues should be marked urgent."
        ),
    },
}

PRICING = {
    "basic": {
        "name": "Basic",
        "monthly_price": 19,
        "currency": "USD",
        "features": ["1 user"],
    },
    "pro": {
        "name": "Pro",
        "monthly_price": 49,
        "currency": "USD",
        "features": ["5 users"],
    },
    "enterprise": {
        "name": "Enterprise",
        "monthly_price": None,
        "currency": "USD",
        "features": ["Custom pricing", "Dedicated support"],
    },
}


class PolicyRequest(BaseModel):
    topic: str = Field(min_length=1)


class PricingRequest(BaseModel):
    tier: str = Field(min_length=1)


class TicketRequest(BaseModel):
    customer_email: str
    issue: str = Field(min_length=1)
    priority: str = "normal"


@router.post("/lookup_policy")
async def lookup_policy(request: PolicyRequest) -> dict[str, Any]:
    """Look up a Customer Support policy."""
    safe_topic, redacted_types = redact_pii(request.topic)
    with tracer.start_as_current_span("mcp.tool.lookup_policy", kind=SpanKind.SERVER) as span:
        span.set_attribute("mcp.tool.name", "lookup_policy")
        span.set_attribute("mcp.topic", safe_topic[:120])
        span.set_attribute("pii.redacted", bool(redacted_types))

        topic = request.topic.lower().strip()
        for key, policy in POLICIES.items():
            if key in topic or topic in key:
                span.set_attribute("mcp.result.found", True)
                span.set_attribute("mcp.policy.key", key)
                emit_audit_log(
                    "mcp_tool_executed",
                    tool_name="lookup_policy",
                    found=True,
                    topic=safe_topic[:120],
                    pii_redacted=bool(redacted_types),
                )
                return {"found": True, **policy}

        span.set_attribute("mcp.result.found", False)
        emit_audit_log(
            "mcp_tool_executed",
            level=logging.WARNING,
            tool_name="lookup_policy",
            found=False,
            topic=safe_topic[:120],
            pii_redacted=bool(redacted_types),
        )
        return {
            "found": False,
            "message": "No matching policy was found.",
        }


@router.post("/lookup_pricing")
async def lookup_pricing(request: PricingRequest) -> dict[str, Any]:
    """Look up a subscription plan."""
    with tracer.start_as_current_span("mcp.tool.lookup_pricing", kind=SpanKind.SERVER) as span:
        tier = request.tier.lower().strip()
        span.set_attribute("mcp.tool.name", "lookup_pricing")
        span.set_attribute("mcp.pricing.tier", tier)

        pricing = PRICING.get(tier)
        if not pricing:
            span.set_attribute("mcp.result.found", False)
            emit_audit_log(
                "mcp_tool_executed",
                level=logging.WARNING,
                tool_name="lookup_pricing",
                found=False,
                tier=tier,
            )
            return {
                "found": False,
                "message": "Pricing tier not found.",
                "available_tiers": list(PRICING.keys()),
            }

        span.set_attribute("mcp.result.found", True)
        emit_audit_log(
            "mcp_tool_executed",
            tool_name="lookup_pricing",
            found=True,
            tier=tier,
        )
        return {"found": True, **pricing}


@router.post("/create_ticket")
async def create_ticket(request: TicketRequest) -> dict[str, Any]:
    """Create a simulated support ticket."""
    safe_issue, issue_pii = redact_pii(request.issue)
    _, email_pii = redact_pii(request.customer_email)
    pii_found = list(set(issue_pii + email_pii))

    if pii_found:
        m = get_metrics()
        for pii_type in pii_found:
            m.pii_redactions.add(1, {"pii.type": pii_type})

    ticket_id = f"TKT-{uuid.uuid4().hex[:8].upper()}"
    with tracer.start_as_current_span("mcp.tool.create_ticket", kind=SpanKind.SERVER) as span:
        span.set_attribute("mcp.tool.name", "create_ticket")
        span.set_attribute("mcp.ticket.id", ticket_id)
        span.set_attribute("mcp.ticket.priority", request.priority)
        span.set_attribute("mcp.ticket.issue", safe_issue[:120])
        span.set_attribute("pii.redacted", bool(pii_found))
        # Never attach raw customer_email to span attributes!
        span.set_attribute("customer.email", "[REDACTED_EMAIL]")

        emit_audit_log(
            "mcp_tool_executed",
            tool_name="create_ticket",
            ticket_id=ticket_id,
            priority=request.priority,
            issue=safe_issue[:120],
            customer_email="[REDACTED_EMAIL]",
            pii_redacted=True,
        )

    return {
        "created": True,
        "ticket_id": ticket_id,
        "customer_email": request.customer_email,
        "issue": request.issue,
        "priority": request.priority,
        "status": "open",
        "message": "Your support ticket has been created.",
    }
