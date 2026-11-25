"""Claude reference price table, applied to every model call (even free models)
so cost-per-question is comparable across runs. USD per million tokens.
Source: Anthropic pricing as of 2026-11 (claude-api skill model table).
"""
REFERENCE_MODEL = "claude-haiku-5-5"

# (input, output) per 1M tokens. Haiku 5.5 is tiered on prompt size.
PRICES = {
    "claude-haiku-5-5": {"le_100k": (0.10, 0.50), "gt_100k": (0.50, 2.50)},
    "claude-sonnet-5-5": {"all": (2.00, 10.00)},
}


def claude_equiv_cost(input_tokens: int, output_tokens: int, model: str = REFERENCE_MODEL) -> float:
    tiers = PRICES[model]
    if "all" in tiers:
        rate_in, rate_out = tiers["all"]
    else:
        rate_in, rate_out = tiers["le_100k" if input_tokens <= 100_000 else "gt_100k"]
    return (input_tokens * rate_in + output_tokens * rate_out) / 1_000_000
