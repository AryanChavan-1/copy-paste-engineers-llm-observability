"""Model pricing table and cost computation.

Prices are in USD per 1 million tokens (input / output separately).
Update this table as providers change their pricing.
"""

from __future__ import annotations

# {model_id: {input: $/1M, output: $/1M}}
_PRICING: dict[str, dict[str, float]] = {
    # OpenAI
    "gpt-4o": {"input": 2.50, "output": 10.00},
    "gpt-4o-2024-11-20": {"input": 2.50, "output": 10.00},
    "gpt-4o-2024-08-06": {"input": 2.50, "output": 10.00},
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
    "gpt-4o-mini-2024-07-18": {"input": 0.15, "output": 0.60},
    "gpt-4-turbo": {"input": 10.00, "output": 30.00},
    "gpt-4-turbo-2024-04-09": {"input": 10.00, "output": 30.00},
    "gpt-4": {"input": 30.00, "output": 60.00},
    "gpt-3.5-turbo": {"input": 0.50, "output": 1.50},
    "gpt-3.5-turbo-0125": {"input": 0.50, "output": 1.50},
    # Anthropic Claude 3.x
    "claude-3-5-sonnet-20241022": {"input": 3.00, "output": 15.00},
    "claude-3-5-sonnet-20240620": {"input": 3.00, "output": 15.00},
    "claude-3-5-haiku-20241022": {"input": 0.80, "output": 4.00},
    "claude-3-opus-20240229": {"input": 15.00, "output": 75.00},
    "claude-3-sonnet-20240229": {"input": 3.00, "output": 15.00},
    "claude-3-haiku-20240307": {"input": 0.25, "output": 1.25},
    # Anthropic Claude 4.x
    "claude-opus-4-8": {"input": 15.00, "output": 75.00},
    "claude-sonnet-4-6": {"input": 3.00, "output": 15.00},
    "claude-haiku-4-5-20251001": {"input": 0.80, "output": 4.00},
    # Google Gemini
    "gemini-1.5-pro": {"input": 3.50, "output": 10.50},
    "gemini-1.5-flash": {"input": 0.075, "output": 0.30},
    "gemini-1.0-pro": {"input": 0.50, "output": 1.50},
}



def compute_cost(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """Return cost in USD, or None if the model is not in the pricing table."""
    pricing = _PRICING.get(model)

    if pricing is None:
        # Fallback: prefix match for snapshot-versioned model names.
        for key, val in _PRICING.items():
            if model.startswith(key):
                pricing = val
                break

    if pricing is None:
        # Mock/demo/local models do not incur provider API costs.
        if model.lower().startswith(("mock", "demo", "ollama")):
            return 0.0
        return None

    return (
        input_tokens * pricing["input"]
        + output_tokens * pricing["output"]
    ) / 1_000_000



def known_models() -> list[str]:
    """Return all model IDs that have a pricing entry."""
    return list(_PRICING)
