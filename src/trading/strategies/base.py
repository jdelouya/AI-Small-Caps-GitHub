"""Strategy interface and signal schema.

A signal at ``ts_utc`` may only use data available at the CLOSE of the bar starting
at ``ts_utc``. The backtest engine executes it no earlier than the next bar.
Signals are long-only entry intents with a mandatory stop (CLAUDE.md rule 4).
"""

from __future__ import annotations

from typing import Final, Protocol, runtime_checkable

import pandas as pd

SIGNAL_COLUMNS: Final = ("symbol", "ts_utc", "limit_price", "stop_price", "take_profit")


@runtime_checkable
class Strategy(Protocol):
    @property
    def name(self) -> str: ...

    def generate_signals(self, bars: pd.DataFrame) -> pd.DataFrame: ...


def empty_signals() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "symbol": pd.Series([], dtype="str"),
            "ts_utc": pd.Series([], dtype=pd.DatetimeTZDtype(unit="ns", tz="UTC")),
            "limit_price": pd.Series([], dtype="float64"),
            "stop_price": pd.Series([], dtype="float64"),
            "take_profit": pd.Series([], dtype="float64"),
        }
    )


def validate_signals(signals: pd.DataFrame) -> None:
    """Raise ``ValueError`` if the frame is not a valid signal frame."""
    missing = [c for c in SIGNAL_COLUMNS if c not in signals.columns]
    if missing:
        raise ValueError(f"signals: missing columns {missing}")
    dtype = signals["ts_utc"].dtype
    if not (isinstance(dtype, pd.DatetimeTZDtype) and str(dtype.tz) == "UTC"):
        raise ValueError(f"signals: ts_utc must be tz-aware UTC, got {dtype}")
    if signals.empty:
        return
    limit, stop, target = (signals[c] for c in ("limit_price", "stop_price", "take_profit"))
    if limit.isna().any() or stop.isna().any():
        raise ValueError("signals: limit_price and stop_price are mandatory")
    if (limit <= 0).any() or (stop <= 0).any():
        raise ValueError("signals: prices must be > 0")
    if (stop >= limit).any():
        raise ValueError("signals: stop_price must be below limit_price (long only)")
    if (target.notna() & (target <= limit)).any():
        raise ValueError("signals: take_profit must be above limit_price")
