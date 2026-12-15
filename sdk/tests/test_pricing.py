import pytest
from llm_obs.pricing import compute_cost, known_models


def test_known_models_nonempty() -> None:
    assert len(known_models()) > 0


def test_gpt4o_cost() -> None:
    # 1M input @ $2.50 + 1M output @ $10.00 = $12.50
    cost = compute_cost("gpt-4o", 1_000_000, 1_000_000)
    assert cost == pytest.approx(12.50)


def test_only_input_tokens() -> None:
    cost = compute_cost("gpt-4o", 1_000_000, 0)
    assert cost == pytest.approx(2.50)


def test_zero_tokens() -> None:
    assert compute_cost("gpt-4o", 0, 0) == pytest.approx(0.0)


def test_unknown_model_returns_none() -> None:
    assert compute_cost("some-model-that-doesnt-exist", 100, 100) is None


def test_prefix_fallback() -> None:
    # gpt-4o-2099-xx doesn't exist exactly but should fall back to gpt-4o pricing
    cost = compute_cost("gpt-4o-2099-xx", 1_000_000, 0)
    assert cost == pytest.approx(2.50)


def test_mini_cheaper_than_full() -> None:
    full = compute_cost("gpt-4o", 100_000, 100_000)
    mini = compute_cost("gpt-4o-mini", 100_000, 100_000)
    assert full is not None and mini is not None
    assert mini < full

def test_mock_demo_and_ollama_models_have_zero_cost() -> None:
    assert compute_cost("mock-model", 1000, 1000) == 0.0
    assert compute_cost("demo-model", 1000, 1000) == 0.0
    assert compute_cost("ollama/llama3", 1000, 1000) == 0.0

def test_unknown_model_still_returns_none() -> None:
    assert compute_cost("unknown-provider-model", 100, 100) is None