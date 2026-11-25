---
status: accepted
---

# Call models through OpenRouter so the model can be chosen by evaluation

The agent talks to OpenRouter through the OpenAI-compatible client. The model is set by `CIV_MODEL`, which is required and has no default. Claude Haiku is the current choice, a placeholder until we compare models on answer quality and cost and pick the best cheap one. OpenRouter gives us one key and one client for every candidate model, so trying a model is a config change, not a code change. Having no default means nothing can quietly start spending money on a model nobody chose.

Every call is logged to `llm_calls` with two costs:
- `provider_cost_usd`: what OpenRouter actually charged. **Use this to compare models.**
- `claude_equiv_cost_usd`: the same tokens priced at Claude Haiku rates. This tracks spending against the project budget (about $20 total, ≤ $0.143 per question) on a fixed scale, and it's how cheaper models are made comparable with Claude during testing. It hides price differences between models, so don't use it to choose one.

## Consequences

- Features specific to the Anthropic API (prompt-caching controls, native tool runner) aren't used. If evaluation settles on a Claude model, moving to the Anthropic SDK would mean rewriting the agent loop.
- Tool-calling behaviour varies between models behind the same API. A model comparison has to check citation and caveat compliance, not just cost.
- Pricing tiers live in `civ/pricing.py` and must be updated when Claude's prices change.
