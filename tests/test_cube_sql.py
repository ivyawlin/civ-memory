"""Runs the SQL that ships in the Cube model against Postgres, so tests check what
Cube actually executes. Skipped when the test database is not available (see conftest.py)."""
import os
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path

import psycopg
import pytest
import yaml


# CIV_TEST_CUBE_MODEL tests a copy of the model before it goes into cube/model, which the hosted
# Cube reloads immediately.
MODEL = Path(os.environ.get("CIV_TEST_CUBE_MODEL") or Path(__file__).resolve().parent.parent / "cube" / "model")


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


# ---------------------------------------------------------------- whole-model checks

def test_every_model_file_parses():
    """One YAML error stops Cube compiling the whole model, taking every metric down."""
    for f in MODEL.rglob("*.yml"):
        yaml.safe_load(f.read_text())


def test_model_sql_has_no_line_comments():
    """SQL blocks are folded YAML scalars (>), which join lines: a -- comment would swallow the
    rest of the query. Use /* */ in SQL, or # YAML comments outside it."""
    offenders = [f"{f.relative_to(MODEL)}:{n}" for f in MODEL.rglob("*.yml")
                 for n, line in enumerate(f.read_text().splitlines(), 1)
                 if "--" in line and not line.lstrip().startswith("#")]
    assert not offenders, offenders


# ---------------------------------------------------------------- cube-level SQL

def _cube_sql(name: str) -> str:
    """A cube's `sql`, with {other.sql()} references expanded as Cube does."""
    cube = yaml.safe_load((MODEL / f"{name}.yml").read_text())["cubes"][0]
    return re.sub(r"\{(\w+)\.sql\(\)\}", lambda m: _cube_sql(m.group(1)), cube["sql"]).replace("%", "%%")


@pytest.fixture
def tx(test_db_url):
    """A connection whose fixture rows are rolled back."""
    with psycopg.connect(test_db_url) as c:
        yield c
        c.rollback()


TODAY = datetime.now(ZoneInfo("America/New_York")).date()  # the shed model's "today"


def _days(n: int) -> date:
    return TODAY + timedelta(days=n)


def _now_permit(tx, tracking, bbl, starts, ends, reason="Initial Permit", status="Permit Issued"):
    tx.execute("""INSERT INTO src_dob_now_permits (tracking_number, bbl, issued_date, expired_date,
                  filing_reason, permit_status, house_no, street_name, c_b_no, source_updated_at)
                  VALUES (%s, %s, %s, %s, %s, %s, '1', 'TEST STREET', '401', now())""",
               (tracking, bbl, starts, ends, reason, status))


def _bis_permit(tx, si_no, block, lot, starts, ends, filing="INITIAL", status="ISSUED"):
    tx.execute("""INSERT INTO src_dob_bis_permits (permit_si_no, block, lot, issuance_date, expiration_date,
                  filing_status, permit_status, community_board, source_updated_at)
                  VALUES (%s, %s, %s, %s, %s, %s, %s, '401', now())""",
               (si_no, block, lot, starts.strftime("%m/%d/%Y"), ends.strftime("%m/%d/%Y"), filing, status))


def _sheds(tx, bbl):
    return tx.execute(f"""SELECT first_permitted, active, duration_days, permits, systems
                          FROM ({_cube_sql("sidewalk_sheds")}) s WHERE bbl = %s ORDER BY first_permitted""",
                      (bbl,)).fetchall()


def test_shed_renewal_after_a_short_lapse_continues_the_shed(tx):
    _now_permit(tx, "t-a1", 4999990001, _days(-1000), _days(-900))
    _now_permit(tx, "t-a2", 4999990001, _days(-751), _days(30), reason="Renewal Permit Without Changes")
    assert _sheds(tx, "4999990001") == [(_days(-1000), True, 1000, 2, "DOB NOW")]


def test_new_job_years_after_a_signed_off_one_is_a_new_shed(tx):
    _now_permit(tx, "t-b1", 4999990002, _days(-2500), _days(-2200), status="Signed-off")
    _now_permit(tx, "t-b2", 4999990002, _days(-800), _days(60))
    assert [(r[0], r[1], r[2]) for r in _sheds(tx, "4999990002")] == [
        (_days(-2500), False, 300), (_days(-800), True, 800)]


def test_renewal_after_more_than_a_year_starts_a_new_shed(tx):
    _now_permit(tx, "t-c1", 4999990003, _days(-1500), _days(-1100))
    _now_permit(tx, "t-c2", 4999990003, _days(-700), _days(10), reason="Renewal Permit Without Changes")
    assert len(_sheds(tx, "4999990003")) == 2


def test_bis_history_extends_a_dob_now_shed(tx):
    _bis_permit(tx, "t-d1", "99999", "00004", _days(-1200), _days(-850))
    _now_permit(tx, "t-d2", 4999990004, _days(-840), _days(5))
    assert _sheds(tx, "4999990004") == [(_days(-1200), True, 1200, 2, "BIS, DOB NOW")]


