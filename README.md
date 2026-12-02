# Civ Memory

**Cornell Tech Product Studio | Team 718**

Civ Memory answers questions that cross NYC agency boundaries, such as housing (HPD), 311, and City Council documents, and cites a source for every claim. Each number carries its metric definition and a data-as-of date. Each passage links to the page of the document it came from.

The prototype covers **Queens, last ~3 years**, and runs on real public data.

> Example: *"How do heat complaints by community district compare with HPD heat violations, and what do the documents say about it?"*

## How it works

```
NYC Open Data ── civ/sync.py ──▶ Postgres src_* tables ◀── Cube semantic layer (cube/model/*.yml)
Census API ───── civ/census.py ─┘                                     ▲
                                                                      │ metric queries
corpus .docx ── Gotenberg ──▶ PDFs ── civ/ingest.py ──▶ chunks + pgvector ◀── search
                                                                      │
                                     web/index.html ◀── civ/api.py ◀── civ/agent.py (tool-calling LLM)
```

- **Source tables (`src_*`)** keep each dataset's records exactly as the agency publishes them. They stand in for the tables in a customer's own database ([ADR 0003](docs/adr/0003-transformations-live-in-cube.md)).
- **Cube** defines every metric and does all cleaning and joining, e.g. normalizing community district and BBL formats across agencies. The agent picks metrics by name, and Cube writes the SQL. The agent never writes SQL itself. Cross-agency comparisons go through the `district_comparison` view ([ADR 0004](docs/adr/0004-cross-source-metrics-via-multi-fact-view.md)).
- **Documents** are PDFs, split into chunks that record character offsets into each page, so the UI can highlight the cited passage ([ADR 0002](docs/adr/0002-pdf-only-documents.md)). Embeddings are local (`BAAI/bge-small-en-v1.5`, 384 dimensions), so no embedding API key is needed.
- **The agent** (`civ/agent.py`) calls a model through OpenRouter with three tools: `query_metrics`, `list_metrics`, and `search_documents`. Every model call and tool call is logged with its cost ([ADR 0008](docs/adr/0008-openrouter-with-claude-equivalent-costing.md)).
- **Conversations** are saved in Postgres and listed in the UI's sidebar ([ADR 0011](docs/adr/0011-conversations-persisted-server-side.md)). There is no login yet, so everyone with access sees every conversation.

## Data

| Source | Dataset | Table | Status |
|---|---|---|---|
| 311 complaints: heat/hot water, DSNY sanitation and organics, DOB scaffold and construction | `erm2-nwe9` | `src_311` | synced |
| HPD housing violations | `wvxf-dwi5` | `src_hpd_violations` | synced |
| PLUTO tax lots | `64uk-42ks` | `src_pluto` | synced |
| Census tract population (ACS 5-year, 2020) | Census API | `src_census_tract_pop` | synced |
| Tract → community district lookup | NYC Planning | `src_tract_cdta` | synced |
| OATH summonses issued by DSNY units | `jz4z-kudi` | `src_oath_hearings` | synced; cube `dsny_summonses` |
| DOB sidewalk shed permits (DOB NOW and legacy BIS, all years) | `rbx6-tga4`, `ipu4-2q9a` | `src_dob_now_permits`, `src_dob_bis_permits` | synced; cube `sidewalk_sheds` |
| HPD building registrations and their contacts (owners, agents) | `tesw-yqqr`, `feu5-w2e2` | `src_hpd_registrations`, `src_hpd_registration_contacts` | synced; owners in `building_profiles` |
| Document corpus (96 curated summaries + original sources) | local, not in git | `documents`, `chunks` | ingested |

Cross-agency building questions ("buildings with a 2-year shed and open HPD violations", "are DSNY composting fines hitting the same landlords?") go through the `building_profiles` cube: one row per Queens tax lot with each agency's totals and the HPD-registered owner. Records from different agencies are linked by **community district** (for comparisons) and **BBL**, the borough-block-lot parcel ID (for building lookups).

## Setup

