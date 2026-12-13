
"""Local MCP-style tools for the Customer Support demo.

These endpoints simulate a separate tool service. The agent will call
them over HTTP so attendees can implement traceparent propagation.
"""
import uuid
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

router = APIRouter(prefix="/mcp/tools", tags=["MCP Tools"])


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
    topic = request.topic.lower().strip()

    for key, policy in POLICIES.items():
        if key in topic or topic in key:
            return {"found": True, **policy}

    return {
        "found": False,
        "message": "No matching policy was found.",
    }


@router.post("/lookup_pricing")
async def lookup_pricing(request: PricingRequest) -> dict[str, Any]:
    """Look up a subscription plan."""
    tier = request.tier.lower().strip()
    pricing = PRICING.get(tier)

    if not pricing:
        return {
            "found": False,
            "message": "Pricing tier not found.",
            "available_tiers": list(PRICING.keys()),
        }

    return {"found": True, **pricing}


@router.post("/create_ticket")
async def create_ticket(request: TicketRequest) -> dict[str, Any]:
    """Create a simulated support ticket."""

    return {
        "created": True,
        "ticket_id": f"TKT-{uuid.uuid4().hex[:8].upper()}",
        "customer_email": request.customer_email,
        "issue": request.issue,
        "priority": request.priority,
        "status": "open",
        "message": "Your support ticket has been created.",
    }
