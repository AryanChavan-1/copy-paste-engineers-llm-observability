-- llm_spans: typed, indexed table for LLM call data extracted from otel_traces.
-- Populated by llm_spans_mv which fires on every INSERT into otel_traces.
-- Cost computation at query time: JOIN with model_pricing or use cost_usd (SDK-supplied).

CREATE TABLE IF NOT EXISTS llm_obs.llm_spans (
    timestamp       DateTime64(9)           CODEC(Delta, ZSTD(1)),
    trace_id        String                  CODEC(ZSTD(1)),
    span_id         String                  CODEC(ZSTD(1)),
    parent_span_id  String                  CODEC(ZSTD(1)),
    service_name    LowCardinality(String)  CODEC(ZSTD(1)),
    route           LowCardinality(String)  CODEC(ZSTD(1)),
    model           LowCardinality(String)  CODEC(ZSTD(1)),
    system          LowCardinality(String)  CODEC(ZSTD(1)),
    input_tokens    UInt32                  CODEC(ZSTD(1)),
    output_tokens   UInt32                  CODEC(ZSTD(1)),
    total_tokens    UInt32 MATERIALIZED input_tokens + output_tokens,
    latency_ms      UInt32                  CODEC(ZSTD(1)),
    cost_usd        Nullable(Float64)       CODEC(ZSTD(1)),
    prompt          String                  CODEC(ZSTD(1)),
    completion      String                  CODEC(ZSTD(1)),
    status_code     LowCardinality(String)  CODEC(ZSTD(1)),
    error_message   String                  CODEC(ZSTD(1)),
    date            Date MATERIALIZED toDate(timestamp)
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(timestamp)
ORDER BY (date, service_name, route, model, timestamp)
TTL toDate(timestamp) + INTERVAL 30 DAY
SETTINGS ttl_only_drop_parts = 1;

-- Materialized view: fires on INSERT to otel_traces, filters LLM spans only.
-- SpanAttributes is Map(LowCardinality(String), String) — all values are strings.
CREATE MATERIALIZED VIEW IF NOT EXISTS llm_obs.llm_spans_mv
TO llm_obs.llm_spans
AS
SELECT
    Timestamp                                                       AS timestamp,
    TraceId                                                         AS trace_id,
    SpanId                                                          AS span_id,
    ParentSpanId                                                    AS parent_span_id,
    ServiceName                                                     AS service_name,
    SpanAttributes['llm_obs.route']                                 AS route,
    SpanAttributes['gen_ai.request.model']                          AS model,
    SpanAttributes['gen_ai.system']                                 AS system,
    toUInt32OrZero(SpanAttributes['gen_ai.usage.input_tokens'])     AS input_tokens,
    toUInt32OrZero(SpanAttributes['gen_ai.usage.output_tokens'])    AS output_tokens,
    toUInt32OrZero(SpanAttributes['llm_obs.latency_ms'])            AS latency_ms,
    toFloat64OrNull(SpanAttributes['llm_obs.cost_usd'])             AS cost_usd,
    SpanAttributes['llm_obs.prompt']                                AS prompt,
    SpanAttributes['llm_obs.completion']                            AS completion,
    StatusCode                                                      AS status_code,
    StatusMessage                                                   AS error_message
FROM llm_obs.otel_traces
WHERE SpanName = 'llm.generate';
