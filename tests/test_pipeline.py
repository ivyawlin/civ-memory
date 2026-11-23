import pandas as pd
import pytest

from pipeline import build
from pipeline.bbl import bbl_from_block_lot, clean_bbl
from pipeline.events import EVENT_COLUMNS, build_events
from pipeline.properties import build_properties
from pipeline.sources import EVENT_SOURCES, PLUTO_FILE


def test_clean_bbl_normalizes_and_rejects():
    s = pd.Series(["4000067501", "4000067501.0", " 4000067501 ", "6000067501",
                   "400006750", "abc", None])
    assert clean_bbl(s).tolist() == ["4000067501"] * 3 + [pd.NA] * 4


def test_clean_bbl_accepts_float_input():
    assert clean_bbl(pd.Series([4000067501.0])).tolist() == ["4000067501"]


def test_bbl_from_block_lot():
    out = bbl_from_block_lot(
        pd.Series(["QUEENS", "QUEENS", "BROOKLYN", "QUEENS", "QUEENS"]),
        pd.Series([6, "6", 6, 0, 6.5]),
        pd.Series([7501, 1, 1, 1, 1]),
    )
    assert out.tolist() == ["4000067501", "4000060001", pd.NA, pd.NA, pd.NA]


def test_build_properties_cleans_numbers_and_drops_bad_bbl():
    pluto = pd.DataFrame({
        "BBL": [4000067501.0, "bad"],
        "Address": ["1-55 BORDEN AVENUE", "X"],
        "Borough": ["QN", "QN"],
        "LandUse": ["04", "01"],
        "YearBuilt": ["1,931", "1950"],
        "UnitsRes": [120, 1],
        "NumFloors": [6.5, 2],
    })
    props = build_properties(pluto)
    assert props["BBL"].tolist() == ["4000067501"]
    assert props.loc[0, "Year Built"] == 1931
    assert str(props["Residential Units"].dtype) == "Int64"


def _raw_fixture():
    hpd = pd.DataFrame({
        "BBL": [4000067501, 4999999999], "InspectionDate": ["2025-01-02", "2025-01-01"],
        "NOVDescription": ["heat", "paint"], "ViolationID": [1, 2],
        "ViolationStatus": ["Open", "Close"],
    })
    dob = pd.DataFrame({
        "BBL": ["4000067501"], "Issued Date": ["2024-05-01"], "Job Description": ["shed"],
        "Work Permit": ["Q001"], "Permit Status": ["Issued"], "Expired Date": ["2025-05-01"],
    })
    oath = pd.DataFrame({
        "Violation Location (Borough)": ["QUEENS"], "Violation Location (Block No.)": [6],
        "Violation Location (Lot No.)": [7501], "Violation Date": ["2024-01-01"],
        "Violation Details": ["dirty sidewalk"], "Compliance Status": ["Paid"],
    })
    c311 = pd.DataFrame({
        "BBL": [4000067501.0], "Created Date": ["not a date"],
        "Problem (formerly Complaint Type)": ["HEAT/HOT WATER"], "Unique Key": [9],
        "Status": ["Closed"],
    })
    return {"HPD": hpd, "DOB": dob, "OATH": oath, "311": c311}


def test_build_events_filters_and_sorts():
    events = build_events(_raw_fixture(), EVENT_SOURCES, {"4000067501"})
    assert list(events.columns) == EVENT_COLUMNS
    # 4999999999 not in PLUTO and the 311 row has an unparseable date: both dropped.
    assert events["Source"].tolist() == ["OATH", "DOB", "HPD"]
    assert events["Record ID"].tolist()[1:] == ["Q001", "1"]
    assert pd.isna(events.loc[0, "Record ID"])
    assert events.loc[1, "Expiration Date"] == pd.Timestamp("2025-05-01")


def test_build_main_end_to_end(tmp_path):
    raw = _raw_fixture()
    for spec in EVENT_SOURCES:
        raw[spec.source].to_csv(tmp_path / spec.filename, index=False)
    pd.DataFrame({"BBL": [4000067501.0], "Address": ["A"], "Borough": ["QN"],
                  "LandUse": ["04"], "YearBuilt": [1931], "UnitsRes": [1],
                  "NumFloors": [2]}).to_csv(tmp_path / PLUTO_FILE, index=False)
    build.main(tmp_path)
    events = pd.read_csv(tmp_path / build.EVENTS_OUT, dtype={"BBL": str})
    assert len(events) == 3 and set(events["BBL"]) == {"4000067501"}


def test_missing_data_dir_gives_actionable_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="Google Drive"):
        build.main(tmp_path)
