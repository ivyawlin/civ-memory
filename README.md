# Civ Memory — NYC Data Integration

**Cornell Tech Product Studio | Team 718**

## 1. Project Overview

This project builds an initial data pipeline and PostgreSQL database for Civ Memory, connecting public records from multiple NYC government agencies.

The goal is to demonstrate how government information that currently exists in separate systems can be integrated and queried to create a connected, traceable history of a property.

The initial prototype focuses on **Queens, New York City**.

## 2. Data Sources

The pipeline integrates data from five NYC Open Data sources:

| Source | Description |
|---|---|
| HPD | Housing violations |
| DOB | Sidewalk shed permits |
| NYC 311 | Service requests and complaints |
| OATH / DSNY | Sanitation summonses |
| PLUTO | Property and land-use information |

Records are standardized and linked using **BBL (Borough, Block, and Lot)**, a NYC property parcel identifier.

**Data Access**

The raw datasets and processed CSV files are available in our shared Google Drive folder:

[Civ Memory-Data](https://drive.google.com/drive/folders/1PhgscguN5p2VIpll-KNrQ-BydTysfAdI?usp=drive_link)

- `raw_data/` — Original datasets from five NYC Open Data sources.
- `processed_data/` — Cleaned and integrated CSV files ready for PostgreSQL import.

The data processing code and database setup instructions are available in this repository.

## 3. Data Processing

The data pipeline uses Python and pandas to:

1. Collect and import government datasets.
2. Clean and standardize relevant fields.
3. Match records using BBL.
4. Combine historical events from different agencies.
5. Export cleaned datasets for PostgreSQL.

The pipeline is implemented in `01_data_collection.ipynb`.

## 4. Database Structure

The PostgreSQL database is named `civ_memory` and contains two main tables.

**properties**

- 324,483 property records
- BBL, address, borough, land use, year built, residential units, and number of floors

**events**

- 814,079 historical event records
- BBL, event date, source agency, event type, description, record ID, status, and expiration date

The tables are linked using BBL.

## 5. Files

| File | Description |
|---|---|
| `pipeline/` | Raw CSVs → cleaned `properties` / `events` CSVs (`python -m pipeline.build`) |
| `notebook/01_data_collection.ipynb` | Original exploration and validation notebook |
| `db/schema.sql` | PostgreSQL table creation |
| `db/examples.sql` | Example cross-agency SQL queries |

## 6. Database Setup

1. Download `raw_data/` from the Google Drive folder into `data/`.
2. Build the SQL-ready CSVs: `uv run python -m pipeline.build` (writes to `data/`).
3. Create a database named `civ_memory` and run `db/schema.sql`.
4. Import `data/civ_memory_properties_sql.csv` into the `properties` table.
5. Import `data/civ_memory_events_sql.csv` into the `events` table.

Example queries are in `db/examples.sql`. Run tests with `uv run pytest`.

For both CSV imports, select CSV format, UTF-8 encoding, comma delimiter, and enable the header option.

Import the properties table first because the events table references it. Exclude the automatically generated `id` column when importing events.

## 7. Example Query

Retrieve the historical events associated with one property:

```sql
SELECT
    p.bbl,
    p.address,
    e.event_date,
    e.source,
    e.event_type,
    e.description,
    e.status
FROM events e
JOIN properties p ON e.bbl = p.bbl
WHERE e.bbl = '4000067501'
ORDER BY e.event_date ASC;
```

This example returns records associated with 1-55 Borden Avenue, Queens, including HPD housing violations, 311 heat complaints, and an OATH sanitation summons.

## 8. Current Status and Limitations

**Completed:**

- Multi-agency data collection and cleaning
- BBL-based integration
- PostgreSQL database setup
- Cross-agency SQL queries

**Completed:**

- pgvector document retrieval with 177 embedded Queens-corpus chunks
- OpenAI embedding generation using `text-embedding-3-small` (1536 dimensions)
- FastAPI semantic-search endpoint backed by Neon

**Not yet implemented:**

- AI-generated answers based on retrieved evidence
- Frontend dashboard
- Automated daily data updates

The current integration establishes property-level associations between records. It does not establish causal relationships between events or identify all records concerning the same underlying issue.

## 9. Proposed Next Steps

1. Validate data quality and BBL matching coverage.
2. Add property-level event-history endpoints.
3. Add evidence-grounded AI summaries with source citations.
4. Develop a simple timeline interface.
5. Add automated daily data updates.

## 10. Run the document search API

Install the backend dependencies:

```bash
python -m pip install -r requirements.txt
```

Start the local server from the project root:

```bash
python -m uvicorn app.main:app --reload
```

The interactive API documentation is available at `http://127.0.0.1:8000/docs`.

`GET /health` confirms the API can connect to Neon. `POST /search` accepts a
question and returns the most similar document chunks, their source URLs, and
similarity scores. It uses `OPENAI_API_KEY` only to embed the incoming question;
it never writes to `document_chunks`.

`GET /properties/{bbl}` returns property details for a BBL. `GET
/properties/{bbl}/events` returns the cross-agency event history for that BBL.
Both property endpoints are read-only and use Neon only.

The long-term goal is to support connected, traceable issue histories across government agencies.
