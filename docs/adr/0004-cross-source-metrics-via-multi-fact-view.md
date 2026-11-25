---
status: accepted
---

# Compare sources through a Cube multi-fact view

Metrics that combine sources (311 complaints vs. HPD violations vs. housing units vs. population, by community district) are served only through the `district_comparison` view. That view uses Cube's multi-fact planner (Tesseract, Cube ≥ v1.7): every fact cube declares `many_to_one` to the `community_districts` hub, and each source is aggregated in its own subquery before the results are joined on district. This costs O(N+M) rows. An ordinary query across two fact cubes joins row to row first and then deduplicates with `count(distinct)`. That gives correct counts, but we measured that it builds a fan-out of billions of intermediate rows.

## Consequences

- Cube must stay at v1.7 or later (pinned in `docker-compose.yml`).
- Multi-fact queries can only group or filter by shared dimensions. You can't apply a fact-specific filter (such as a 311 date range) in the view, so every cross-source count and rate covers the full synced window (about 3 years). Rates are therefore **totals over the window, not yearly rates**, and their descriptions tell the agent to say so. Date-filtered counts come from the individual fact cubes.
- Cross-source ratios are view measures with `multi_stage: true`. Before trusting a new multi-table metric, check the SQL it generates at `/cubejs-api/v1/sql`.
