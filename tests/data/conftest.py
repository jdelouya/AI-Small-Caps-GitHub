"""Synthetic OHLCV fixtures. No network, tiny frames."""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd
import pytest

BarsFactory = Callable[..., pd.DataFrame]


def _make_bars(
    symbol: str = "ABCD",
    timeframe: str = "1d",
    start: str | None = None,
    n: int = 5,
    source: str = "synthetic",
) -> pd.DataFrame:
    """Build a valid bar frame.

    Daily bars: one per weekday at 00:00 UTC (convention: date of the NY session).
    Minute bars: consecutive minutes starting at the regular-session open.
    """
    if timeframe == "1d":
        first = pd.Timestamp(start or "2024-01-02", tz="UTC")
        ts = pd.bdate_range(first, periods=n, tz="UTC")
    elif timeframe == "1m":
        # 2024-01-02 14:30 UTC == 09:30 America/New_York (EST, UTC-5)
        first = pd.Timestamp(start or "2024-01-02 14:30", tz="UTC")
        ts = pd.date_range(first, periods=n, freq="min", tz="UTC")
    else:
        raise ValueError(timeframe)

    close = [10.0 + 0.1 * i for i in range(n)]
    open_ = [c - 0.05 for c in close]
    return pd.DataFrame(
        {
            "symbol": [symbol] * n,
            "ts_utc": ts,
            "timeframe": [timeframe] * n,
            "open": open_,
            "high": [c + 0.1 for c in close],
            "low": [o - 0.1 for o in open_],
            "close": close,
            "volume": [1000.0] * n,
            "adjusted": [True] * n,
            "source": [source] * n,
            "ingested_at_utc": [pd.Timestamp("2024-06-01 12:00", tz="UTC")] * n,
        }
    )


@pytest.fixture
def make_bars() -> BarsFactory:
    return _make_bars
