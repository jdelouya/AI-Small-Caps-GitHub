from __future__ import annotations

import pandas as pd
import pytest

from tests.data.conftest import BarsFactory
from trading.data.schema import (
    BAR_COLUMNS,
    KEY_COLUMNS,
    SchemaError,
    Timeframe,
    empty_bars,
    normalize_bars,
    validate_schema,
)


def test_valid_daily_and_minute_frames_pass(make_bars: BarsFactory) -> None:
    validate_schema(make_bars(timeframe="1d"))
    validate_schema(make_bars(timeframe="1m"))


def test_column_order_and_key() -> None:
    assert BAR_COLUMNS[0] == "symbol"
    assert KEY_COLUMNS == ("symbol", "timeframe", "ts_utc")
    assert {t.value for t in Timeframe} == {"1d", "1m"}


def test_missing_column_rejected(make_bars: BarsFactory) -> None:
    with pytest.raises(SchemaError, match="missing"):
        validate_schema(make_bars().drop(columns=["volume"]))


def test_extra_column_rejected(make_bars: BarsFactory) -> None:
    df = make_bars()
    df["vwap"] = 1.0
    with pytest.raises(SchemaError, match="unexpected"):
        validate_schema(df)


def test_price_as_string_rejected(make_bars: BarsFactory) -> None:
    df = make_bars()
    df["close"] = df["close"].astype(str)
    with pytest.raises(SchemaError, match="close"):
        validate_schema(df)


def test_adjusted_must_be_bool(make_bars: BarsFactory) -> None:
    df = make_bars()
    df["adjusted"] = 1
    with pytest.raises(SchemaError, match="adjusted"):
        validate_schema(df)


def test_naive_timestamp_rejected(make_bars: BarsFactory) -> None:
    df = make_bars()
    df["ts_utc"] = df["ts_utc"].dt.tz_localize(None)
    with pytest.raises(SchemaError, match="ts_utc"):
        validate_schema(df)


def test_non_utc_timezone_rejected(make_bars: BarsFactory) -> None:
    df = make_bars()
    df["ts_utc"] = df["ts_utc"].dt.tz_convert("America/New_York")
    with pytest.raises(SchemaError, match="UTC"):
        validate_schema(df)


def test_non_utc_ingested_at_rejected(make_bars: BarsFactory) -> None:
    df = make_bars()
    df["ingested_at_utc"] = df["ingested_at_utc"].dt.tz_convert("Europe/Paris")
    with pytest.raises(SchemaError, match="ingested_at_utc"):
        validate_schema(df)


def test_unknown_timeframe_rejected(make_bars: BarsFactory) -> None:
    df = make_bars()
    df["timeframe"] = "5m"
    with pytest.raises(SchemaError, match="timeframe"):
        validate_schema(df)


def test_empty_bars_is_valid() -> None:
    df = empty_bars()
    assert list(df.columns) == list(BAR_COLUMNS)
    assert len(df) == 0
    validate_schema(df)


def test_normalize_sets_ns_utc_and_column_order(make_bars: BarsFactory) -> None:
    df = make_bars()[list(reversed(BAR_COLUMNS))]
    df["ts_utc"] = df["ts_utc"].astype("datetime64[us, UTC]")
    out = normalize_bars(df)
    assert list(out.columns) == list(BAR_COLUMNS)
    assert str(out["ts_utc"].dtype) == "datetime64[ns, UTC]"
    assert str(out["ingested_at_utc"].dtype) == "datetime64[ns, UTC]"
    validate_schema(out)


def test_validate_does_not_mutate(make_bars: BarsFactory) -> None:
    df = make_bars()
    before = df.copy()
    validate_schema(df)
    pd.testing.assert_frame_equal(df, before)