Requires [uv](https://docs.astral.sh/uv/) and Docker. Always run Python through `uv run`.

```bash
uv sync                      # install dependencies
cp .env.example .env         # then fill in keys (see below)
docker compose up -d         # Cube (4000), Gotenberg (3001), local Postgres for tests (5433)
```

The shared database is **Neon** (project `civ-memory`, branch `production`), and it's already loaded with the synced data and the documents. To use it, sign in with `neon login` and run `neon connection-string --project-id soft-hat-51863543 --branch production`. Put the result in `DATABASE_URL`, and copy its parts into `CUBE_DB_*` (see `.env.example`). Without these settings, both the app and Cube use the local Docker Postgres. A local database starts empty, so you'd run **Load data** below yourself.

Key settings in `.env`:

| Variable | Used for |
|---|---|
| `DATABASE_URL` | The app database: the shared Neon database, or local Docker Postgres |
| `CUBE_DB_*` | Cube's database. Must match `DATABASE_URL`; `CUBE_DB_SSL=true` for Neon |
| `TEST_DATABASE_URL` | Tests only. Must be a local database; the suite refuses to run otherwise |
| `OPENROUTER_API_KEY`, `CIV_MODEL` | The agent's model. `CIV_MODEL` has no default, so nothing spends money unless you choose a model |
| `SOCRATA_APP_TOKEN` | Optional; avoids NYC Open Data rate limits |
| `CENSUS_API_KEY` | Population, for per-capita rates |

The schema is in `db/init/` (`001_core.sql`, `002_dashboards.sql`). Docker applies it automatically when its volume is empty. Apply it by hand to any other database. Schema migrations are tracked in issue #6.

## Load data

```bash
uv run python -m civ.sync              # every dataset in civ/sync.py; first run backfills ~3 years (slow)
uv run python -m civ.census            # Census population
uv run python -m civ.ingest convert    # corpus .docx → PDF
uv run python -m civ.ingest fetch-sources
uv run python -m civ.ingest load       # PDFs → chunks + embeddings
```

The document corpus isn't in git. Put `Civ Memory – Queens Corpus (Nov 2026)/` in the repo root, or set `CIV_CORPUS_DIR`. On Neon, search and citations work without it. Opening a cited PDF still reads `corpus_pdf/` from your own disk, so run `civ.ingest convert` and `fetch-sources` locally if you want those links to work.

The Neon project is on a paid plan (upgraded from the free plan's 1 GB in late Nov 2026; the data is about 1 GB), and its compute sleeps after 5 idle minutes. Don't point anything that polls continuously at it, such as a health check or a CI job.

## Run

```bash
uv run uvicorn civ.api:app --reload --port 8000    # UI and API at http://localhost:8000
```

The Cube playground at http://localhost:4000 lets you browse every metric and the SQL Cube generates for it.

## Dashboards

When a question is about an ongoing issue, the agent offers to build a dashboard for it. Clicking the button turns the conversation into components: verified metrics (charted), standing questions answered from recent documents, and a list of key players to contact. Each dashboard has its own URL (`/d/<id>`) and is listed in the sidebar.

**Draft memo** turns a dashboard's latest successful snapshots into an editable, cited memo. It includes the dashboard's metric charts and can be printed or saved as PDF from the browser. When the available evidence leaves a gap, the draft may suggest a candidate data source; suggestions are not connected until the team adds and reviews that source. The memo draft is not saved to the database, so copy or print it before leaving the page.

When a chat answer uses verified metrics, the answer also displays a matching chart: a line chart for trends over time, a bar chart for one measure by one category, a number for a single total, or a table when a chart would be ambiguous.

Refresh every dashboard once a night with cron (`crontab -e`). Run the sync first so the metrics are current:

```cron
0 3 * * * cd /path/to/civ-memory && uv run python -m civ.sync && uv run python -m civ.dashboards refresh >> dashboards.log 2>&1
```

Each refresh saves a snapshot per component. A failed refresh is shown on its card next to the last good result. The tables are in `db/init/002_dashboards.sql`. Apply that file by hand to an existing database: it doesn't run automatically when the Docker volume already exists, and it never runs on Neon.

## Deploying to Vercel

Vercel runs the FastAPI app (`civ.api:app`, set in `pyproject.toml` under `[tool.vercel]`). Everything else lives elsewhere: the data is in Neon, **Cube has to be hosted somewhere Vercel can reach**, and the nightly sync and dashboard refresh run from cron on the machine that hosts Cube, not on Vercel.

Before deploying document review changes to an existing database, apply
`db/migrations/003_document_review.sql`. Existing documents are marked `legacy`
and remain searchable; this does not imply they have been reviewed. New uploads
are `pending` and excluded from search until an authorized reviewer approves them.
Apply `db/migrations/004_browser_ownership.sql` before deploying the browser-ownership
changes. A pending upload is also searchable by the browser that uploaded it;
other browsers cannot list or fetch it (reviewers can inspect pending documents).
Browser ownership is a cookie, not a user identity: clearing browser data or using
a different browser loses access, and people sharing a browser share access. New
conversations are private to their originating browser, while legacy conversations
remain shared. Apply `db/migrations/005_private_dashboards.sql` before deploying
the dashboard changes. Dashboards created from browser-private conversations are also browser-private.
Existing shared dashboards remain shared. Browser-private dashboards may use the
same browser's pending documents, including during scheduled refreshes.
Reviewer access uses GitHub OAuth and an allowlist of GitHub numeric user IDs.
Configure `REVIEW_GITHUB_CLIENT_ID`, `REVIEW_GITHUB_CLIENT_SECRET`,
`REVIEW_SESSION_SECRET` (at least 32 random characters), `REVIEW_CALLBACK_URL`
(the exact HTTPS URL ending `/auth/github/callback`), and
`REVIEW_GITHUB_USER_IDS` (comma-separated numeric GitHub user IDs). Never commit
their values. GitHub OAuth apps accept one callback URL; configure a separate OAuth
app and corresponding variables for each deployment environment. The sign-in must
start and finish on the hostname in that environment's callback URL. Set Preview
to a stable branch hostname, not a unique per-deployment hostname. Restrict
access to the preview using deployment protection.

For document uploads, connect a **private Vercel Blob** store to the project. The
Blob SDK uses the project's Blob credentials; do not commit credentials. The
Documents page accepts text-based PDFs up to 4 MB, stores each with a unique
identifier, and synchronously extracts and embeds its pages before confirming
success. Uploads therefore require the same embedding model to load successfully
as document search does, and may exceed the function timeout for long files.
Files already in the database keep their old local paths and need to be migrated
separately before their PDF links work on Vercel. An uploading browser can delete its own uploaded PDFs; the associated document, page, and chunk records are removed as well.

Set these in the Vercel project (Settings → Environment Variables). Never commit their values:

| Variable | Value |
|---|---|
| `DATABASE_URL` | The Neon `production` connection string (direct, not pooled; see `.env.example`) |
| `CUBE_URL` | The public HTTPS URL of the hosted Cube. **Not** `localhost`, and not a tailnet-only `ts.net` address: Vercel isn't on the tailnet |
| `CUBEJS_API_SECRET` | The same private secret the hosted Cube uses. The app refuses to call a remote Cube with the dev default |
| `OPENROUTER_API_KEY` | The team's OpenRouter key. Set a spending limit on it: every visitor's question spends it |
| `CIV_MODEL` | The OpenRouter model id, e.g. the one in your `.env` |

Not needed on Vercel: `SOCRATA_APP_TOKEN`, `CENSUS_API_KEY`, `CUBE_DB_*`, `TEST_DATABASE_URL`.

What differs from running locally:

- **Anyone with the URL can use it.** There's no login (ADR 0011): visitors can read every conversation and spend the OpenRouter budget. Turn on Deployment Protection in the Vercel project settings before sharing a link.
- **Older "Open PDF" links may return 404.** Those PDFs aren't in git (issue #2); new uploads use private Blob storage. Cited passages still show because their text is in Neon.
- **The first search after a cold start is slow.** The embedding model (~70 MB) downloads to `/tmp` on each new instance.
- **Long requests:** answers and dashboard builds can take 30+ seconds. Check the function timeout with `vercel inspect <deployment-url> --json` (`timeout`). If it's too short, add a `functions` entry for `civ/api.py` with `maxDuration` in `vercel.json`.

## Test

```bash
uv run pytest
```

Database tests use `TEST_DATABASE_URL` and skip if it's unset. CI (`.github/workflows/tests.yml`) runs the whole suite against a fresh pgvector container, with no API keys.

## Repository layout

| Path | Contents |
|---|---|
| `civ/` | Sync, ingest, agent, API |
| `cube/model/` | Metric definitions. Descriptions are shown to the agent as trusted instructions ([ADR 0005](docs/adr/0005-metric-descriptions-are-agent-instructions.md)) |
| `db/init/` | Schema |
| `web/` | Single-page UI |
| `tests/` | `test_cube_sql.py` runs the SQL from the Cube YAML against Postgres |
| `docs/adr/` | Architecture decisions and why they were made |
| `CLAUDE.md` | Detailed working notes for the codebase |

## Legacy

The first prototype combined five agencies' CSV exports into a flat `properties` + `events` table keyed by BBL. It still lives in `pipeline/` (`uv run python -m pipeline.build`), `db/schema.sql`, `db/examples.sql`, and `notebook/01_data_collection.ipynb`. The raw and processed CSVs are in the team's [Google Drive folder](https://drive.google.com/drive/folders/1PhgscguN5p2VIpll-KNrQ-BydTysfAdI?usp=drive_link). Per-dataset `src_*` tables replace this design. Don't build new features on it.
