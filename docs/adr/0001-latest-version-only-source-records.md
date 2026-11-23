---
status: accepted
---

# Store only the latest version of each source record

The nightly Socrata sync upserts each record by `(source, record_id)`. A revised record overwrites the stored row, and no prior versions are kept. We first planned versioned rows (a new row whenever content changed, keeping both Socrata's `:updated_at` and our sync time). We dropped that because every metric and Cube model would then need a "latest version per record" step. Forgetting it once double-counts revised records, which is the fan-out error the semantic layer exists to prevent. It also isn't needed for the prototype: the dashboard's "what changed" summary comes from daily **metric snapshots**, not record history.

## Consequences

- **Known issue:** record-level history is lost and cannot be recovered retroactively. We can't answer "when did this violation close?" or "what did this record say last week?" beyond what the source dataset itself exposes. Revisit if a test prompt needs it. Switching to versioning later only captures history from that point forward.
- Every source needs a stable, non-null `record_id`, and `(source, record_id)` is unique. OATH summonses currently have no record ID in the pipeline and need one (e.g. ticket number) before they can be synced.
- Still store `:updated_at` and the sync time on each row, for incremental fetches (`:updated_at` > last sync) and the data-as-of date shown with every number.
- No content hash is needed; the upsert overwrites unconditionally.
