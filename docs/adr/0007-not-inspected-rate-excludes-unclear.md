---
status: accepted
---

# The "not inspected" rate excludes complaints whose outcome is unclear

311 heat complaints are put into outcomes (inspected, no access, closed without inspection, duplicate, still open, unclear, other) by matching HPD's standard closing messages. `not_inspected_pct` = (no access + closed without inspection) / decided complaints. The denominator leaves out duplicates, open complaints and the roughly 10% whose message is unclear. Counting unclear complaints as inspected or as not inspected would both be guesses that skew the rate. Leaving them out keeps the rate honest about what we can tell from the data. The cost is a smaller denominator, so the metric description makes the agent mention the exclusion and report `unclear_count`.

## Consequences

- The order of the classification rules matters: duplicate messages also mention inspections, so "duplicate" is checked first. The cases are tested in `tests/test_cube_sql.py`.
- The rate depends on HPD's closing messages staying the same. A change in their wording would silently move complaints into "unclear" or "other".
