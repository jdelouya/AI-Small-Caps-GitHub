"""In-sample / out-of-sample split by time (never random for time series)."""

from __future__ import annotations

from datetime import date

import pandas as pd

from trading.data.session import session_date


def split_at(bars: pd.DataFrame, first_oos_session: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (sessions before ``first_oos_session``, sessions from it on), sorted by time.

    The cut is on the New York session date, so a trading day is never split.
    Choose parameters on the first part only; evaluate once on the second.
    """
    ordered = bars.sort_values(["ts_utc", "symbol"], kind="stable")
    in_sample = session_date(ordered["ts_utc"]) < first_oos_session
    before = ordered.loc[in_sample].reset_index(drop=True)
    after = ordered.loc[~in_sample].reset_index(drop=True)
    return before, after
