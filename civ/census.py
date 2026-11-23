"""Census population by tract -> Postgres.

    uv run python -m civ.census            # both sources
    uv run python -m civ.census acs5       # one source

Community districts are not a Census geography, so population comes per 2020
census tract; Cube adds tracts up to Community District Tabulation Areas (CDTAs)
using NYC Planning's tract equivalency (synced as `tract_cdta`, see civ/sync.py).
Measured misalignment vs. true community districts: 0.59% of Queens residential
units (worst: CD 8 at 2.45%).

Sources (both kept; ACS is the default in Cube):
- acs5:    ACS 5-year estimates, total population B01003_001E with its 90% margin of
           error B01003_001M. More recent, but a survey estimate with error bars.
- dec2020: 2020 Decennial Census redistricting data, P1_001N. An actual count, no
           margin of error, but from 2020.
Requires a free key: https://api.census.gov/data/key_signup.html -> CENSUS_API_KEY in .env.
"""
import os
import sys
from datetime import datetime, timezone
from typing import Dict, List, Optional

import psycopg
import requests

from . import config

STATE, COUNTY = "36", "081"  # New York State, Queens County. Hardcodes Queens.

SOURCES: Dict[str, dict] = {
    # The 2021-2025 ACS 5-year release is due Dec 2026; bump the year when it is out.
    "acs5": {"dataset": os.environ.get("CIV_ACS5_DATASET", "2024/acs/acs5"),
             "estimate": "B01003_001E", "moe": "B01003_001M"},
    "dec2020": {"dataset": "2020/dec/pl", "estimate": "P1_001N", "moe": None},
}

# ACS uses negative sentinel values in MOE fields. -555555555 means the estimate is
# controlled (treated as exact, MOE 0); other negatives mean no MOE is available.
CONTROLLED_MOE = -555555555


def parse_moe(raw: Optional[str]) -> Optional[int]:
    if raw is None:
        return None
    value = int(float(raw))
    if value == CONTROLLED_MOE:
        return 0
    return value if value >= 0 else None


def source_id(spec: dict) -> str:
    return f"{spec['dataset']}:{spec['estimate']}"


def fetch(spec: dict) -> List[dict]:
    key = os.environ.get("CENSUS_API_KEY")
    if not key:
        raise SystemExit("CENSUS_API_KEY is not set. Get a free key at "
                         "https://api.census.gov/data/key_signup.html and add it to .env.")
    variables = ",".join(filter(None, ["NAME", spec["estimate"], spec["moe"]]))
    resp = requests.get(f"https://api.census.gov/data/{spec['dataset']}",
                        params={"get": variables, "for": "tract:*",
                                "in": f"state:{STATE} county:{COUNTY}", "key": key},
                        timeout=120, allow_redirects=False)
    if resp.status_code != 200 or not resp.text.startswith("["):
        raise RuntimeError(f"Census API returned {resp.status_code}: {resp.text[:200]}")
    header, *rows = resp.json()
    idx = {h: i for i, h in enumerate(header)}
    return [{
        "geoid": r[idx["state"]] + r[idx["county"]] + r[idx["tract"]],
        "name": r[idx["NAME"]],
        "population": int(float(r[idx[spec["estimate"]]])),
        "moe": parse_moe(r[idx[spec["moe"]]]) if spec["moe"] else None,
    } for r in rows]


def main(names: List[str]) -> None:
    with psycopg.connect(config.DATABASE_URL) as conn:
        for name in names or list(SOURCES):
            spec = SOURCES[name]
            rows = fetch(spec)
            src = source_id(spec)
            with conn.cursor() as cur:
                cur.executemany("""
                    INSERT INTO src_census_tract_pop (geoid, source, name, population, moe)
                    VALUES (%(geoid)s, %(source)s, %(name)s, %(population)s, %(moe)s)
                    ON CONFLICT (geoid, source) DO UPDATE SET name = EXCLUDED.name,
                        population = EXCLUDED.population, moe = EXCLUDED.moe, synced_at = now()
                """, [{**r, "source": src} for r in rows])
                cur.execute("""
                    INSERT INTO sync_state (dataset, last_source_updated_at, last_synced_at, rows_upserted)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (dataset) DO UPDATE SET last_source_updated_at = EXCLUDED.last_source_updated_at,
                        last_synced_at = EXCLUDED.last_synced_at, rows_upserted = EXCLUDED.rows_upserted
                """, (f"census_{name}", src, datetime.now(timezone.utc), len(rows)))
            conn.commit()
            print(f"{name}: {len(rows)} tracts, population {sum(r['population'] for r in rows):,} ({src})")


if __name__ == "__main__":
    main(sys.argv[1:])
