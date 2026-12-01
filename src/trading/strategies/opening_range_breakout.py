"""Opening-range breakout (ORB) on minute bars.

HYPOTHESIS, not a proven edge. Rule:
- Opening range = the first ``range_minutes`` regular-session bars (09:30 NY onward).
- Signal on the FIRST later bar whose close is above the range high (one per symbol/day).
- Limit = that close; stop = range low; take profit = limit + reward_risk * (limit - stop).

Only completed bars up to the signal bar are used (no look-ahead). A day whose range
is incomplete (missing bars) produces no signal (fail-closed).
"""

from __future__ import annotations

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from trading.data.quality import DataQualityError, check_bars
from trading.data.schema import Timeframe, validate_schema
from trading.data.session import (
    SESSION_CLOSE_MIN,
    SESSION_OPEN_MIN,
    in_regular_session,
    minutes_since_midnight_ny,
    session_date,
)
from trading.strategies.base import SIGNAL_COLUMNS, empty_signals

_SESSION_LENGTH = SESSION_CLOSE_MIN - SESSION_OPEN_MIN


class OrbParams(BaseModel):
    model_config = ConfigDict(frozen=True)

    range_minutes: int = Field(default=15, ge=1, le=_SESSION_LENGTH - 1)
    reward_risk: float = Field(default=2.0, gt=0)


class OpeningRangeBreakout:
    def __init__(self, params: OrbParams | None = None) -> None:
        self.params = params or OrbParams()

    @property
    def name(self) -> str:
        return "opening_range_breakout"

    def generate_signals(self, bars: pd.DataFrame) -> pd.DataFrame:
        if bars.empty:
            return empty_signals()
        validate_schema(bars)
        if (bars["timeframe"] != Timeframe.MINUTE).any():
            raise ValueError("opening range breakout needs minute bars")
        report = check_bars(bars)
        if not report.ok:  # fail-closed: no signal from broken data
            raise DataQualityError(report)

        b = bars.loc[in_regular_session(bars["ts_utc"])].copy()
        b["minute_of_session"] = minutes_since_midnight_ny(b["ts_utc"]) - SESSION_OPEN_MIN
        b["session"] = session_date(b["ts_utc"])
        b = b.sort_values(["symbol", "ts_utc"], kind="stable")

        n = self.params.range_minutes
        rows: list[dict[str, object]] = []
        for (symbol, _), day in b.groupby(["symbol", "session"], sort=True):
            in_range = day["minute_of_session"] < n
            opening = day.loc[in_range]
            if len(opening) < n:  # incomplete range: do not guess
                continue
            range_high = float(opening["high"].max())
            range_low = float(opening["low"].min())
            after = day.loc[~in_range]
            breakout = after.loc[after["close"] > range_high]
            if breakout.empty:
                continue
            first = breakout.iloc[0]
            limit = float(first["close"])
            rows.append(
                {
                    "symbol": str(symbol),
                    "ts_utc": first["ts_utc"],
                    "limit_price": limit,
                    "stop_price": range_low,
                    "take_profit": limit + self.params.reward_risk * (limit - range_low),
                }
            )

        if not rows:
            return empty_signals()
        out = pd.DataFrame(rows, columns=list(SIGNAL_COLUMNS))
        out["ts_utc"] = out["ts_utc"].astype(pd.DatetimeTZDtype(unit="ns", tz="UTC"))
        return out.sort_values(["ts_utc", "symbol"], kind="stable").reset_index(drop=True)
