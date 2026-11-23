"""Raw agency datasets -> flat events table.

Slated for replacement by per-dataset versioned tables; kept so the current
database can still be rebuilt.
"""
from typing import Iterable, Mapping

import pandas as pd

from .bbl import clean_bbl
from .sources import EventSource

EVENT_COLUMNS = [
    "BBL", "Event Date", "Source", "Event Type",
    "Description", "Record ID", "Status", "Expiration Date",
]


def events_from_source(df: pd.DataFrame, spec: EventSource) -> pd.DataFrame:
    return pd.DataFrame({
        "BBL": clean_bbl(spec.bbl(df)),
        "Event Date": pd.to_datetime(df[spec.date_col], errors="coerce"),
        "Source": spec.source,
        "Event Type": spec.event_type,
        "Description": df[spec.desc_col],
        "Record ID": (
            df[spec.id_col].astype("string") if spec.id_col
            else pd.Series(pd.NA, index=df.index, dtype="string")
        ),
        "Status": df[spec.status_col],
        "Expiration Date": (
            pd.to_datetime(df[spec.expiry_col], errors="coerce")
            if spec.expiry_col else pd.NaT
        ),
    }, columns=EVENT_COLUMNS)


def build_events(
    raw: Mapping[str, pd.DataFrame],
    specs: Iterable[EventSource],
    valid_bbls: set,
) -> pd.DataFrame:
    """Combine sources, keeping rows with a parseable date and a BBL in valid_bbls."""
    events = pd.concat(
        [events_from_source(raw[s.source], s) for s in specs], ignore_index=True
    )
    keep = events["BBL"].isin(valid_bbls) & events["Event Date"].notna()
    return (
        events[keep]
        .sort_values(["BBL", "Event Date"], kind="stable")
        .reset_index(drop=True)
    )
