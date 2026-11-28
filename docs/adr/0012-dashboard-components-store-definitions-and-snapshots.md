---
status: accepted
---

# Dashboard Components store their definition and nightly snapshots; the agent doesn't re-read the Issue each night

A dashboard tracks an Issue, which is deliberately a broad topic (see `CONTEXT.md`). The nightly refresh doesn't re-interpret that topic. Each Component stores a concrete definition that the agent writes once, when the dashboard is built: a Metric Component stores `query_metrics` arguments with a relative window (`window_days`), and a Prompt Component stores a standing question plus an optional window, which the runner enforces on document search. Each refresh re-runs those definitions and saves a snapshot. We considered storing only the topic and having the agent decide what to show each night. We rejected that because two nights' results would then measure different things, so "what changed" would report changes in interpretation as changes in the world. It would also spend a full agent run per dashboard per night and couldn't be tested.

## Consequences

- "What changed" is a comparison of two stored snapshots, which is what ADR 0001 assumed when it chose not to keep record history.
- The time window of a Prompt Component is a stored field, not prompt text, so the model can't widen it. Document search filters on published date, falling back to upload date, because re-ingesting a document resets its upload date.
- A dashboard won't adapt by itself as the Issue evolves. Changing what it shows means editing its Components, and editing by chat is a separate GitHub issue.
- A refresh that fails is stored as a failed snapshot, and the last good snapshot stays visible. A missed night isn't caught up: the next run just takes a fresh snapshot.
