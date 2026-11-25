"""Incremental Socrata -> Postgres sync (latest version only, docs/adr/0001).

    uv run python -m civ.sync            # all datasets
    uv run python -m civ.sync 311_heat   # one dataset

First run pulls the whole window; later runs fetch rows whose Socrata
:updated_at is newer than the last one seen, and upsert them by record id.
Known gap: rows deleted at the source are never deleted here.
"""
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Dict, Iterator, List, Optional

import psycopg
import requests

from . import config

PAGE_SIZE = 50_000  # a month of either dataset fits in one page
RETRIES = 5


@dataclass(frozen=True)
class Dataset:
    name: str
    resource: str                 # Socrata 4x4 id
    table: str
    key: str                      # primary key column in `table`
    where: str                    # SoQL filter defining what we keep
    date_field: Optional[str]     # Socrata date field fetched month by month; None = one pass
    fields: Dict[str, str]        # Socrata field -> table column
    derive: Callable[[dict], dict] = lambda row: {}  # extra computed columns


DATASETS = {
    "311_heat": Dataset(
        name="311_heat",
        resource="erm2-nwe9",
        table="src_311_heat",
        key="unique_key",
        where="borough = 'QUEENS' AND complaint_type = 'HEAT/HOT WATER'",
        date_field="created_date",
        fields={
            "unique_key": "unique_key",
            "created_date": "created_date",
            "closed_date": "closed_date",
            "status": "status",
            "descriptor": "descriptor",
            "descriptor_2": "descriptor_2",
            "resolution_description": "resolution_description",
            "community_board": "community_board_raw",
            "bbl": "bbl",
            "incident_address": "incident_address",
            "incident_zip": "incident_zip",
            "council_district": "council_district",
        },
    ),
    "hpd_violations": Dataset(
        name="hpd_violations",
        resource="wvxf-dwi5",
        table="src_hpd_violations",
        key="violation_id",
        where="boroid = '4'",
        date_field="inspectiondate",
        fields={
            "violationid": "violation_id",
            "bbl": "bbl",
            "bin": "bin",
            "inspectiondate": "inspection_date",
            "novissueddate": "nov_issued_date",
            "class": "class",
            "novdescription": "nov_description",
            "currentstatus": "current_status",
            "currentstatusdate": "current_status_date",
            "violationstatus": "violation_status",
            "communityboard": "community_board_raw",
            "councildistrict": "council_district",
            "zip": "zip",
            "nta": "nta",
        },
        derive=lambda r: {
            "address": " ".join(filter(None, [r.pop("_housenumber", None), r.pop("_streetname", None)])) or None,
        },
    ),
    # Reference data (annual release): one row per Queens tax lot.
    "pluto": Dataset(
        name="pluto",
        resource="64uk-42ks",
        table="src_pluto",
        key="bbl_raw",
        where="borough = 'QN'",
        date_field=None,
        fields={
            "bbl": "bbl_raw",          # published as e.g. '4087860042.00000000'
            "cd": "cd_raw",            # already PLUTO-style, e.g. '401'
            "unitsres": "units_res",
            "unitstotal": "units_total",
            "address": "address",
            "yearbuilt": "year_built",
            "numfloors": "num_floors",
        },
    ),
    # NYC Planning: 2020 census tract -> NTA -> CDTA (community district tabulation area).
    "tract_cdta": Dataset(
        name="tract_cdta",
        resource="hm78-6dwm",
        table="src_tract_cdta",
        key="geoid",
        where="borocode = '4'",
        date_field=None,
        fields={
            "geoid": "geoid",          # state+county+tract, matches Census API
            "ntacode": "nta_code",
            "cdtacode": "cdta_code",   # e.g. 'QN01'; 'QN80'-'QN84' are Joint Interest Areas
            "cdtatype": "cdta_type",
            "cdtaname": "cdta_name",
        },
    ),
}
# HPD address comes from two fields; fetch them under temporary names.
DATASETS["hpd_violations"].fields.update({"housenumber": "_housenumber", "streetname": "_streetname"})


def month_windows(start: str, end: datetime) -> Iterator[tuple]:
    """[first, next) month boundaries from start up to and including end's month."""
    y, m = int(start[:4]), int(start[5:7])
    lo = start
    while True:
        y2, m2 = (y + 1, 1) if m == 12 else (y, m + 1)
        hi = f"{y2:04d}-{m2:02d}-01T00:00:00"
        yield lo, hi
        if (y2, m2) > (end.year, end.month):
            return
        y, m, lo = y2, m2, hi


