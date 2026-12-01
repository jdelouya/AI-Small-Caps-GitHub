"""Shared synthetic minute-bar builder for backtest and strategy tests."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import pandas as pd
import pytest

OHLC = tuple[float, float, float, float]
MinuteBarsFactory = Callable[..., pd.DataFrame]

# 2024-01-02 14:30 UTC == 09:30 America/New_York (EST)
SESSION_OPEN_UTC = "2024-01-02 14:30"


def _minute_bars(
    rows: Sequence[OHLC],
    start: str = SESSION_OPEN_UTC,
    symbol: str = "ABCD",
    volume: float = 1000.0,
) -> pd.DataFrame:
    """One minute bar per (open, high, low, close) row, starting at ``start`` (UTC)."""
    n = len(rows)
    ts = pd.date_range(pd.Timestamp(start, tz="UTC"), periods=n, freq="min")
    return pd.DataFrame(
        {
            "symbol": [symbol] * n,
            "ts_utc": ts,
            "timeframe": ["1m"] * n,
            "open": [float(r[0]) for r in rows],
            "high": [float(r[1]) for r in rows],
            "low": [float(r[2]) for r in rows],
            "close": [float(r[3]) for r in rows],
            "volume": [volume] * n,
            "adjusted": [True] * n,
            "source": ["synthetic"] * n,
            "ingested_at_utc": [pd.Timestamp("2024-06-01", tz="UTC")] * n,
        }
    )


def flat_rows(n: int, price: float = 10.0) -> list[OHLC]:
    """n quiet bars around ``price`` (high/low +-0.01)."""
    return [(price, price + 0.01, price - 0.01, price)] * n


@pytest.fixture
def minute_bars() -> MinuteBarsFactory:
    return _minute_bars
