"""Opening-range breakout: a HYPOTHESIS to test, not a proven edge."""

from __future__ import annotations

import pandas as pd
import pytest
from pydantic import ValidationError

from tests.conftest import OHLC, MinuteBarsFactory, flat_rows
from trading.strategies.base import SIGNAL_COLUMNS, Strategy, validate_signals
from trading.strategies.opening_range_breakout import OpeningRangeBreakout, OrbParams

STRAT = OpeningRangeBreakout(OrbParams(range_minutes=15, reward_risk=2.0))


def _day_rows() -> list[OHLC]:
    """15 range bars (high 10.01 / low 9.99), a non-breakout bar, then a breakout."""
    return [
        *flat_rows(15),  # bars 0-14: opening range 09:30-09:44 NY
        (10.0, 10.01, 9.99, 10.005),  # bar 15: closes inside the range
        (10.0, 10.25, 10.0, 10.2),  # bar 16: closes above range high -> signal
        (10.2, 10.5, 10.1, 10.4),  # bar 17: another breakout, ignored (1 per day)
        *flat_rows(5, 10.4),
    ]


def test_satisfies_protocol() -> None:
    assert isinstance(STRAT, Strategy)
    assert STRAT.name == "opening_range_breakout"


def test_signal_on_first_close_above_range(minute_bars: MinuteBarsFactory) -> None:
    bars = minute_bars(_day_rows())
    sig = STRAT.generate_signals(bars)
    validate_signals(sig)
    assert list(sig.columns) == list(SIGNAL_COLUMNS)
    assert len(sig) == 1
    s = sig.iloc[0]
    assert s["ts_utc"] == bars.loc[16, "ts_utc"]
    assert s["limit_price"] == pytest.approx(10.2)
    assert s["stop_price"] == pytest.approx(9.99)
    assert s["take_profit"] == pytest.approx(10.2 + 2.0 * (10.2 - 9.99))


def test_no_signal_inside_range_window(minute_bars: MinuteBarsFactory) -> None:
    rows = _day_rows()
    rows[5] = (10.0, 10.3, 10.0, 10.3)  # spike during the range: part of the range
    bars = minute_bars(rows)
    sig = STRAT.generate_signals(bars)
    # range high is now 10.3, bar 16 closes 10.2 (< 10.3); bar 17 closes 10.4 -> signal
    assert len(sig) == 1
    assert sig.iloc[0]["ts_utc"] == bars.loc[17, "ts_utc"]


def test_no_look_ahead(minute_bars: MinuteBarsFactory) -> None:
    bars = minute_bars(_day_rows())
    full = STRAT.generate_signals(bars)
    truncated = STRAT.generate_signals(bars.iloc[:17].copy())  # data up to signal bar
    pd.testing.assert_frame_equal(full, truncated)
    altered = bars.copy()
    altered.loc[17:, ["open", "high", "low", "close"]] = 5.0  # change only the future
    pd.testing.assert_frame_equal(STRAT.generate_signals(altered), full)


def test_incomplete_range_gives_no_signal(minute_bars: MinuteBarsFactory) -> None:
    bars = minute_bars(_day_rows()).drop(index=[3]).reset_index(drop=True)
    assert STRAT.generate_signals(bars).empty


def test_premarket_bars_ignored(minute_bars: MinuteBarsFactory) -> None:
    pre = minute_bars([(10.0, 50.0, 9.0, 10.0)] * 3, start="2024-01-02 14:00")  # 09:00 NY
    bars = pd.concat([pre, minute_bars(_day_rows())], ignore_index=True)
    sig = STRAT.generate_signals(bars)
    assert len(sig) == 1
    assert sig.iloc[0]["stop_price"] == pytest.approx(9.99)


def test_dst_summer_session(minute_bars: MinuteBarsFactory) -> None:
    bars = minute_bars(_day_rows(), start="2024-07-01 13:30")  # 09:30 EDT
    sig = STRAT.generate_signals(bars)
    assert sig.iloc[0]["ts_utc"] == pd.Timestamp("2024-07-01 13:46", tz="UTC")


def test_one_signal_per_symbol_per_day(minute_bars: MinuteBarsFactory) -> None:
    d1 = minute_bars(_day_rows())
    d2 = minute_bars(_day_rows(), start="2024-01-03 14:30")
    other = minute_bars(_day_rows(), symbol="WXYZ")
    sig = STRAT.generate_signals(pd.concat([d1, d2, other], ignore_index=True))
    assert len(sig) == 3
    assert sorted(sig["symbol"]) == ["ABCD", "ABCD", "WXYZ"]


def test_bars_with_quality_errors_refused(minute_bars: MinuteBarsFactory) -> None:
    from trading.data.quality import DataQualityError

    bars = minute_bars(_day_rows())
    bars.loc[2, "low"] = -1.0
    with pytest.raises(DataQualityError):
        STRAT.generate_signals(bars)


def test_empty_bars_give_empty_signals(minute_bars: MinuteBarsFactory) -> None:
    sig = STRAT.generate_signals(minute_bars([]))
    assert sig.empty
    validate_signals(sig)


@pytest.mark.parametrize(
    "kwargs", [{"range_minutes": 0}, {"range_minutes": 400}, {"reward_risk": 0.0}]
)
def test_invalid_params(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValidationError):
        OrbParams(**kwargs)  # type: ignore[arg-type]


def test_validate_signals_rejects_bad_frames() -> None:
    bad = pd.DataFrame(
        {
            "symbol": ["ABCD"],
            "ts_utc": [pd.Timestamp("2024-01-02 15:00")],  # naive
            "limit_price": [10.0],
            "stop_price": [9.0],
            "take_profit": [11.0],
        }
    )
    with pytest.raises(ValueError, match="UTC"):
        validate_signals(bad)
    with pytest.raises(ValueError, match="missing"):
        validate_signals(bad.drop(columns=["stop_price"]))