def fetch(ds: Dataset, since: Optional[str]) -> Iterator[List[dict]]:
    """Yield pages of rows, one calendar month of `ds.date_field` at a time.

    Sorting a whole filtered dataset by :id makes Socrata scan the full table
    on every page (the 311 dataset has tens of millions of rows) and time out.
    Month windows hit Socrata's date index; within a month, keyset-paginate on :id.
    """
    url = f"https://data.cityofnewyork.us/resource/{ds.resource}.json"
    headers = {"X-App-Token": config.SOCRATA_APP_TOKEN} if config.SOCRATA_APP_TOKEN else {}
    select = ",".join([":id", ":updated_at", *ds.fields])
    windows = (month_windows(config.WINDOW_START, datetime.now(timezone.utc))
               if ds.date_field else [(None, None)])
    for lo, hi in windows:
        last_id = None
        while True:
            where = [f"({ds.where})"]
            if ds.date_field:
                where += [f"{ds.date_field} >= '{lo}'", f"{ds.date_field} < '{hi}'"]
            if since:
                where.append(f":updated_at > '{since}'")
            if last_id:
                where.append(f":id > '{last_id}'")
            params = {"$select": select, "$where": " AND ".join(where),
                      "$order": ":id", "$limit": PAGE_SIZE}
            page = _get(url, params, headers)
            if page:
                yield page
            if len(page) < PAGE_SIZE:
                break
            last_id = page[-1][":id"]


def _get(url: str, params: dict, headers: dict) -> List[dict]:
    """GET with exponential backoff: Socrata returns 503 under load, and local
    network drops (DNS, resets) shouldn't kill a multi-minute backfill."""
    for attempt in range(RETRIES):
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=300)
            if resp.status_code < 500:
                resp.raise_for_status()
                return resp.json()
            reason = f"HTTP {resp.status_code}"
        except (requests.Timeout, requests.ConnectionError) as e:  # incl. DNS blips
            reason = type(e).__name__
        wait = 10 * 2 ** attempt
        print(f"  socrata {reason}; retrying in {wait}s", flush=True)
        time.sleep(wait)
    raise RuntimeError(f"Socrata failed {RETRIES} times: {url}")


def to_record(ds: Dataset, raw: dict) -> dict:
    rec = {col: raw.get(field) for field, col in ds.fields.items()}
    rec.update(ds.derive(rec))
    rec["source_updated_at"] = raw[":updated_at"]
    return rec


def upsert(conn: psycopg.Connection, ds: Dataset, records: List[dict]) -> None:
    cols = list(records[0])
    col_list = ", ".join(cols)
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c != ds.key)
    tmp = f"tmp_{ds.table}"
    with conn.cursor() as cur:
        cur.execute(f"CREATE TEMP TABLE {tmp} (LIKE {ds.table} INCLUDING DEFAULTS) ON COMMIT DROP")
        with cur.copy(f"COPY {tmp} ({col_list}) FROM STDIN") as cp:
            for r in records:
                cp.write_row([r[c] for c in cols])
        # DISTINCT ON guards against the same id appearing twice in one batch.
        cur.execute(f"""
            INSERT INTO {ds.table} ({col_list})
            SELECT DISTINCT ON ({ds.key}) {col_list} FROM {tmp}
            ORDER BY {ds.key}, source_updated_at DESC
            ON CONFLICT ({ds.key}) DO UPDATE SET {updates}, synced_at = now()
        """)


def sync(conn: psycopg.Connection, ds: Dataset) -> int:
    row = conn.execute(
        "SELECT last_source_updated_at FROM sync_state WHERE dataset = %s", (ds.name,)
    ).fetchone()
    since = row[0] if row else None
    total, newest = 0, since
    for page in fetch(ds, since):
        records = [to_record(ds, r) for r in page]
        upsert(conn, ds, records)
        conn.commit()
        total += len(records)
        page_max = max(r[":updated_at"] for r in page)
        newest = max(filter(None, [newest, page_max]))
        print(f"  {ds.name}: {total:,} rows", flush=True)
    # The cursor only advances after every page is committed, so a failed run
    # re-fetches from the old cursor next time instead of skipping rows.
    conn.execute("""
        INSERT INTO sync_state (dataset, last_source_updated_at, last_synced_at, rows_upserted)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (dataset) DO UPDATE SET
            last_source_updated_at = EXCLUDED.last_source_updated_at,
            last_synced_at = EXCLUDED.last_synced_at,
            rows_upserted = EXCLUDED.rows_upserted
    """, (ds.name, _strip_z(newest), datetime.now(timezone.utc), total))
    conn.commit()
    return total


def _strip_z(ts: Optional[str]) -> Optional[str]:
    # SoQL compares :updated_at against a literal without the trailing 'Z'.
    return ts[:-1] if ts and ts.endswith("Z") else ts


def main(names: List[str]) -> None:
    with psycopg.connect(config.DATABASE_URL) as conn:
        for name in names or list(DATASETS):
            print(f"syncing {name}", flush=True)
            print(f"  done: {sync(conn, DATASETS[name]):,} rows upserted")


if __name__ == "__main__":
    main(sys.argv[1:])
