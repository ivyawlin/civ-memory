"""Where each raw dataset lives and which of its columns feed the events table.

Raw CSVs are exported from NYC Open Data (Queens, 2023-11-19 to 2026-11-19)
and shared via Google Drive; they are not in git.
"""
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Optional

import pandas as pd

from .bbl import bbl_from_block_lot

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("CIV_DATA_DIR", REPO_ROOT / "data"))

PLUTO_FILE = "pluto_queens_2026.csv"


@dataclass(frozen=True)
class EventSource:
    source: str  # value written to events.source
    event_type: str
    filename: str
    date_col: str
    desc_col: str
    id_col: Optional[str]
    status_col: str
    expiry_col: Optional[str] = None
    # Returns the raw BBL column; default reads the dataset's "BBL" column.
    bbl: Callable[[pd.DataFrame], pd.Series] = lambda df: df["BBL"]


EVENT_SOURCES = [
    EventSource(
        source="HPD",
        event_type="Housing Violation",  # dataset wvxf-dwi5
        filename="hpd_violations_queens_2023_2026.csv",
        date_col="InspectionDate",
        desc_col="NOVDescription",
        id_col="ViolationID",
        status_col="ViolationStatus",
    ),
    EventSource(
        source="DOB",
        event_type="Sidewalk Shed Permit",  # dataset rbx6-tga4, Work Type = Sidewalk Shed
        filename="dob_sidewalk_sheds_queens_2023_2026.csv",
        date_col="Issued Date",
        desc_col="Job Description",
        id_col="Work Permit",
        status_col="Permit Status",
        expiry_col="Expired Date",
    ),
    EventSource(
        source="OATH",
        event_type="Sanitation Summons",  # dataset r78k-82m3
        filename="oath_dsny_summonses_queens_2023_2026.csv",
        date_col="Violation Date",
        desc_col="Violation Details",
        id_col=None,
        status_col="Compliance Status",
        bbl=lambda df: bbl_from_block_lot(
            df["Violation Location (Borough)"],
            df["Violation Location (Block No.)"],
            df["Violation Location (Lot No.)"],
        ),
    ),
    EventSource(
        source="311",
        event_type="Heat Complaint",  # dataset erm2-nwe9
        filename="311_heat_sanitation_queens_2023_2026.csv",
        date_col="Created Date",
        desc_col="Problem (formerly Complaint Type)",
        id_col="Unique Key",
        status_col="Status",
    ),
]


def read_csv(filename: str, data_dir: Path = DATA_DIR) -> pd.DataFrame:
    path = Path(data_dir) / filename
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found. Download raw_data/ from the Google Drive link in "
            "README.md into data/, or set CIV_DATA_DIR."
        )
    return pd.read_csv(path, low_memory=False)


def load_all(data_dir: Path = DATA_DIR) -> Dict[str, pd.DataFrame]:
    """Load PLUTO plus every event source, keyed by source name ("PLUTO", "HPD", ...)."""
    frames = {"PLUTO": read_csv(PLUTO_FILE, data_dir)}
    for spec in EVENT_SOURCES:
        frames[spec.source] = read_csv(spec.filename, data_dir)
    return frames
