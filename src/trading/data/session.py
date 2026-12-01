"""US regular-session helpers (09:30-16:00 America/New_York, Mon-Fri).

NOT modelled (non vérifié, needs a documented exchange calendar): market holidays,
early closes (13:00), and the actual quoting hours of Libertex US CFDs.
"""

from __future__ import annotations

from typing import Any, Final, cast

import pandas as pd

NY_TZ: Final = "America/New_York"
SESSION_OPEN_MIN: Final = 9 * 60 + 30  # 09:30 local, inclusive (bar start)
SESSION_CLOSE_MIN: Final = 16 * 60  # 16:00 local, exclusive (last minute bar starts 15:59)


def minutes_since_midnight_ny(ts_utc: pd.Series) -> pd.Series:
    """Local New York minute of day of each UTC timestamp (DST handled)."""
    local = ts_utc.dt.tz_convert(NY_TZ)
    return cast("pd.Series[int]", local.dt.hour * 60 + local.dt.minute)


def session_date(ts_utc: pd.Series) -> pd.Series:
    """New York calendar date of each UTC timestamp."""
    return cast("pd.Series[Any]", ts_utc.dt.tz_convert(NY_TZ).dt.date)


def in_regular_session(ts_utc: pd.Series) -> pd.Series:
    """True when a bar starting at ``ts_utc`` lies inside the regular session."""
    local = ts_utc.dt.tz_convert(NY_TZ)
    minutes = local.dt.hour * 60 + local.dt.minute
    in_session = (
        (local.dt.day_of_week < 5) & (minutes >= SESSION_OPEN_MIN) & (minutes < SESSION_CLOSE_MIN)
    )
    return cast("pd.Series[bool]", in_session)
