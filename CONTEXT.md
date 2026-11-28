# Civ Memory

An assistant for NYC government staff that answers questions crossing agency boundaries, with every number and claim traced to a source. Scope is Queens, last ~3 years.

## Tracking

**Issue**:
A civic topic a staffer wants to keep following over time, such as heat complaints in Queens or the cooling-law hearing. Deliberately broad; its specifics live in the Components of its Dashboard.
_Avoid_: Topic (as a separate concept), ticket. "GitHub issue" always means the repository tracker, never this.

**Dashboard**:
A standing page that tracks one Issue, made of Components and refreshed nightly. Created from a chat, either offered by the agent or asked for by the user.
_Avoid_: Report, tracker, board

**Component**:
One item on a Dashboard, defined concretely enough to be re-run the same way every refresh. Either a Metric Component or a Prompt Component.
_Avoid_: Tile, widget, card

**Metric Component**:
A Component backed by a verified metric from the semantic layer.

**Prompt Component**:
A Component backed by a standing question the agent answers from documents at each refresh, e.g. "What new advocacy developments have there been?"

## People

**User**:
For now there is one global user: everyone who can reach the app shares the same conversations and Dashboards.
