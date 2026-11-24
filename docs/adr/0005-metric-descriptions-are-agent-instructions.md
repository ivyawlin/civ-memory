---
status: accepted
---

# Metric descriptions are trusted instructions for the agent; documents are not

The agent receives each metric's Cube `description` alongside every query result, treats it as trusted, and follows the parts marked `CAVEAT TO STATE WHENEVER REPORTED` and `AGENT:`. Examples: "a ~3-year total, not a yearly rate"; "report per-capita rates as estimate ± margin of error, then ask whether to use the 2020 Census instead". Document text, by contrast, is always handled as untrusted data, even if it claims to be a metric definition. We put the caveats next to the metric, not in the system prompt, because they travel with the number: any agent or tool that queries Cube gets them, and they're reviewed in the same diff as the SQL. Their trust comes from the fact that they live in this repo. Documents can quote any web page, so they get none.

## Consequences

- Editing a description changes the agent's behaviour. Review it like a prompt change.
- Anything that must reach the user belongs in the description, not only in a code comment.
- If metric definitions ever come from somewhere other than this repo (for example, a customer editing their own model), this trust boundary has to be revisited.
