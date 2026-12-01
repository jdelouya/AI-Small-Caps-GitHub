"""Data-quality checks on canonical bars.

``check_bars`` is pure: it never modifies or drops rows. It returns a report;
callers decide (storage refuses any ERROR: fail-closed).

Session model (regular US equity session, 09:30-16:00 America/New_York, Mon-Fri).
NOT modelled yet (non vérifié, needs a documented exchange calendar): market holidays,
early closes (13:00), and the actual quoting hours of Libertex US CFDs.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final, cast

import numpy as np
import pandas as pd

from trading.data.schema import (
    FLOAT_COLUMNS,
    KEY_COLUMNS,
    PRICE_COLUMNS,
    SchemaError,
    Timeframe,
    normalize_bars,
)

logger = logging.getLogger(__name__)

NY_TZ: Final = "America/New_York"
SESSION_OPEN_MIN: Final = 9 * 60 + 30  # 09:30 local, inclusive (bar start)
SESSION_CLOSE_MIN: Final = 16 * 60  # 16:00 local, exclusive (last bar starts 15:59)


class Severity(StrEnum):
    ERROR = "ERROR"  # data must not be stored or used
    WARNING = "WARNING"  # suspicious, stored but must be reviewed


@dataclass(frozen=True)
class Issue:
    check: str
    severity: Severity
    symbol: str | None
    ts_utc: pd.Timestamp | None
    detail: str


@dataclass(frozen=True)
class QualityConfig:
    """Thresholds (to calibrate). A jump above them is flagged, not removed."""

    max_abs_return_daily: float = 0.5
    max_abs_return_minute: float = 0.2

    def __post_init__(self) -> None:
        for name in ("max_abs_return_daily", "max_abs_return_minute"):
            if not getattr(self, name) > 0:
                raise ValueError(f"{name} must be > 0")

    def max_abs_return(self, timeframe: str) -> float:
        if timeframe == Timeframe.DAILY:
            return self.max_abs_return_daily
        return self.max_abs_return_minute


@dataclass
class QualityReport:
    rows_checked: int
    issues: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors()

    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity is Severity.ERROR]

    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity is Severity.WARNING]

    def counts(self) -> dict[str, int]:
        return dict(Counter(i.check for i in self.issues))

    def summary(self) -> str:
        parts = ", ".join(f"{k}={v}" for k, v in sorted(self.counts().items()))
        status = "OK" if self.ok else "FAILED"
        return f"{status}: {self.rows_checked} rows, issues: {parts or 'none'}"


class DataQualityError(Exception):
    """Raised when data with ERROR-level issues is about to be persisted."""

    def __init__(self, report: QualityReport) -> None:
        super().__init__(report.summary())
        self.report = report


def check_bars(df: pd.DataFrame, config: QualityConfig | None = None) -> QualityReport:
    cfg = config or QualityConfig()
    try:
        bars = normalize_bars(df)  # copy: the caller's frame is never touched
    except SchemaError as exc:
        report = QualityReport(rows_checked=len(df))
        report.issues.append(Issue("schema", Severity.ERROR, None, None, str(exc)))
        _log(report)
        return report

    report = QualityReport(rows_checked=len(bars))
    if bars.empty:
        return report

    issues = report.issues
    issues += _row_checks(bars)
    issues += _duplicate_checks(bars)
    issues += _timestamp_checks(bars)
    for (symbol, timeframe), group in bars.groupby(["symbol", "timeframe"], sort=True):
        issues += _sequence_checks(str(symbol), str(timeframe), group, cfg)
    _log(report)
    return report


# --- row-level --------------------------------------------------------------------


def _issues_for(
    bars: pd.DataFrame, mask: pd.Series, check: str, severity: Severity, detail: str
) -> list[Issue]:
    rows = bars.loc[mask, ["symbol", "ts_utc"]]
    return [
        Issue(check, severity, str(sym), pd.Timestamp(ts), detail)
        for sym, ts in zip(rows["symbol"], rows["ts_utc"], strict=True)
    ]


def _row_checks(bars: pd.DataFrame) -> list[Issue]:
    issues: list[Issue] = []

    nan = bars[list(FLOAT_COLUMNS)].isna()
    has_nan = nan.any(axis=1)
    for sym, ts, flags in zip(
        bars.loc[has_nan, "symbol"],
        bars.loc[has_nan, "ts_utc"],
        nan.loc[has_nan].itertuples(index=False),
        strict=True,
    ):
        cols = [c for c, flag in zip(FLOAT_COLUMNS, flags, strict=True) if flag]
        issues.append(
            Issue("missing_value", Severity.ERROR, str(sym), pd.Timestamp(ts), f"NaN in {cols}")
        )

    prices = bars[list(PRICE_COLUMNS)]
    issues += _issues_for(
        bars, (prices <= 0).any(axis=1), "non_positive_price", Severity.ERROR, "price <= 0"
    )

    o, h, lo, c = (bars[col] for col in PRICE_COLUMNS)
    bad_ohlc = (h < np.maximum(o, c)) | (lo > np.minimum(o, c)) | (lo > h)
    issues += _issues_for(
        bars,
        bad_ohlc,
        "ohlc_inconsistent",
        Severity.ERROR,
        "requires low <= min(open, close) <= max(open, close) <= high",
    )

    vol = bars["volume"]
    issues += _issues_for(bars, vol < 0, "negative_volume", Severity.ERROR, "volume < 0")
    issues += _issues_for(
        bars, vol == 0, "zero_volume", Severity.WARNING, "volume == 0 (no trade or bad feed)"
    )
    return issues


def _duplicate_checks(bars: pd.DataFrame) -> list[Issue]:
    dup = bars.duplicated(list(KEY_COLUMNS), keep="first")
    return _issues_for(
        bars, dup, "duplicate_key", Severity.ERROR, f"duplicate key {list(KEY_COLUMNS)}"
    )


def _timestamp_checks(bars: pd.DataFrame) -> list[Issue]:
    issues: list[Issue] = []
    ts = bars["ts_utc"]
    daily = bars["timeframe"] == Timeframe.DAILY
    minute = bars["timeframe"] == Timeframe.MINUTE

    misaligned = (daily & (ts != ts.dt.normalize())) | (minute & (ts != ts.dt.floor("min")))
    issues += _issues_for(
        bars,
        misaligned,
        "misaligned_timestamp",
        Severity.ERROR,
        "daily bars must be at 00:00 UTC, minute bars on a whole minute",
    )

    weekend_daily = daily & (ts.dt.day_of_week >= 5)
    issues += _issues_for(
        bars, weekend_daily, "outside_session", Severity.ERROR, "daily bar on a weekend"
    )

    issues += _issues_for(
        bars,
        minute & ~_in_regular_session(ts),
        "outside_session",
        Severity.WARNING,
        "minute bar outside 09:30-16:00 America/New_York, Mon-Fri (holidays not modelled)",
    )
    return issues


def _in_regular_session(ts_utc: pd.Series) -> pd.Series:
    local = ts_utc.dt.tz_convert(NY_TZ)
    minutes = local.dt.hour * 60 + local.dt.minute
    in_session = (
        (local.dt.day_of_week < 5) & (minutes >= SESSION_OPEN_MIN) & (minutes < SESSION_CLOSE_MIN)
    )
    return cast("pd.Series[bool]", in_session)


# --- sequence-level (per symbol and timeframe) --------------------------------------


def _sequence_checks(
    symbol: str, timeframe: str, group: pd.DataFrame, cfg: QualityConfig
) -> list[Issue]:
    issues: list[Issue] = []
    if not group["ts_utc"].is_monotonic_increasing:
        issues.append(
            Issue(
                "unsorted",
                Severity.WARNING,
                symbol,
                None,
                f"{timeframe} bars are not sorted by ts_utc",
            )
        )

    ordered = group.sort_values("ts_utc", kind="stable").drop_duplicates(
        list(KEY_COLUMNS), keep="first"
    )
    if timeframe == Timeframe.DAILY:
        issues += _daily_gaps(symbol, ordered)
    else:
        issues += _minute_gaps(symbol, ordered)
    issues += _price_jumps(symbol, ordered, cfg.max_abs_return(timeframe))
    return issues


def _daily_gaps(symbol: str, ordered: pd.DataFrame) -> list[Issue]:
    dates = ordered["ts_utc"].dt.tz_localize(None).dt.normalize()
    dates = dates[dates.dt.day_of_week < 5].to_numpy(dtype="datetime64[D]")
    if len(dates) < 2:
        return []
    missing = np.busday_count(dates[:-1] + np.timedelta64(1, "D"), dates[1:])
    issues: list[Issue] = []
    for prev, cur, n in zip(dates[:-1], dates[1:], missing, strict=True):
        if n > 0:
            issues.append(
                Issue(
                    "daily_gap",
                    Severity.WARNING,
                    symbol,
                    pd.Timestamp(cur).tz_localize("UTC"),
                    f"{int(n)} missing weekday(s) between {prev} and {cur} "
                    "(may be market holidays: calendar not modelled)",
                )
            )
    return issues


def _minute_gaps(symbol: str, ordered: pd.DataFrame) -> list[Issue]:
    ts = ordered["ts_utc"]
    ts = ts[_in_regular_session(ts)]
    if len(ts) < 2:
        return []
    session_date = ts.dt.tz_convert(NY_TZ).dt.date
    issues: list[Issue] = []
    for day, day_ts in ts.groupby(session_date, sort=True):
        diffs = day_ts.diff().dropna().dt.total_seconds() / 60.0
        gaps = diffs[diffs > 1]
        if gaps.empty:
            continue
        n_missing = int((gaps - 1).sum())
        first_gap_ts = pd.Timestamp(day_ts.loc[gaps.index[0]])
        issues.append(
            Issue(
                "minute_gap",
                Severity.WARNING,
                symbol,
                first_gap_ts,
                f"{n_missing} missing minute bar(s) in {len(gaps)} gap(s) on {day} "
                "(illiquid minutes are often omitted by providers)",
            )
        )
    return issues


def _price_jumps(symbol: str, ordered: pd.DataFrame, threshold: float) -> list[Issue]:
    valid = ordered[ordered["close"] > 0].dropna(subset=["close"])
    returns = valid["close"].pct_change().abs()
    jumps = valid.loc[returns > threshold]
    return [
        Issue(
            "price_jump",
            Severity.WARNING,
            symbol,
            pd.Timestamp(ts),
            f"|close return| = {returns.loc[idx]:.1%} > {threshold:.0%} "
            "(possible unadjusted split or bad tick)",
        )
        for idx, ts in zip(jumps.index, jumps["ts_utc"], strict=True)
    ]


def _log(report: QualityReport) -> None:
    if not report.issues:
        return
    level = logging.WARNING if not report.ok else logging.INFO
    logger.log(
        level,
        "data quality: %s",
        report.summary(),
        extra={"quality_counts": report.counts(), "rows_checked": report.rows_checked},
    )
