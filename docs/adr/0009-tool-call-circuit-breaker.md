---
status: accepted
---

# Use a 50-tool-call circuit breaker instead of a tight per-question cap

The original brief capped the agent at about 6 tool calls per question. Instead, `MAX_TOOL_CALLS = 50` acts only as a circuit breaker against runaway loops: when it trips, the model must answer with what it has, and a `circuit_breaker` row is written to `tool_calls`. We didn't know how many calls a good cross-agency answer needs, and a tight cap would cut answers short without anyone noticing. Every tool call is logged, so the real budget can be set later from data.

## Consequences

- Cost per question isn't bounded by a cap. Watch `llm_calls` and `tool_calls` and lower the limit once the distribution is known.
