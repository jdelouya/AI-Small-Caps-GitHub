"""In-sample / out-of-sample split by time (never random for time series)."""

from __future__ import annotations

from datetime import datetime

import pandas as pd


def split_at(bars: pd.DataFrame, cutoff_utc: datetime) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (bars before cutoff, bars at/after cutoff), each sorted by time.

    Choose parameters on the first part only; evaluate once on the second.
    """
    if cutoff_utc.tzinfo is None or cutoff_utc.utcoffset() is None:
        raise ValueError("cutoff_utc must be timezone-aware")
    cut = pd.Timestamp(cutoff_utc).tz_convert("UTC")
    ordered = bars.sort_values(["ts_utc", "symbol"], kind="stable")
    before = ordered.loc[ordered["ts_utc"] < cut].reset_index(drop=True)
    after = ordered.loc[ordered["ts_utc"] >= cut].reset_index(drop=True)
    return before, after
