from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tests.data.conftest import BarsFactory
from trading.data.quality import QualityConfig, Severity, check_bars


def _checks(df: pd.DataFrame, config: QualityConfig | None = None) -> dict[str, Severity]:
    report = check_bars(df, config) if config else check_bars(df)
    return {issue.check: issue.severity for issue in report.issues}


# --- clean data -----------------------------------------------------------------


@pytest.mark.parametrize("timeframe", ["1d", "1m"])
def test_clean_frame_has_no_issue(make_bars: BarsFactory, timeframe: str) -> None:
    report = check_bars(make_bars(timeframe=timeframe, n=20))
    assert report.ok
    assert report.issues == []
    assert report.rows_checked == 20


def test_check_does_not_mutate_input(make_bars: BarsFactory) -> None:
    df = make_bars()
    df.loc[2, "close"] = np.nan
    before = df.copy()
    check_bars(df)
    pd.testing.assert_frame_equal(df, before)


def test_empty_frame_is_ok(make_bars: BarsFactory) -> None:
    report = check_bars(make_bars().iloc[0:0])
    assert report.ok
    assert report.rows_checked == 0


# --- schema failure is reported, not raised (fail-closed) --------------------------


def test_schema_failure_reported_as_error(make_bars: BarsFactory) -> None:
    report = check_bars(make_bars().drop(columns=["open"]))
    assert not report.ok
    assert _checks(make_bars().drop(columns=["open"])) == {"schema": Severity.ERROR}


# --- row-level errors -----------------------------------------------------------------


def test_missing_value_is_error(make_bars: BarsFactory) -> None:
    df = make_bars()
    df.loc[1, "volume"] = np.nan
    report = check_bars(df)
    assert not report.ok
    issue = next(i for i in report.issues if i.check == "missing_value")
    assert issue.severity is Severity.ERROR
    assert issue.symbol == "ABCD"
    assert issue.ts_utc == df.loc[1, "ts_utc"]
    assert "volume" in issue.detail


def test_non_positive_price_is_error(make_bars: BarsFactory) -> None:
    df = make_bars()
    df.loc[0, ["open", "low"]] = [0.0, 0.0]
    assert _checks(df).get("non_positive_price") is Severity.ERROR


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("high", 9.0),  # high below open/close
        ("low", 11.0),  # low above open/close
    ],
)
def test_ohlc_inconsistency_is_error(make_bars: BarsFactory, column: str, value: float) -> None:
    df = make_bars()
    df.loc[0, column] = value
    assert _checks(df).get("ohlc_inconsistent") is Severity.ERROR


def test_negative_volume_is_error(make_bars: BarsFactory) -> None:
    df = make_bars()
    df.loc[0, "volume"] = -1.0
    assert _checks(df).get("negative_volume") is Severity.ERROR


def test_zero_volume_is_warning(make_bars: BarsFactory) -> None:
    df = make_bars()
    df.loc[0, "volume"] = 0.0
    report = check_bars(df)
    assert report.ok
    assert _checks(df) == {"zero_volume": Severity.WARNING}


def test_duplicate_key_is_error(make_bars: BarsFactory) -> None:
    df = make_bars()
    df = pd.concat([df, df.iloc[[2]]], ignore_index=True)
    checks = _checks(df)
    assert checks.get("duplicate_key") is Severity.ERROR


def test_unsorted_is_warning(make_bars: BarsFactory) -> None:
    df = make_bars().iloc[::-1].reset_index(drop=True)
    checks = _checks(df)
    assert checks.get("unsorted") is Severity.WARNING
    # sorting must not create spurious gaps or jumps
    assert set(checks) == {"unsorted"}


# --- timestamps and sessions --------------------------------------------------------


def test_daily_bar_not_at_midnight_is_error(make_bars: BarsFactory) -> None:
    df = make_bars()
    df.loc[0, "ts_utc"] = df.loc[0, "ts_utc"] + pd.Timedelta(hours=5)
    assert _checks(df).get("misaligned_timestamp") is Severity.ERROR


def test_minute_bar_with_seconds_is_error(make_bars: BarsFactory) -> None:
    df = make_bars(timeframe="1m")
    df.loc[0, "ts_utc"] = df.loc[0, "ts_utc"] + pd.Timedelta(seconds=30)
    assert _checks(df).get("misaligned_timestamp") is Severity.ERROR


def test_daily_bar_on_weekend_is_error(make_bars: BarsFactory) -> None:
    df = make_bars(n=3)
    df.loc[2, "ts_utc"] = pd.Timestamp("2024-01-06", tz="UTC")  # Saturday
    assert _checks(df).get("outside_session") is Severity.ERROR


