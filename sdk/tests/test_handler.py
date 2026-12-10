"""Unit tests for LlmObsCallbackHandler.

Uses InMemorySpanExporter + SimpleSpanProcessor so no network needed.
"""

from uuid import uuid4

import pytest
from langchain_core.outputs import Generation, LLMResult
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from llm_obs import attributes as attrs
from llm_obs.handler import LlmObsCallbackHandler, _extract_model, _infer_system


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def exporter() -> InMemorySpanExporter:
    return InMemorySpanExporter()


@pytest.fixture()
def tracer(exporter: InMemorySpanExporter):  # type: ignore[no-untyped-def]
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider.get_tracer("test")


@pytest.fixture()
def handler(tracer):  # type: ignore[no-untyped-def]
    return LlmObsCallbackHandler(tracer=tracer, route="test-route")


def _llm_result(prompt_tokens: int = 10, completion_tokens: int = 20, text: str = "hello") -> LLMResult:
    return LLMResult(
        generations=[[Generation(text=text)]],
        llm_output={"token_usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens}},
    )


def _openai_serialized(model: str = "gpt-4o") -> dict:
    return {"id": ["langchain", "chat_models", "openai", "ChatOpenAI"], "kwargs": {"model_name": model}}


# ---------------------------------------------------------------------------
# LLM span tests
# ---------------------------------------------------------------------------


def test_llm_span_created(handler: LlmObsCallbackHandler, exporter: InMemorySpanExporter) -> None:
    run_id = uuid4()
    handler.on_llm_start(_openai_serialized(), ["Hello"], run_id=run_id)
    handler.on_llm_end(_llm_result(), run_id=run_id)

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    span = spans[0]
    assert span.name == "llm.generate"


def test_llm_attributes(handler: LlmObsCallbackHandler, exporter: InMemorySpanExporter) -> None:
    run_id = uuid4()
    handler.on_llm_start(_openai_serialized("gpt-4o"), ["prompt text"], run_id=run_id)
    handler.on_llm_end(_llm_result(prompt_tokens=100, completion_tokens=50), run_id=run_id)

    span = exporter.get_finished_spans()[0]
    assert span.attributes[attrs.GEN_AI_REQUEST_MODEL] == "gpt-4o"
    assert span.attributes[attrs.GEN_AI_SYSTEM] == "openai"
    assert span.attributes[attrs.GEN_AI_USAGE_INPUT_TOKENS] == 100
    assert span.attributes[attrs.GEN_AI_USAGE_OUTPUT_TOKENS] == 50
    assert span.attributes[attrs.LLM_OBS_ROUTE] == "test-route"
    assert span.attributes[attrs.LLM_OBS_PROMPT] == "prompt text"
    assert span.attributes[attrs.LLM_OBS_COMPLETION] == "hello"
    assert attrs.LLM_OBS_LATENCY_MS in span.attributes


def test_cost_computed_for_known_model(handler: LlmObsCallbackHandler, exporter: InMemorySpanExporter) -> None:
    run_id = uuid4()
    handler.on_llm_start(_openai_serialized("gpt-4o"), ["p"], run_id=run_id)
    handler.on_llm_end(_llm_result(prompt_tokens=1_000_000, completion_tokens=0), run_id=run_id)

    span = exporter.get_finished_spans()[0]
    assert span.attributes[attrs.LLM_OBS_COST_USD] == pytest.approx(2.50)


def test_cost_absent_for_unknown_model(tracer, exporter: InMemorySpanExporter) -> None:
    handler = LlmObsCallbackHandler(tracer=tracer)
    run_id = uuid4()
    handler.on_llm_start({"id": [], "kwargs": {"model_name": "mystery-model"}}, ["p"], run_id=run_id)
    handler.on_llm_end(_llm_result(), run_id=run_id)

    span = exporter.get_finished_spans()[0]
    assert attrs.LLM_OBS_COST_USD not in (span.attributes or {})


def test_redact_hides_content(tracer, exporter: InMemorySpanExporter) -> None:
    handler = LlmObsCallbackHandler(tracer=tracer, redact_content=True)
    run_id = uuid4()
    handler.on_llm_start(_openai_serialized(), ["secret"], run_id=run_id)
    handler.on_llm_end(_llm_result(text="secret answer"), run_id=run_id)

    span = exporter.get_finished_spans()[0]
    assert attrs.LLM_OBS_PROMPT not in (span.attributes or {})
    assert attrs.LLM_OBS_COMPLETION not in (span.attributes or {})


def test_error_marks_span_failed(handler: LlmObsCallbackHandler, exporter: InMemorySpanExporter) -> None:
    run_id = uuid4()
    handler.on_llm_start(_openai_serialized(), ["p"], run_id=run_id)
    handler.on_llm_error(ValueError("rate limit"), run_id=run_id)

    span = exporter.get_finished_spans()[0]
    assert span.status.status_code == StatusCode.ERROR


def test_orphan_end_is_noop(handler: LlmObsCallbackHandler, exporter: InMemorySpanExporter) -> None:
    """Calling on_llm_end with an unknown run_id must not raise."""
    handler.on_llm_end(_llm_result(), run_id=uuid4())
    assert len(exporter.get_finished_spans()) == 0


# ---------------------------------------------------------------------------
# Chain span tests
# ---------------------------------------------------------------------------


def test_chain_span_created(handler: LlmObsCallbackHandler, exporter: InMemorySpanExporter) -> None:
    run_id = uuid4()
    handler.on_chain_start({"name": "MyChain"}, {}, run_id=run_id)
    handler.on_chain_end({}, run_id=run_id)

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    assert spans[0].name == "chain.MyChain"


def test_llm_nested_inside_chain(handler: LlmObsCallbackHandler, exporter: InMemorySpanExporter) -> None:
    chain_id = uuid4()
    llm_id = uuid4()

    handler.on_chain_start({"name": "Root"}, {}, run_id=chain_id)
    handler.on_llm_start(_openai_serialized(), ["p"], run_id=llm_id, parent_run_id=chain_id)
    handler.on_llm_end(_llm_result(), run_id=llm_id)
    handler.on_chain_end({}, run_id=chain_id)

    spans = exporter.get_finished_spans()
    assert len(spans) == 2
    llm_span = next(s for s in spans if s.name == "llm.generate")
    chain_span = next(s for s in spans if s.name == "chain.Root")
    # LLM span's parent should be the chain span
    assert llm_span.parent is not None
    assert llm_span.parent.span_id == chain_span.context.span_id


# ---------------------------------------------------------------------------
# Tool span tests
# ---------------------------------------------------------------------------


def test_tool_span_created(handler: LlmObsCallbackHandler, exporter: InMemorySpanExporter) -> None:
    run_id = uuid4()
    handler.on_tool_start({"name": "search"}, "query", run_id=run_id)
    handler.on_tool_end("results", run_id=run_id)

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    assert spans[0].name == "tool.search"
    assert spans[0].attributes["tool.input"] == "query"
    assert spans[0].attributes["tool.output"] == "results"


# ---------------------------------------------------------------------------
# Helper function tests
# ---------------------------------------------------------------------------


def test_infer_system_openai() -> None:
    assert _infer_system({"id": ["langchain", "ChatOpenAI"]}) == "openai"


def test_infer_system_anthropic() -> None:
    assert _infer_system({"id": ["langchain", "ChatAnthropic"]}) == "anthropic"


def test_infer_system_unknown() -> None:
    assert _infer_system({"id": []}) == "unknown"


def test_extract_model_from_invocation_params() -> None:
    model = _extract_model({}, {"invocation_params": {"model_name": "gpt-4o"}})
    assert model == "gpt-4o"


def test_extract_model_fallback_unknown() -> None:
    assert _extract_model({}, {}) == "unknown"
