from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pandas as pd
import pytest
from pydantic import ValidationError

from tests.data.conftest import BarsFactory
from trading.data.provider import DataProvider, DataRequest, InMemoryProvider
from trading.data.schema import SchemaError, Timeframe, validate_schema

T0 = datetime(2024, 1, 1, tzinfo=UTC)
T1 = datetime(2024, 2, 1, tzinfo=UTC)


# --- DataRequest ---------------------------------------------------------------


def test_request_valid() -> None:
    req = DataRequest(symbol="abcd", timeframe=Timeframe.DAILY, start_utc=T0, end_utc=T1)
    assert req.symbol == "ABCD"
    assert req.timeframe is Timeframe.DAILY


def test_request_accepts_timeframe_string() -> None:
    req = DataRequest(symbol="ABCD", timeframe="1m", start_utc=T0, end_utc=T1)  # type: ignore[arg-type]
    assert req.timeframe is Timeframe.MINUTE


def test_request_rejects_naive_datetime() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        DataRequest(
            symbol="ABCD",
            timeframe=Timeframe.DAILY,
            start_utc=datetime(2024, 1, 1),
            end_utc=T1,
        )


def test_request_converts_aware_datetime_to_utc() -> None:
    paris = timezone(timedelta(hours=1))
    req = DataRequest(
        symbol="ABCD",
        timeframe=Timeframe.DAILY,
        start_utc=datetime(2024, 1, 1, 1, 0, tzinfo=paris),
        end_utc=T1,
    )
    assert req.start_utc == T0
    assert req.start_utc.utcoffset() == timedelta(0)


def test_request_rejects_start_not_before_end() -> None:
    with pytest.raises(ValidationError, match="start_utc"):
        DataRequest(symbol="ABCD", timeframe=Timeframe.DAILY, start_utc=T1, end_utc=T0)
    with pytest.raises(ValidationError, match="start_utc"):
        DataRequest(symbol="ABCD", timeframe=Timeframe.DAILY, start_utc=T0, end_utc=T0)


@pytest.mark.parametrize("bad", ["", "   ", "../etc", "AB/CD"])
def test_request_rejects_bad_symbol(bad: str) -> None:
    with pytest.raises(ValidationError):
        DataRequest(symbol=bad, timeframe=Timeframe.DAILY, start_utc=T0, end_utc=T1)


def test_request_is_immutable() -> None:
    req = DataRequest(symbol="ABCD", timeframe=Timeframe.DAILY, start_utc=T0, end_utc=T1)
    with pytest.raises(ValidationError):
        req.symbol = "XYZ"


# --- InMemoryProvider --------------------------------------------------------------


def _provider(make_bars: BarsFactory) -> InMemoryProvider:
    df = pd.concat(
        [
            make_bars(symbol="ABCD", timeframe="1d", n=10),
            make_bars(symbol="WXYZ", timeframe="1d", n=10),
            make_bars(symbol="ABCD", timeframe="1m", n=10),
        ],
        ignore_index=True,
    )
    return InMemoryProvider(df, name="synthetic", license="test-only")


def test_in_memory_provider_satisfies_protocol(make_bars: BarsFactory) -> None:
    provider = _provider(make_bars)
    assert isinstance(provider, DataProvider)
    assert provider.name == "synthetic"
    assert provider.license == "test-only"


def test_fetch_filters_symbol_timeframe_and_half_open_interval(make_bars: BarsFactory) -> None:
    provider = _provider(make_bars)
    # Daily bars: 2024-01-02 .. 2024-01-15 (10 weekdays)
    req = DataRequest(
        symbol="ABCD",
        timeframe=Timeframe.DAILY,
        start_utc=datetime(2024, 1, 3, tzinfo=UTC),
        end_utc=datetime(2024, 1, 5, tzinfo=UTC),
    )
    out = provider.fetch_bars(req)
    validate_schema(out)
    assert set(out["symbol"]) == {"ABCD"}
    assert set(out["timeframe"]) == {"1d"}
    # start inclusive, end exclusive
    assert list(out["ts_utc"]) == [
        pd.Timestamp("2024-01-03", tz="UTC"),
        pd.Timestamp("2024-01-04", tz="UTC"),
    ]


def test_fetch_returns_sorted_copy(make_bars: BarsFactory) -> None:
    provider = _provider(make_bars)
    req = DataRequest(symbol="ABCD", timeframe=Timeframe.DAILY, start_utc=T0, end_utc=T1)
    out = provider.fetch_bars(req)
    assert out["ts_utc"].is_monotonic_increasing
    out.loc[:, "close"] = -1.0
    again = provider.fetch_bars(req)
    assert (again["close"] > 0).all()


def test_fetch_no_match_returns_empty_valid_frame(make_bars: BarsFactory) -> None:
    provider = _provider(make_bars)
    req = DataRequest(symbol="NONE", timeframe=Timeframe.DAILY, start_utc=T0, end_utc=T1)
    out = provider.fetch_bars(req)
    assert len(out) == 0
    validate_schema(out)


def test_provider_rejects_invalid_frame(make_bars: BarsFactory) -> None:
    with pytest.raises(SchemaError):
        InMemoryProvider(make_bars().drop(columns=["close"]), name="x", license="y")
