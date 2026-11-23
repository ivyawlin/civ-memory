"""Build the SQL-ready CSVs.

    uv run python -m pipeline.build            # reads/writes data/
    CIV_DATA_DIR=/path uv run python -m pipeline.build
"""
from pathlib import Path

import pandas as pd

from .events import build_events
from .properties import build_properties
from .sources import DATA_DIR, EVENT_SOURCES, load_all

PROPERTIES_OUT = "civ_memory_properties_sql.csv"
EVENTS_OUT = "civ_memory_events_sql.csv"


def report(props: pd.DataFrame, events: pd.DataFrame) -> None:
    print(f"properties: {len(props):,} rows, "
          f"{props['BBL'].duplicated().sum()} duplicate BBLs")
    print(f"events:     {len(events):,} rows, "
          f"{events['Event Date'].min()} to {events['Event Date'].max()}")
    print(events["Source"].value_counts().to_string())


def main(data_dir: Path = DATA_DIR) -> None:
    raw = load_all(data_dir)
    props = build_properties(raw["PLUTO"])
    events = build_events(raw, EVENT_SOURCES, set(props["BBL"]))
    props.to_csv(Path(data_dir) / PROPERTIES_OUT, index=False)
    events.to_csv(Path(data_dir) / EVENTS_OUT, index=False)
    report(props, events)


if __name__ == "__main__":
    main()
