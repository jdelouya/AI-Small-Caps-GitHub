"""Canonical OHLCV bar schema shared by providers, storage and quality checks.

Conventions (validated by John, jalon 1 / step 1):
- ``ts_utc`` is the bar START, tz-aware UTC.
- Daily bars are stamped at 00:00 UTC of the New York session date
  (provider adapters must convert to this convention).
- Unique key: (symbol, timeframe, ts_utc).
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Final

import pandas as pd


class Timeframe(StrEnum):
    DAILY = "1d"
    MINUTE = "1m"


class SchemaError(ValueError):
    """Raised when a frame does not match the canonical bar schema."""


STRING_COLUMNS: Final = ("symbol", "timeframe", "source")
DATETIME_COLUMNS: Final = ("ts_utc", "ingested_at_utc")
PRICE_COLUMNS: Final = ("open", "high", "low", "close")
FLOAT_COLUMNS: Final = (*PRICE_COLUMNS, "volume")
BOOL_COLUMNS: Final = ("adjusted",)

BAR_COLUMNS: Final = (
    "symbol",
    "ts_utc",
    "timeframe",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "adjusted",
    "source",
    "ingested_at_utc",
)
KEY_COLUMNS: Final = ("symbol", "timeframe", "ts_utc")

_UTC_NS: Final = pd.DatetimeTZDtype(unit="ns", tz="UTC")

# Letters/digits first, then letters, digits, '.', '_', '#', '-'.
# Broker CFD symbols may carry suffixes (e.g. ".US"): exact MT5 naming NOT VERIFIED.
_SYMBOL_RE: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._#\-]{0,31}$")


def validate_symbol(symbol: str) -> str:
    """Return ``symbol`` if safe for use in file paths; raise ``ValueError`` otherwise."""
    if not _SYMBOL_RE.fullmatch(symbol):
        raise ValueError(f"invalid symbol {symbol!r}")
    return symbol


def _is_utc(dtype: object) -> bool:
    return isinstance(dtype, pd.DatetimeTZDtype) and str(dtype.tz) == "UTC"


def validate_schema(df: pd.DataFrame) -> None:
    """Check columns and dtypes. Never modifies ``df``. Raises ``SchemaError``."""
    columns = set(df.columns)
    missing = [c for c in BAR_COLUMNS if c not in columns]
    if missing:
        raise SchemaError(f"missing columns: {missing}")
    extra = sorted(str(c) for c in columns - set(BAR_COLUMNS))
    if extra:
        raise SchemaError(f"unexpected columns: {extra}")

    for col in STRING_COLUMNS:
        series = df[col]
        if not (pd.api.types.is_string_dtype(series.dtype) or series.dtype == object):
            raise SchemaError(f"column {col!r} must be string, got {series.dtype}")
        if len(series) and not series.map(lambda v: isinstance(v, str)).all():
            raise SchemaError(f"column {col!r} must contain only strings")

    for col in DATETIME_COLUMNS:
        dtype = df[col].dtype
        if not _is_utc(dtype):
            raise SchemaError(f"column {col!r} must be tz-aware UTC datetime, got {dtype}")

    for col in FLOAT_COLUMNS:
        if not pd.api.types.is_float_dtype(df[col].dtype):
            raise SchemaError(f"column {col!r} must be float, got {df[col].dtype}")

    for col in BOOL_COLUMNS:
        if not pd.api.types.is_bool_dtype(df[col].dtype):
            raise SchemaError(f"column {col!r} must be bool, got {df[col].dtype}")

    allowed = {t.value for t in Timeframe}
    unknown = sorted(set(df["timeframe"]) - allowed)
    if unknown:
        raise SchemaError(f"column 'timeframe' has unknown values: {unknown}")


def normalize_bars(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy with canonical column order and dtypes (datetimes as ns UTC).

    Validates first, so it never silently fixes a naive or non-UTC timestamp.
    """
    validate_schema(df)
    out = df.loc[:, list(BAR_COLUMNS)].copy()
    for col in DATETIME_COLUMNS:
        out[col] = out[col].astype(_UTC_NS)
    for col in FLOAT_COLUMNS:
        out[col] = out[col].astype("float64")
    out["adjusted"] = out["adjusted"].astype(bool)
    for col in STRING_COLUMNS:
        out[col] = out[col].astype("str")
    return out


def empty_bars() -> pd.DataFrame:
    """An empty frame that satisfies the schema."""
    return pd.DataFrame(
        {
            "symbol": pd.Series([], dtype="str"),
            "ts_utc": pd.Series([], dtype=_UTC_NS),
            "timeframe": pd.Series([], dtype="str"),
            "open": pd.Series([], dtype="float64"),
            "high": pd.Series([], dtype="float64"),
            "low": pd.Series([], dtype="float64"),
            "close": pd.Series([], dtype="float64"),
            "volume": pd.Series([], dtype="float64"),
            "adjusted": pd.Series([], dtype=bool),
            "source": pd.Series([], dtype="str"),
            "ingested_at_utc": pd.Series([], dtype=_UTC_NS),
        }
    )
