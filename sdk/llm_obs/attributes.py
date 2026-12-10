"""OTel span attribute name constants.

GenAI semantic conventions (spec: opentelemetry.io/docs/specs/semconv/gen-ai/)
plus custom llm_obs.* attributes for cost and retrieved context.
"""

# --- GenAI semantic conventions ---
GEN_AI_SYSTEM = "gen_ai.system"
GEN_AI_REQUEST_MODEL = "gen_ai.request.model"
GEN_AI_REQUEST_MAX_TOKENS = "gen_ai.request.max_tokens"
GEN_AI_REQUEST_TEMPERATURE = "gen_ai.request.temperature"
GEN_AI_RESPONSE_MODEL = "gen_ai.response.model"
GEN_AI_USAGE_INPUT_TOKENS = "gen_ai.usage.input_tokens"
GEN_AI_USAGE_OUTPUT_TOKENS = "gen_ai.usage.output_tokens"

# --- Custom llm_obs attributes ---
LLM_OBS_COST_USD = "llm_obs.cost_usd"
LLM_OBS_ROUTE = "llm_obs.route"
LLM_OBS_PROMPT = "llm_obs.prompt"
LLM_OBS_COMPLETION = "llm_obs.completion"
LLM_OBS_RETRIEVED_CONTEXT = "llm_obs.retrieved_context"
LLM_OBS_LATENCY_MS = "llm_obs.latency_ms"
