"""OpenTelemetry setup, PII redaction, bounded-cardinality metrics, and correlated logging.

Uses only locked workspace dependencies (opentelemetry-api/sdk + OTLP gRPC exporters).
Zero unbounded labels (never user_id, session_id, prompt, question, email, phone, pan, trace_id).
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import re
import time
from typing import Any

from opentelemetry import context as otel_context
from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.grpc.log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.logs import LogRecord, SeverityNumber, set_logger_provider
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

# ---------------------------------------------------------------------------
# PII Redaction Patterns (Defense-in-depth: app-side + OTel Collector)
# ---------------------------------------------------------------------------

_API_KEY_RE = re.compile(r"sk-[A-Za-z0-9_-]{16,}")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
_PHONE_RE = re.compile(
    r"(\+91[-\s]?[6-9][0-9]{9}"
    r"|(\+[0-9]{1,3}[-.\s]?)?\(?[0-9]{3}\)?[-.\s][0-9]{3}[-.\s][0-9]{4}"
    r"|\b[6-9][0-9]{9}\b)"
)

USD_TO_INR_RATE = float(os.getenv("USD_TO_INR_RATE", "84.0"))

# Realistic offline pricing for mock mode so USD/INR dashboards reflect v1 vs v2 burn
_DEFAULT_MOCK_MODEL = "gpt-4o-mini"


def redact_pii(text: str) -> tuple[str, list[str]]:
    """Redact API keys, emails, Indian PAN IDs, and phone numbers.

    Returns (redacted_text, list_of_redacted_pii_types).
    """
    if not text:
        return text, []

    found: list[str] = []
    out = text

    if _API_KEY_RE.search(out):
        found.append("api_key")
        out = _API_KEY_RE.sub("[REDACTED_API_KEY]", out)

    if _EMAIL_RE.search(out):
        found.append("email")
        out = _EMAIL_RE.sub("[REDACTED_EMAIL]", out)

    if _PAN_RE.search(out):
        found.append("pan")
        out = _PAN_RE.sub("[REDACTED_PAN]", out)

    if _PHONE_RE.search(out):
        found.append("phone")
        out = _PHONE_RE.sub("[REDACTED_PHONE]", out)

    return out, found


def safe_preview(text: str, max_len: int = 160) -> tuple[str, list[str]]:
    redacted, found = redact_pii(text)
    if len(redacted) > max_len:
        return redacted[:max_len] + "...", found
    return redacted, found


def estimate_cost_usd_inr(
    model: str,
    input_tokens: int,
    output_tokens: int,
) -> tuple[float, float]:
    """Compute estimated USD and INR inference cost.

    In mock mode, prices tokens using gpt-4o-mini rates ($0.15/1M in, $0.60/1M out)
    so FinOps panels and v1 vs v2 regressions display meaningful burn rates.
    """
    from llm_obs.pricing import compute_cost

    cost_model = _DEFAULT_MOCK_MODEL if model.lower() in {"mock", "demo"} else model
    usd = compute_cost(cost_model, input_tokens, output_tokens)
    if usd is None or usd == 0.0:
        usd = (input_tokens * 0.15 + output_tokens * 0.60) / 1_000_000
    inr = usd * USD_TO_INR_RATE
    return usd, inr


# ---------------------------------------------------------------------------
# OTel SDK Logging Bridge (Python logging -> OTLP with active TraceID)
# ---------------------------------------------------------------------------


class OTelTraceLogHandler(logging.Handler):
    """Forwards Python log records to OpenTelemetry LoggerProvider with trace context."""

    _SEVERITY_MAP = {
        logging.DEBUG: SeverityNumber.DEBUG,
        logging.INFO: SeverityNumber.INFO,
        logging.WARNING: SeverityNumber.WARN,
        logging.ERROR: SeverityNumber.ERROR,
        logging.CRITICAL: SeverityNumber.FATAL,
    }

    def __init__(self, provider: LoggerProvider, logger_name: str = "customer-support-demo"):
        super().__init__(level=logging.INFO)
        self._otel_logger = provider.get_logger(logger_name)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._otel_logger.emit(
                LogRecord(
                    timestamp=int(record.created * 1_000_000_000),
                    observed_timestamp=time.time_ns(),
                    context=otel_context.get_current(),
                    severity_text=record.levelname,
                    severity_number=self._SEVERITY_MAP.get(record.levelno, SeverityNumber.INFO),
                    body=self.format(record),
                    attributes={"logger.name": record.name},
                )
            )
        except Exception:
            self.handleError(record)


# ---------------------------------------------------------------------------
# Global Providers & Bounded-Cardinality Instruments (initialized once)
# ---------------------------------------------------------------------------

_INITIALIZED = False
_tracer_provider: TracerProvider | None = None
_meter_provider: MeterProvider | None = None
_logger_provider: LoggerProvider | None = None

audit_logger = logging.getLogger("customer_support.audit")
audit_logger.setLevel(logging.INFO)
audit_logger.propagate = False


class MetricsBundle:
    """Strictly bounded-cardinality metrics for Track 4."""

    def __init__(self, meter: metrics.Meter) -> None:
        # HTTP RED (with automatic OTel Exemplars when recorded inside active span)
        self.http_request_duration = meter.create_histogram(
            name="http.server.request.duration",
            description="HTTP request duration in seconds",
            unit="s",
        )
        # LLM TTFT & Latency
        self.ttft_seconds = meter.create_histogram(
            name="gen_ai.client.ttft.seconds",
            description="Time to first token in seconds",
            unit="s",
        )
        # Token usage (unit=1 so Prometheus emits *_total cleanly)
        self.token_usage = meter.create_counter(
            name="gen_ai.client.token.usage",
            description="LLM tokens consumed by token type, model, and prompt_version",
            unit="1",
        )
        # Cost USD & INR (unit=1 so Prometheus avoids appending _USD / _INR)
        self.cost_usd = meter.create_counter(
            name="gen_ai.client.cost.usd",
            description="Estimated LLM inference cost in USD",
            unit="1",
        )
        self.cost_inr = meter.create_counter(
            name="gen_ai.client.cost.inr",
            description="Estimated LLM inference cost in INR",
            unit="1",
        )
        # RAG retrieval metrics
        self.rag_duration = meter.create_histogram(
            name="rag.retrieval.duration",
            description="RAG document retrieval duration in seconds",
            unit="s",
        )
        self.rag_docs_retrieved = meter.create_histogram(
            name="rag.documents.retrieved",
            description="Number of documents retrieved per RAG call",
            unit="1",
        )
        # MCP tool execution & retry loop tracking
        self.mcp_tool_calls = meter.create_counter(
            name="mcp.tool.calls",
            description="Total outbound MCP tool calls",
            unit="1",
        )
        self.mcp_tool_retries = meter.create_counter(
            name="mcp.tool.retries",
            description="Extra retry calls caused by MCP retry loops",
            unit="1",
        )
        self.mcp_tool_duration = meter.create_histogram(
            name="mcp.tool.duration",
            description="Outbound MCP tool call latency in seconds",
            unit="s",
        )
        # Silent quality failures & PII hygiene
        self.quality_failures = meter.create_counter(
            name="gen_ai.quality.failure.total",
            description="Silent AI quality failures and regressions returned under HTTP 200",
            unit="1",
        )
        self.pii_redactions = meter.create_counter(
            name="llm.pii.redactions.total",
            description="Count of PII items redacted before telemetry export",
            unit="1",
        )


_metrics_bundle: MetricsBundle | None = None


def get_metrics() -> MetricsBundle:
    global _metrics_bundle
    if _metrics_bundle is None:
        _metrics_bundle = MetricsBundle(metrics.get_meter("customer-support-demo"))
    return _metrics_bundle


def _shutdown_all() -> None:
    for provider in (_tracer_provider, _meter_provider, _logger_provider):
        if provider is None:
            continue
        try:
            provider.force_flush(timeout_millis=2000)
        except Exception:
            pass
        try:
            provider.shutdown()
        except Exception:
            pass


def init_telemetry(service_name: str, otlp_endpoint: str) -> trace.Tracer:
    """Idempotently initialize OTel Traces, Metrics (with exemplars), and Correlated Logs."""
    global _INITIALIZED, _tracer_provider, _meter_provider, _logger_provider, _metrics_bundle

    if _INITIALIZED:
        return trace.get_tracer(service_name)

    resource = Resource.create(
        {
            SERVICE_NAME: service_name,
            "deployment.environment": os.getenv("DEPLOYMENT_ENV", "hackathon"),
            "team.name": "copy-paste-engineers",
        }
    )

    # Traces (gRPC -> otel-lgtm:4317)
    tp = TracerProvider(resource=resource)
    tp.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(endpoint=otlp_endpoint, insecure=True),
            schedule_delay_millis=500,
        )
    )
    trace.set_tracer_provider(tp)
    _tracer_provider = tp

    # Metrics (1s export for crisp live hackathon dashboards)
    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=otlp_endpoint, insecure=True),
        export_interval_millis=1000,
    )
    mp = MeterProvider(resource=resource, metric_readers=[reader])
    metrics.set_meter_provider(mp)
    _meter_provider = mp
    _metrics_bundle = MetricsBundle(metrics.get_meter(service_name))

    # Logs (trace-correlated JSON -> Loki via Collector)
    lp = LoggerProvider(resource=resource)
    lp.add_log_record_processor(
        BatchLogRecordProcessor(
            OTLPLogExporter(endpoint=otlp_endpoint, insecure=True),
            schedule_delay_millis=500,
        )
    )
    set_logger_provider(lp)
    _logger_provider = lp

    if not any(isinstance(h, OTelTraceLogHandler) for h in audit_logger.handlers):
        audit_logger.addHandler(OTelTraceLogHandler(lp, logger_name=service_name))

    atexit.register(_shutdown_all)
    _INITIALIZED = True
    return trace.get_tracer(service_name)


def emit_audit_log(event: str, level: int = logging.INFO, **fields: Any) -> str:
    """Emit a PII-scrubbed structured JSON audit log carrying the active trace_id."""
    span = trace.get_current_span()
    ctx = span.get_span_context() if span else None
    trace_id = format(ctx.trace_id, "032x") if ctx and ctx.trace_id else ""
    span_id = format(ctx.span_id, "016x") if ctx and ctx.span_id else ""

    safe_fields: dict[str, Any] = {}
    for k, v in fields.items():
        if isinstance(v, str):
            redacted, _ = redact_pii(v)
            safe_fields[k] = redacted
        else:
            safe_fields[k] = v

    payload: dict[str, Any] = {
        "event": event,
        "trace_id": trace_id,
        "traceID": trace_id,
        "span_id": span_id,
        "team": "copy-paste-engineers",
        **safe_fields,
    }
    audit_logger.log(level, json.dumps(payload))
    return trace_id
