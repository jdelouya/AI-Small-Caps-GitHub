"""Provider-agnostic market-data interface.

Real adapters (Alpaca, Polygon/Massive, MT5 history...) come later; each must return
frames that satisfy ``trading.data.schema``. No network code lives here.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol, runtime_checkable

import pandas as pd
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from trading.data.schema import Timeframe, empty_bars, normalize_bars, validate_symbol


class DataRequest(BaseModel):
    """Half-open interval request: ``start_utc <= ts_utc < end_utc``."""

    model_config = ConfigDict(frozen=True)

    symbol: str
    timeframe: Timeframe
    start_utc: datetime
    end_utc: datetime

    @field_validator("symbol")
    @classmethod
    def _check_symbol(cls, value: str) -> str:
        return validate_symbol(value.strip().upper())

    @field_validator("start_utc", "end_utc")
    @classmethod
    def _check_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("datetime must be timezone-aware (naive datetimes are ambiguous)")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def _check_order(self) -> DataRequest:
        if self.start_utc >= self.end_utc:
            raise ValueError("start_utc must be strictly before end_utc")
        return self


@runtime_checkable
class DataProvider(Protocol):
    """Anything that can return canonical bars for a request."""

    @property
    def name(self) -> str: ...

    @property
    def license(self) -> str: ...

    def fetch_bars(self, request: DataRequest) -> pd.DataFrame: ...


class InMemoryProvider:
    """Serves bars from a DataFrame. Used for tests and offline replay."""

    def __init__(self, bars: pd.DataFrame, *, name: str, license: str) -> None:
        self._bars = normalize_bars(bars)  # raises SchemaError on invalid input
        self._name = name
        self._license = license

    @property
    def name(self) -> str:
        return self._name

    @property
    def license(self) -> str:
        return self._license

    def fetch_bars(self, request: DataRequest) -> pd.DataFrame:
        bars = self._bars
        start = pd.Timestamp(request.start_utc)
        end = pd.Timestamp(request.end_utc)
        mask = (
            (bars["symbol"] == request.symbol)
            & (bars["timeframe"] == request.timeframe.value)
            & (bars["ts_utc"] >= start)
            & (bars["ts_utc"] < end)
        )
        out = bars.loc[mask]
        if out.empty:
            return empty_bars()
        return out.sort_values("ts_utc", kind="stable").reset_index(drop=True).copy()
