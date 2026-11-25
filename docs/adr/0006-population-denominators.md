---
status: accepted
---

# Per-capita rates default to ACS 5-year estimates, with margins of error; the 2020 Census is kept as an alternative

Per-capita rates use American Community Survey 5-year population estimates by default, because they're more recent than the 2020 Decennial Census. The rate is always reported with its 90% margin of error. The 2020 count is loaded too, as `*_2020` measures. It's exact but older, and after showing an ACS rate the agent asks the user whether they'd rather use the 2020 count instead, or both. Community districts aren't a Census geography, so tract populations are added up to Community District Tabulation Areas (CDTAs) using NYC Planning's tract lookup. We measured the error: 0.59% of Queens residential units fall in a tract assigned to a different district (worst case CD 8, at 2.45%). We accepted that rather than build our own tract-to-district apportionment.

## Consequences

- District margin of error = √(Σ tract MOE²) (the Census Bureau's approximation for sums). Rate margin of error = rate × population MOE / population, treating complaint counts as exact.
- When the next ACS release comes out, bump `CIV_ACS5_DATASET` and re-run `civ.census`.
- Per-housing-unit rates use PLUTO residential units and need no margin of error.
