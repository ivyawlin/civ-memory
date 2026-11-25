"""PLUTO -> properties table."""
import pandas as pd

from .bbl import clean_bbl

# PLUTO column (matched case-insensitively) -> output column
PLUTO_FIELDS = {
    "bbl": "BBL",
    "address": "Address",
    "borough": "Borough",
    "landuse": "Land Use",
    "yearbuilt": "Year Built",
    "unitsres": "Residential Units",
    "numfloors": "Number of Floors",
}
INT_COLS = ["Year Built", "Residential Units"]
NUMERIC_COLS = INT_COLS + ["Number of Floors"]


def build_properties(pluto: pd.DataFrame) -> pd.DataFrame:
    by_lower = {c.lower(): c for c in pluto.columns}
    props = pd.DataFrame(index=pluto.index)
    for original, new in PLUTO_FIELDS.items():
        col = by_lower.get(original)
        props[new] = pluto[col] if col else pd.NA

    props["BBL"] = clean_bbl(props["BBL"])
    props = props.dropna(subset=["BBL"])

    for col in NUMERIC_COLS:
        props[col] = pd.to_numeric(
            props[col].astype("string").str.replace(",", "", regex=False),
            errors="coerce",
        )
    for col in INT_COLS:
        props[col] = props[col].astype("Int64")
    return props.reset_index(drop=True)