def test_expired_shed_is_inactive_and_measured_to_its_last_expiration(tx):
    _now_permit(tx, "t-e1", 4999990005, _days(-400), _days(-10))
    assert _sheds(tx, "4999990005") == [(_days(-400), False, 390, 1, "DOB NOW")]


def _oath(tx, ticket, block, lot, charge1, charge2=None, penalty=0):
    tx.execute("""INSERT INTO src_oath_hearings (ticket_number, violation_location_block_no, violation_location_lot_no,
                  charge_1_code_description, charge_2_code_description, penalty_imposed, source_updated_at)
                  VALUES (%s, %s, %s, %s, %s, %s, now())""", (ticket, block, lot, charge1, charge2, penalty))


def test_dsny_summons_bbl_and_organics_flag(tx):
    _oath(tx, "T-1", "01879", "0043", "FAIL TO RECYCLE ORGANIC WASTE 1-8 DWELLING UNITS 1ST")
    _oath(tx, "T-2", " 1879", "43", "DIRTY SIDEWALK", "FAILURE TO RECYCLE LEAF YARD WASTE 1-8 DWELLING UNITS 1ST")
    _oath(tx, "T-3", "ABC", "0043", "DIRTY SIDEWALK")
    _oath(tx, "T-4", "01879", "10000", "DIRTY SIDEWALK")  # lot out of range
    rows = dict((t, (b, o)) for t, b, o in tx.execute(
        f"""SELECT ticket_number, bbl, is_organics FROM ({_cube_sql("dsny_summonses")}) s
            WHERE ticket_number LIKE 'T-%%'"""))
    assert rows == {"T-1": ("4018790043", True), "T-2": ("4018790043", True),
                    "T-3": (None, False), "T-4": (None, False)}


def test_building_profile_totals_each_source_and_takes_the_latest_registration(tx):
    bbl = "4999990001"
    tx.execute("""INSERT INTO src_pluto (bbl_raw, cd_raw, units_res, address, source_updated_at)
                  VALUES ('4999990001.00000000', '401', '12', '1 TEST STREET', now())""")
    for i, ct in enumerate(["HEAT/HOT WATER", "HEAT/HOT WATER", "Dirty Condition"]):
        tx.execute("""INSERT INTO src_311 (unique_key, agency, complaint_type, bbl, source_updated_at)
                      VALUES (%s, %s, %s, %s, now())""", (f"t311-{i}", "HPD" if "HEAT" in ct else "DSNY", ct, bbl))
    for i, (status, cls, desc) in enumerate([("Open", "C", "SECTION 27-2029 ADM CODE heat"),
                                             ("Open", "B", "paint"), ("Close", "C", "mold")]):
        tx.execute("""INSERT INTO src_hpd_violations (violation_id, bbl, violation_status, class, nov_description,
                      source_updated_at) VALUES (%s, %s, %s, %s, %s, now())""", (f"thpd-{i}", bbl, status, cls, desc))
    _oath(tx, "T-9", "99999", "0001", "FAIL TO RECYCLE ORGANIC WASTE 9 OR MORE DWELLING UNITS 1ST", penalty=300)
    _now_permit(tx, "t-p1", 4999990001, _days(-800), _days(30))
    for reg, end in [(991, _days(-1500)), (992, _days(200))]:
        tx.execute("""INSERT INTO src_hpd_registrations (registrationid, block, lot, registrationenddate, source_updated_at)
                      VALUES (%s, 99999, 1, %s, now())""", (reg, end))
    for cid, reg, typ, corp, first, last in [(9901, 991, "CorporateOwner", "OLD OWNER LLC", None, None),
                                             (9902, 992, "CorporateOwner", "New Owner LLC", None, None),
                                             (9903, 992, "HeadOfficer", None, "Jane", "Doe"),
                                             (9904, 992, "Agent", None, "Al", "Agent")]:
        tx.execute("""INSERT INTO src_hpd_registration_contacts (registrationcontactid, registrationid, type,
                      corporationname, firstname, lastname, source_updated_at) VALUES (%s, %s, %s, %s, %s, %s, now())""",
                   (cid, reg, typ, corp, first, last))
    row = tx.execute(f"""SELECT community_district, residential_units, heat_complaints, sanitation_complaints,
                                hpd_violations, hpd_open_violations, hpd_open_class_c_violations, hpd_heat_violations,
                                dsny_summonses, dsny_organics_summonses, dsny_penalties, shed_active, shed_active_days,
                                owner, head_officer
                         FROM ({_cube_sql("building_profiles")}) b WHERE bbl = %s""", (bbl,)).fetchone()
    assert row == (401, 12, 2, 1, 3, 2, 1, 1, 1, 1, 300, True, 800, "NEW OWNER LLC", "JANE DOE")
