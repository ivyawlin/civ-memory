"""BBL (borough-block-lot) normalization: the cross-agency join key."""
import pandas as pd

QUEENS = "4"


def clean_bbl(series: pd.Series) -> pd.Series:
    """Normalize to a 10-digit string; anything not shaped like a BBL becomes NA.

    Handles values read as floats (e.g. "4000067501.0").
    """
    s = series.astype("string").str.strip().str.replace(r"\.0$", "", regex=True)
    return s.where(s.str.fullmatch(r"[1-5]\d{9}"))


def bbl_from_block_lot(
    borough_name: pd.Series, block: pd.Series, lot: pd.Series
) -> pd.Series:
    """Build Queens BBLs from separate block/lot columns (OATH has no BBL column).

    Rows outside Queens or with out-of-range or non-integer block/lot get NA.
    """
    block = pd.to_numeric(block, errors="coerce")
    lot = pd.to_numeric(lot, errors="coerce")
    valid = (
        block.between(1, 99999)
        & lot.between(1, 9999)
        & (block % 1 == 0)
        & (lot % 1 == 0)
        & borough_name.eq("QUEENS")
    )
    out = pd.Series(pd.NA, index=block.index, dtype="string")
    out[valid] = (
        QUEENS
        + block[valid].astype(int).astype(str).str.zfill(5)
        + lot[valid].astype(int).astype(str).str.zfill(4)
    )
    return out
