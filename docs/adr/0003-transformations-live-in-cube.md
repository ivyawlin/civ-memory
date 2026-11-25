---
status: accepted
---

# Transformations live in the Cube model, not in the sync

Source tables (`src_*`) store values exactly as each agency publishes them, and all cleaning, normalization and joining happens in Cube dimension and measure SQL. Example: community district comes as `'01 QUEENS'` from 311 and `'1'` (plus junk like `'81'`) from HPD, and each cube converts it to the PLUTO code `401`–`414`. In production, Civ Memory will sit on a customer's existing, read-only data warehouse, where we can't rewrite their tables. Keeping our logic in the semantic layer means the same model can point at their warehouse instead of our copy. We considered normalizing during sync (simpler SQL, faster queries, easier to test in Python) and rejected it because that logic would not carry over to a warehouse we don't control.

## Consequences

- The normalization SQL lives in YAML, so `tests/test_cube_sql.py` pulls it out of the model files and runs it against Postgres.
- Every read goes through Cube, so the agent, the UI and future dashboards share one set of definitions.
- Some deliberate hardcoding remains: the `community_districts` hub is seeded with Queens only, and HPD's district expression assumes borough 4.
