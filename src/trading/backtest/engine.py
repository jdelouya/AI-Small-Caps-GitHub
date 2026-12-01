"""Bar-by-bar intraday backtest engine (simulation only, never sends orders).

Execution model (conservative by design):
- A signal known at the close of bar t becomes a LIMIT buy order from bar t+1
  (no look-ahead). It fills if a bar's low <= limit, at min(open, limit), and expires
  after ``order_ttl_bars`` bars.
- Long only, one position per symbol, at most ``max_trades_per_day`` entries per day.
- Stop: exit at min(open, stop) when low <= stop (a gap through the stop fills worse).
  Take profit: exit at max(open, target) when high >= target. If both are touched in
  the same bar, the stop is assumed first. On the fill bar only the stop is checked.
- Everything is closed ``flat_before_close_minutes`` before 16:00 NY (open of the first
  bar at/after the cutoff), else at the last bar's close of the day. No overnight.
- Costs from ``CostModel`` on every fill. Fractional quantities (CFD) assumed:
  NOT VERIFIED against Libertex minimum trade size.
- Market holidays / early closes not modelled; currency conversion not modelled.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from trading.backtest.costs import CostModel
from trading.backtest.metrics import Metrics, compute_metrics
from trading.data.quality import DataQualityError, check_bars
from trading.data.schema import Timeframe, normalize_bars, validate_schema
from trading.data.session import (
    SESSION_CLOSE_MIN,
    in_regular_session,
    minutes_since_midnight_ny,
    session_date,
)
from trading.strategies.base import validate_signals

logger = logging.getLogger(__name__)

TRADE_COLUMNS: Final = (
    "symbol",
    "signal_ts_utc",
    "entry_ts_utc",
    "entry_price",
    "exit_ts_utc",
    "exit_price",
    "quantity",
    "gross_pnl",
    "costs",
    "net_pnl",
    "exit_reason",
)


class ExitReason(StrEnum):
    STOP = "stop"
    TAKE_PROFIT = "take_profit"
    END_OF_DAY = "end_of_day"


class BacktestConfig(BaseModel):
    """Simulation limits. Defaults mirror the project limits in CLAUDE.md / .env.example."""

    model_config = ConfigDict(frozen=True)

    notional_per_trade: float = Field(gt=0, description="position size, quote currency")
    max_trades_per_day: int = Field(default=5, ge=1)
    flat_before_close_minutes: int = Field(default=15, ge=0, le=389)
    order_ttl_bars: int = Field(default=1, ge=1)


@dataclass(frozen=True)
class BacktestResult:
    trades: pd.DataFrame
    metrics: Metrics
    config: BacktestConfig
    costs: CostModel


@dataclass
class _Order:
    signal_ts: pd.Timestamp
    limit: float
    stop: float
    target: float | None
    bars_left: int


@dataclass
class _Position:
    signal_ts: pd.Timestamp
    entry_ts: pd.Timestamp
    raw_entry: float
    entry_price: float
    quantity: float
    stop: float
    target: float | None


def _empty_trades() -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series([], dtype="object") for c in TRADE_COLUMNS})


def _prepare_bars(bars: pd.DataFrame) -> pd.DataFrame:
    validate_schema(bars)
    if (bars["timeframe"] != Timeframe.MINUTE).any():
        raise ValueError("backtest engine needs minute bars ('1m')")
    report = check_bars(bars)
    if not report.ok:  # fail-closed: never simulate on broken data
        raise DataQualityError(report)
    b = normalize_bars(bars)
    b = b.loc[in_regular_session(b["ts_utc"])].copy()
    b["minute_ny"] = minutes_since_midnight_ny(b["ts_utc"])
    b["session"] = session_date(b["ts_utc"])
    return b.sort_values(["ts_utc", "symbol"], kind="stable").reset_index(drop=True)


def _index_signals(
    signals: pd.DataFrame, bars: pd.DataFrame
) -> dict[tuple[str, pd.Timestamp], _Order]:
    validate_signals(signals)
    sig = signals.copy()
    sig["ts_utc"] = sig["ts_utc"].astype(pd.DatetimeTZDtype(unit="ns", tz="UTC"))
    known = set(zip(bars["symbol"], bars["ts_utc"], strict=True))
    out: dict[tuple[str, pd.Timestamp], _Order] = {}
    rows = zip(
        sig["symbol"].astype(str).tolist(),
        sig["ts_utc"].tolist(),
        sig["limit_price"].astype(float).tolist(),
        sig["stop_price"].astype(float).tolist(),
        sig["take_profit"].astype(float).tolist(),
        strict=True,
    )
    for symbol, ts, limit, stop, target in rows:
        key = (symbol, pd.Timestamp(ts))
        if key not in known:
            raise ValueError(f"signal {key} has no matching regular-session minute bar")
        if key in out:
            raise ValueError(f"duplicate signal {key}")
        out[key] = _Order(
            signal_ts=key[1],
            limit=limit,
            stop=stop,
            target=None if pd.isna(target) else target,
            bars_left=0,
        )
    return out


def run_backtest(
    bars: pd.DataFrame,
    signals: pd.DataFrame,
    config: BacktestConfig,
    costs: CostModel,
) -> BacktestResult:
    b = _prepare_bars(bars)
    orders = _index_signals(signals, b)
    cutoff = SESSION_CLOSE_MIN - config.flat_before_close_minutes
    records: list[dict[str, object]] = []

    def close(sym: str, pos: _Position, ts: pd.Timestamp, raw_exit: float, why: str) -> None:
        exit_price = costs.sell_price(raw_exit)
        q = pos.quantity
        gross = q * (raw_exit - pos.raw_entry)
        net = q * (exit_price - pos.entry_price) - 2.0 * costs.commission_per_order
        records.append(
            {
                "symbol": sym,
                "signal_ts_utc": pos.signal_ts,
                "entry_ts_utc": pos.entry_ts,
                "entry_price": pos.entry_price,
                "exit_ts_utc": ts,
                "exit_price": exit_price,
                "quantity": q,
                "gross_pnl": gross,
                "costs": gross - net,
                "net_pnl": net,
                "exit_reason": why,
            }
        )

    for _, day in b.groupby("session", sort=True):
        trades_today = 0
        pending: dict[str, _Order] = {}
        positions: dict[str, _Position] = {}
        last_bar: dict[str, tuple[pd.Timestamp, float]] = {}

        bar_rows = zip(
            day["symbol"].astype(str).tolist(),
            day["ts_utc"].tolist(),
            day["open"].astype(float).tolist(),
            day["high"].astype(float).tolist(),
            day["low"].astype(float).tolist(),
            day["close"].astype(float).tolist(),
            day["minute_ny"].astype(int).tolist(),
            strict=True,
        )
        for sym, ts_raw, o, h, lo, c, minute_ny in bar_rows:
            ts = pd.Timestamp(ts_raw)
            after_cutoff = minute_ny >= cutoff
            just_filled = False

            # 1) pending limit order from an EARLIER bar's signal
            order = pending.pop(sym, None)
            if order is not None:
                can_trade = not after_cutoff and trades_today < config.max_trades_per_day
                if can_trade and lo <= order.limit:
                    raw = min(o, order.limit)
                    entry_price = costs.buy_price(raw)
                    positions[sym] = _Position(
                        signal_ts=order.signal_ts,
                        entry_ts=ts,
                        raw_entry=raw,
                        entry_price=entry_price,
                        quantity=config.notional_per_trade / entry_price,
                        stop=order.stop,
                        target=order.target,
                    )
                    trades_today += 1
                    just_filled = True
                else:
                    order.bars_left -= 1
                    if order.bars_left > 0 and not after_cutoff:
                        pending[sym] = order

            # 2) exits
            pos = positions.get(sym)
            if pos is not None:
                if after_cutoff:
                    close(sym, positions.pop(sym), ts, o, ExitReason.END_OF_DAY)
                elif lo <= pos.stop:
                    close(sym, positions.pop(sym), ts, min(o, pos.stop), ExitReason.STOP)
                elif not just_filled and pos.target is not None and h >= pos.target:
                    raw_tp = max(o, pos.target)
                    close(sym, positions.pop(sym), ts, raw_tp, ExitReason.TAKE_PROFIT)

            # 3) new signal known at this bar's close -> order active from the next bar
            new = orders.get((sym, ts))
            if (
                new is not None
                and sym not in positions
                and sym not in pending
                and not after_cutoff
                and trades_today < config.max_trades_per_day
            ):
                pending[sym] = _Order(
                    new.signal_ts, new.limit, new.stop, new.target, config.order_ttl_bars
                )

            last_bar[sym] = (ts, c)

        # end of data for the day: never carry a position overnight
        for sym, pos in list(positions.items()):
            ts_last, close_last = last_bar[sym]
            close(sym, pos, ts_last, close_last, ExitReason.END_OF_DAY)

    trades = pd.DataFrame(records, columns=list(TRADE_COLUMNS)) if records else _empty_trades()
    metrics = compute_metrics(trades)
    logger.info(
        "backtest done: %d trades, net %.4f, costs %.4f",
        metrics.n_trades,
        metrics.net_pnl,
        metrics.total_costs,
        extra={"n_trades": metrics.n_trades},
    )
    return BacktestResult(trades=trades, metrics=metrics, config=config, costs=costs)


def run_cost_sensitivity(
    bars: pd.DataFrame,
    signals: pd.DataFrame,
    config: BacktestConfig,
    costs: CostModel,
    factors: tuple[float, ...] = (1.0, 2.0),
) -> dict[float, Metrics]:
    """Same backtest with costs scaled by each factor (skill backtest-hygiene)."""
    return {f: run_backtest(bars, signals, config, costs.scaled(f)).metrics for f in factors}
