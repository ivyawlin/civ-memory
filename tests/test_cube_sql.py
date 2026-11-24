"""Runs the SQL that ships in the Cube model against Postgres, so tests check what
Cube actually executes. Skipped when the test database is not available (see conftest.py)."""
import re
from pathlib import Path

import psycopg
import pytest
import yaml


MODEL = Path(__file__).resolve().parent.parent / "cube" / "model"


def _raw_dimension_sql(cube_file: str, dimension: str) -> str:
    """The dimension's SQL from the YAML, with {CUBE.other} references to dimensions in the
    same cube expanded (as Cube does), so derived dimensions test what Cube runs."""
    cube = yaml.safe_load((MODEL / cube_file).read_text())["cubes"][0]
    sql = next(d["sql"] for d in cube["dimensions"] if d["name"] == dimension)
    return re.sub(r"\{CUBE\.(\w+)\}", lambda m: f"({_raw_dimension_sql(cube_file, m.group(1))})", sql)


def _dimension_sql(cube_file: str, dimension: str) -> str:
    """As above, with '%' escaped for psycopg parameter queries (ILIKE patterns would
    otherwise be read as placeholders)."""
    return _raw_dimension_sql(cube_file, dimension).replace("%", "%%")


def test_model_sql_has_no_backslashes():
    """Cube builds SQL through JavaScript template strings, which drop backslashes: a regex
    written as \\. reaches Postgres as '.', matching any character. These tests read the YAML
    directly and would miss it, so use [.] (or another character class) instead."""
    offenders = [f"{f.relative_to(MODEL)}:{n}" for f in MODEL.rglob("*.yml")
                 for n, line in enumerate(f.read_text().splitlines(), 1)
                 if "\\" in line and not line.lstrip().startswith("#")]
    assert not offenders, offenders


@pytest.fixture(scope="module")
def conn(test_db_url):
    with psycopg.connect(test_db_url) as c:
        yield c


def _district_after_join(conn, cube_file: str, raw):
    """The district code a raw value resolves to once joined to community_districts."""
    expr = _dimension_sql(cube_file, "community_district").replace("{CUBE}", "src")
    row = conn.execute(f"""
        SELECT d.cd FROM (SELECT %s::text AS community_board_raw) AS src
        LEFT JOIN community_districts d ON ({expr}) = d.cd
    """, (raw,)).fetchone()
    return row[0]


@pytest.mark.parametrize("raw,expected", [
    ("01 QUEENS", 401), ("14 QUEENS", 414), ("1 queens", 401), (" 07 QUEENS ", 407),
    ("Unspecified QUEENS", None), ("15 QUEENS", None), (None, None), ("", None),
    ("01 BROOKLYN", None),  # valid code 301, but the hub table is seeded with Queens only
])
def test_311_community_district(conn, raw, expected):
    assert _district_after_join(conn, "heat_complaints.yml", raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("1", 401), ("14", 414), (" 7 ", 407),
    ("81", None), ("0", None), ("", None), (None, None), ("1A", None),
])
def test_hpd_community_district(conn, raw, expected):
    assert _district_after_join(conn, "hpd_violations.yml", raw) == expected


def test_both_agencies_resolve_to_same_district(conn):
    for n in range(1, 15):
        assert (_district_after_join(conn, "heat_complaints.yml", f"{n:02d} QUEENS")
                == _district_after_join(conn, "hpd_violations.yml", str(n)))


def _outcome(conn, text):
    expr = _dimension_sql("heat_complaints.yml", "resolution_outcome").replace("{CUBE}", "src")
    return conn.execute(f"SELECT {expr} FROM (SELECT %s::text AS resolution_description) src",
                        (text,)).fetchone()[0]


@pytest.mark.parametrize("text,expected", [
    # Duplicate texts also say 'still open' and 'conduct an inspection': must classify first.
    ("This complaint is a duplicate of a building-wide condition already reported by another tenant. "
     "The original complaint is still open, and HPD may ... conduct an inspection of your unit.", "duplicate"),
    ("The Department of Housing Preservation and Development was not able to gain access to your "
     "apartment or others in the building to inspect for a lack of heat.", "no_access"),
    ("HPD attempted to conduct an inspection in response to this complaint, but was unable to "
     "complete the inspection.", "no_access"),
    ("HPD responded to a complaint of no heat or hot water in the building. An occupant of the building "
     "confirmed heat and hot water had been restored when the Inspector attempted to conduct the "
     "inspection or contacted you at the phone number associated with the complaint.",
     "closed_without_inspection"),
    ("HPD called the telephone number on file for this complaint. Someone at that number indicated that "
     "the condition was corrected.", "closed_without_inspection"),
    ("HPD inspected this condition so the complaint has been closed. Violations were issued. The law "
     "provides the property owner time to correct the condition.", "inspected"),
    ("HPD responded to a complaint of no heat or hot water. Heat was not required at the time of the "
     "inspection because the outside temperature was above 55 degrees.", "inspected"),
    ("The Department of Housing Preservation and Development conducted or attempted to conduct an "
     "inspection.  More information about inspection results can be found through HPD's website.", "unclear"),
    ("The Department of Housing Preservation and Development has closed this complaint administratively.",
     "other"),
    (None, "none"),
])
def test_311_resolution_outcome(conn, text, expected):
    assert _outcome(conn, text) == expected


@pytest.mark.parametrize("cdta,expected", [("QN01", 401), ("QN14", 414), ("QN80", None), (None, None)])
def test_census_cdta_to_district(conn, cdta, expected):
    expr = _dimension_sql("census_tracts.yml", "community_district").replace("{CUBE}", "src")
    row = conn.execute(f"""
        SELECT d.cd FROM (SELECT %s::text AS cdta_code) src
        LEFT JOIN community_districts d ON ({expr}) = d.cd
    """, (cdta,)).fetchone()
    assert row[0] == expected


def _pluto(conn, dimension, column, raw):
    expr = _dimension_sql("pluto_lots.yml", dimension).replace("{CUBE}", "src")
    return conn.execute(f"SELECT {expr} FROM (SELECT %s::text AS {column}) src", (raw,)).fetchone()[0]


@pytest.mark.parametrize("raw,expected", [
    ("4087860042.00000000", "4087860042"), ("4087860042", "4087860042"), (" 4087860042.0 ", "4087860042"),
    ("4087860042.5", None), ("408786004", None), ("40878600425", None), ("4087860042X00", None), ("6087860042", None), ("", None), (None, None),
])
def test_pluto_bbl_matches_other_agencies_format(conn, raw, expected):
    assert _pluto(conn, "bbl", "bbl_raw", raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("4087860042.00000000", "Queens"), ("1000010001", "Manhattan"), ("junk", None), (None, None),
    ("4087860042.5", None),  # same input bbl rejects: borough must agree with bbl
])
def test_pluto_borough(conn, raw, expected):
    assert _pluto(conn, "borough", "bbl_raw", raw) == expected


@pytest.mark.parametrize("raw,expected", [("1931", 1931), ("1931.0", 1931), ("0", None), ("", None), (None, None)])
def test_pluto_year_built(conn, raw, expected):
    assert _pluto(conn, "year_built", "year_built", raw) == expected


@pytest.mark.parametrize("raw,expected", [("6", 6), ("2.5", 2.5), ("0", None), ("0.0", None), ("", None), ("n/a", None)])
def test_pluto_num_floors(conn, raw, expected):
    assert _pluto(conn, "num_floors", "num_floors", raw) == expected