def test_minute_bar_before_open_is_warning_in_winter(make_bars: BarsFactory) -> None:
    # 13:30 UTC in January == 08:30 EST -> pre-market
    df = make_bars(timeframe="1m", start="2024-01-02 13:30", n=3)
    report = check_bars(df)
    assert report.ok
    issues = [i for i in report.issues if i.check == "outside_session"]
    assert len(issues) == 3
    assert all(i.severity is Severity.WARNING for i in issues)


def test_minute_bar_at_1330_utc_is_in_session_in_summer(make_bars: BarsFactory) -> None:
    # 13:30 UTC in July == 09:30 EDT -> regular session open (DST handled)
    df = make_bars(timeframe="1m", start="2024-07-01 13:30", n=3)
    assert check_bars(df).issues == []


def test_last_minute_bar_1559_is_in_session_1600_is_not(make_bars: BarsFactory) -> None:
    # 20:59 UTC == 15:59 EST, 21:00 UTC == 16:00 EST
    df = make_bars(timeframe="1m", start="2024-01-02 20:59", n=2)
    issues = check_bars(df).issues
    assert [i.check for i in issues] == ["outside_session"]
    assert issues[0].ts_utc == pd.Timestamp("2024-01-02 21:00", tz="UTC")


def test_minute_gaps_aggregated_per_symbol_and_day(make_bars: BarsFactory) -> None:
    df = make_bars(timeframe="1m", n=30)
    df = df.drop(index=[5, 6, 7, 20]).reset_index(drop=True)  # two gaps, 4 missing minutes
    report = check_bars(df)
    assert report.ok
    gaps = [i for i in report.issues if i.check == "minute_gap"]
    assert len(gaps) == 1
    assert gaps[0].severity is Severity.WARNING
    assert "4 missing" in gaps[0].detail
    assert "2 gap" in gaps[0].detail


def test_minute_gap_not_counted_across_days(make_bars: BarsFactory) -> None:
    day1 = make_bars(timeframe="1m", start="2024-01-02 20:55", n=5)  # until 15:59 EST
    day2 = make_bars(timeframe="1m", start="2024-01-03 14:30", n=5)
    df = pd.concat([day1, day2], ignore_index=True)
    assert check_bars(df).issues == []


def test_daily_gap_is_warning(make_bars: BarsFactory) -> None:
    df = make_bars(n=6).drop(index=[2]).reset_index(drop=True)  # missing a weekday
    report = check_bars(df)
    assert report.ok
    assert _checks(df) == {"daily_gap": Severity.WARNING}


def test_weekend_is_not_a_daily_gap(make_bars: BarsFactory) -> None:
    # 2024-01-05 is Friday, next bar Monday 2024-01-08
    assert check_bars(make_bars(start="2024-01-04", n=3)).issues == []


# --- price jumps (possible unadjusted split) -------------------------------------------


def test_price_jump_is_warning(make_bars: BarsFactory) -> None:
    df = make_bars(n=5)
    # simulate an unadjusted 1:10 reverse split on the 4th bar
    df.loc[3:, ["open", "high", "low", "close"]] *= 10
    checks = _checks(df)
    assert checks == {"price_jump": Severity.WARNING}


def test_price_jump_threshold_is_configurable(make_bars: BarsFactory) -> None:
    df = make_bars(n=5)
    df.loc[3:, ["open", "high", "low", "close"]] *= 1.3  # +30 %
    assert _checks(df) == {}  # default daily threshold 50 %
    strict = QualityConfig(max_abs_return_daily=0.2)
    assert _checks(df, strict) == {"price_jump": Severity.WARNING}


def test_price_jump_not_computed_across_symbols(make_bars: BarsFactory) -> None:
    a = make_bars(symbol="AAAA", n=3)
    b = make_bars(symbol="BBBB", n=3)
    b[["open", "high", "low", "close"]] *= 10
    assert check_bars(pd.concat([a, b], ignore_index=True)).issues == []


def test_invalid_config_rejected() -> None:
    with pytest.raises(ValueError):
        QualityConfig(max_abs_return_daily=0.0)


# --- report -------------------------------------------------------------------------


def test_report_counts_and_partitions(make_bars: BarsFactory) -> None:
    df = make_bars(n=5)
    df.loc[0, "volume"] = 0.0
    df.loc[1, "volume"] = 0.0
    df.loc[2, "volume"] = -5.0
    report = check_bars(df)
    assert report.counts() == {"zero_volume": 2, "negative_volume": 1}
    assert len(report.errors()) == 1
    assert len(report.warnings()) == 2
    assert not report.ok
    assert "negative_volume" in report.summary()
