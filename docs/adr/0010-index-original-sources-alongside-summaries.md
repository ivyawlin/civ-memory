---
status: accepted
---

# Index the original sources alongside the curated summaries

The provided corpus is curated summaries of public documents, not the documents themselves. We index both. `summary` documents are the corpus files converted to PDF (slug `hpd_15`). `source` documents are the original page or PDF behind each index URL (slug `hpd_15.source`): direct PDF links are downloaded, and web pages are rendered to PDF by Gotenberg's headless Chromium. Staff need citations they can check against the original, and summaries alone can drift from what was actually said. We kept the summaries too, because many originals can't be fetched (paywalls, bot walls, and nyc.gov blocking headless browsers).

## Consequences

- Each fetch attempt is recorded in `corpus_pdf/sources/manifest.json`. Fetches with too little text are marked not ok and skipped, so the set of available sources can change between fetch runs.
- Rendered web pages include page clutter (navigation, ads) that lowers retrieval quality, and search can return the summary and the source of the same document together. Both are tracked in issue #3.
