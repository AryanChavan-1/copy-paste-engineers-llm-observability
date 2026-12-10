-- Versioned model pricing table.
-- Use ReplacingMergeTree so re-inserting a model+date pair updates in place.
-- Cost computation: (input_tokens * input_cost_per_1m + output_tokens * output_cost_per_1m) / 1e6

CREATE TABLE IF NOT EXISTS llm_obs.model_pricing (
    model_name          LowCardinality(String),
    input_cost_per_1m   Float64  COMMENT 'USD per 1M input tokens',
    output_cost_per_1m  Float64  COMMENT 'USD per 1M output tokens',
    effective_from      DateTime DEFAULT now()
) ENGINE = ReplacingMergeTree(effective_from)
ORDER BY (model_name, effective_from);

-- Seed data (prices as of 2024-Q4 / 2025)
INSERT INTO llm_obs.model_pricing (model_name, input_cost_per_1m, output_cost_per_1m) VALUES
    -- OpenAI
    ('gpt-4o',                      2.50,  10.00),
    ('gpt-4o-2024-11-20',           2.50,  10.00),
    ('gpt-4o-2024-08-06',           2.50,  10.00),
    ('gpt-4o-mini',                 0.15,   0.60),
    ('gpt-4o-mini-2024-07-18',      0.15,   0.60),
    ('gpt-4-turbo',                10.00,  30.00),
    ('gpt-4-turbo-2024-04-09',     10.00,  30.00),
    ('gpt-4',                      30.00,  60.00),
    ('gpt-3.5-turbo',               0.50,   1.50),
    ('gpt-3.5-turbo-0125',          0.50,   1.50),
    -- Anthropic Claude 3.x
    ('claude-3-5-sonnet-20241022',  3.00,  15.00),
    ('claude-3-5-sonnet-20240620',  3.00,  15.00),
    ('claude-3-5-haiku-20241022',   0.80,   4.00),
    ('claude-3-opus-20240229',     15.00,  75.00),
    ('claude-3-sonnet-20240229',    3.00,  15.00),
    ('claude-3-haiku-20240307',     0.25,   1.25),
    -- Anthropic Claude 4.x
    ('claude-opus-4-8',            15.00,  75.00),
    ('claude-sonnet-4-6',           3.00,  15.00),
    ('claude-haiku-4-5-20251001',   0.80,   4.00),
    -- Google Gemini
    ('gemini-1.5-pro',              3.50,  10.50),
    ('gemini-1.5-flash',            0.075,  0.30),
    ('gemini-1.0-pro',              0.50,   1.50);
