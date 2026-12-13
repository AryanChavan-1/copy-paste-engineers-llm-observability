
"""Generate synthetic customer-support traffic for the observability demo."""

import argparse
import asyncio
import random
import uuid

import httpx

BASE_URL = "http://127.0.0.1:8000"

QUESTIONS = [
    "Can I get a refund for my recent purchase?",
    "How long does a billing issue take to resolve?",
    "What is included in the Pro pricing plan?",
    "I need help escalating my support ticket.",
    "Why was I charged twice this month?",
    "Can you explain your refund policy?",
]

CHAOS_PROFILES = [
    "slow_rag",
    "poor_retrieval",
    "rate_limit",
    "mcp_retry_loop",
    "silent_bad",
    "v2_regression",
]

FAKE_CUSTOMERS = [
    {
        "email": "alex.sharma@example.com",
        "phone": "+91-9876543210",
        "pan": "ABCDE1234F",
    },
    {
        "email": "riya.patel@example.com",
        "phone": "+91-9123456780",
        "pan": "FGHIJ5678K",
    },
    {
        "email": "sam.wilson@example.com",
        "phone": "+1-202-555-0147",
        "pan": "KLMNO9012P",
    },
]


async def send_request(
    client: httpx.AsyncClient,
    endpoint: str,
    chaos_profile: str | None = None,
) -> None:
    customer = random.choice(FAKE_CUSTOMERS)

    payload = {
        "question": random.choice(QUESTIONS),
        "user_id": f"user-{uuid.uuid4().hex[:8]}",
        "session_id": f"session-{uuid.uuid4().hex[:8]}",
        "email": customer["email"],
        "phone": customer["phone"],
        "pan": customer["pan"],
        "prompt_version": "v2" if chaos_profile == "v2_regression" else "v1",
    }

    try:
        if chaos_profile:
            # TODO(attendee): Instrument chaos-profile traffic separately.
            await client.post(
                "/admin/chaos",
                json={"profile": chaos_profile},
            )

        response = await client.post(endpoint, json=payload)
        print(
            f"{endpoint:8} | "
            f"chaos={chaos_profile or 'none':16} | "
            f"status={response.status_code}"
        )

    except httpx.HTTPError as exc:
        print(f"{endpoint} | request failed: {exc}")


async def run_traffic(total_requests: int, interval: float) -> None:
    endpoints = ["/ask", "/rag", "/agent"]

    async with httpx.AsyncClient(
        base_url=BASE_URL,
        timeout=30.0,
    ) as client:
        # Reset any previously active chaos profile.
        await client.post("/admin/chaos", json={"profile": None})

        for index in range(total_requests):
            # 95% normal traffic, 5% chaos traffic.
            chaos_profile = (
                random.choice(CHAOS_PROFILES)
                if random.random() < 0.05
                else None
            )

            if chaos_profile == "mcp_retry_loop":
                endpoint = "/agent"
            elif chaos_profile in {"slow_rag", "poor_retrieval"}:
                endpoint = "/rag"
            elif chaos_profile in {"rate_limit", "v2_regression"}:
                endpoint = "/ask"
            elif chaos_profile == "silent_bad":
                endpoint = random.choice(endpoints)
            else:
                endpoint = random.choice(endpoints)

            await send_request(client, endpoint, chaos_profile)

            # Reset chaos after each request to avoid contaminating
            # subsequent normal requests.
            if chaos_profile:
                await client.post("/admin/chaos", json={"profile": None})

            await asyncio.sleep(interval)

    print(f"\nFinished generating {total_requests} requests.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate synthetic customer-support traffic."
    )
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--interval", type=float, default=0.2)
    args = parser.parse_args()

    asyncio.run(run_traffic(args.requests, args.interval))


if __name__ == "__main__":
    main()
