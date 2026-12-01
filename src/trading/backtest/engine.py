"""Bar-by-bar intraday backtest engine (simulation only, never sends orders).

Execution model (conservative by design):
- A signal known at the close of bar t becomes a LIMIT buy order from bar t+1
  (no look-ahead), alive ``order_ttl_minutes`` minutes. It fills only if the effective
  ask (bar low + half spread + slippage) trades strictly BELOW the limit, on a bar with
  volume > 0, and if the quantity is at most ``max_volume_participation`` of the bar
  volume. Fill price = min(effective open, limit): never above the limit.
- Long only, one position per symbol, at most ``max_trades_per_day`` entries per day.
  Optional daily realized-loss limit and consecutive-loss limit block new entries for
  the rest of the day (unrealized P&L is not counted). Every skipped signal is logged.
- Stop: exit at min(open, stop) when low <= stop (a gap through the stop fills worse).
  Take profit (limit sell): only if the effective bid trades strictly above the target
  on a bar with volume > 0; fills at max(effective open, target). If both are touched in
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
    order_ttl_minutes: int = Field(default=1, ge=1, description="limit order lifetime")
    max_volume_participation: float = Field(
        default=0.05, gt=0, le=1, description="max fill quantity as a fraction of bar volume"
    )
    max_daily_loss: float | None = Field(
        default=None, gt=0, description="realized net loss that stops new entries for the day"
    )
    max_consecutive_losses: int | None = Field(
        default=None, ge=1, description="losing trades in a row that stop entries for the day"
    )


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
    expires_at: pd.Timestamp


@dataclass
class _Position:
    signal_ts: pd.Timestamp
    entry_ts: pd.Timestamp
    raw_entry: float
    entry_price: float
    quantity: float
    stop: float
    target: float | None


@dataclass
class _DayState:
    trades: int = 0
    realized: float = 0.0
    consecutive_losses: int = 0

    def record(self, net: float) -> None:
        self.realized += net
        self.consecutive_losses = self.consecutive_losses + 1 if net < 0 else 0


def _log_skip(symbol: str, signal_ts: pd.Timestamp, reason: str) -> None:
    logger.info(
        "signal skipped: %s %s (%s)",
        symbol,
        signal_ts.isoformat(),
        reason,
        extra={"symbol": symbol, "signal_ts_utc": signal_ts.isoformat(), "reason": reason},
    )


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
            expires_at=key[1],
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

    ttl = pd.Timedelta(minutes=config.order_ttl_minutes)

    def close(sym: str, pos: _Position, ts: pd.Timestamp, raw_exit: float, why: str) -> float:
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
        return net

    for _, day in b.groupby("session", sort=True):
        state = _DayState()
        pending: dict[str, _Order] = {}
        positions: dict[str, _Position] = {}
        last_bar: dict[str, tuple[pd.Timestamp, float]] = {}

        def entry_block(after_cutoff: bool, st: _DayState) -> str | None:
            if after_cutoff:
                return "after flat-before-close cutoff"
            if st.trades >= config.max_trades_per_day:
                return "max trades per day reached"
            if config.max_daily_loss is not None and st.realized <= -config.max_daily_loss:
                return "daily loss limit reached"
            if (
                config.max_consecutive_losses is not None
                and st.consecutive_losses >= config.max_consecutive_losses
            ):
                return "consecutive losses limit reached"
            return None

        bar_rows = zip(
            day["symbol"].astype(str).tolist(),
            day["ts_utc"].tolist(),
            day["open"].astype(float).tolist(),
            day["high"].astype(float).tolist(),
            day["low"].astype(float).tolist(),
            day["close"].astype(float).tolist(),
            day["volume"].astype(float).tolist(),
            day["minute_ny"].astype(int).tolist(),
            strict=True,
        )
        for sym, ts_raw, o, h, lo, c, vol, minute_ny in bar_rows:
            ts = pd.Timestamp(ts_raw)
            after_cutoff = minute_ny >= cutoff
            just_filled = False

            # 1) pending limit order from an EARLIER bar's signal
            order = pending.pop(sym, None)
            if order is not None:
                block = entry_block(after_cutoff, state)
                if ts > order.expires_at:
                    _log_skip(sym, order.signal_ts, "limit order expired unfilled")
                elif block is not None:
                    _log_skip(sym, order.signal_ts, f"order cancelled: {block}")
                elif vol > 0 and costs.buy_price(lo) < order.limit:
                    # the effective ask traded THROUGH the limit; never pay above it
                    raw = min(o, costs.raw_price_for_buy(order.limit))
                    entry_price = costs.buy_price(raw)
                    qty = config.notional_per_trade / entry_price
                    if qty <= config.max_volume_participation * vol:
                        positions[sym] = _Position(
                            signal_ts=order.signal_ts,
                            entry_ts=ts,
                            raw_entry=raw,
                            entry_price=entry_price,
                            quantity=qty,
                            stop=order.stop,
                            target=order.target,
                        )
                        state.trades += 1
                        just_filled = True
                    else:
                        pending[sym] = order  # too large for this bar; may fill later
                else:
                    pending[sym] = order

            # 2) exits
            pos = positions.get(sym)
            if pos is not None:
                net: float | None = None
                if after_cutoff:
                    net = close(sym, positions.pop(sym), ts, o, ExitReason.END_OF_DAY)
                elif lo <= pos.stop:  # stop order: may fill worse on a gap
                    net = close(sym, positions.pop(sym), ts, min(o, pos.stop), ExitReason.STOP)
                elif (
                    not just_filled
                    and pos.target is not None
                    and vol > 0
                    and costs.sell_price(h) > pos.target
                ):
                    raw_tp = max(o, costs.raw_price_for_sell(pos.target))
                    net = close(sym, positions.pop(sym), ts, raw_tp, ExitReason.TAKE_PROFIT)
                if net is not None:
                    state.record(net)

            # 3) new signal known at this bar's close -> order active from the next bar
            new = orders.get((sym, ts))
            if new is not None:
                block = entry_block(after_cutoff, state)
                if sym in positions:
                    block = "position already open"
                elif sym in pending:
                    block = "order already pending"
                if block is not None:
                    _log_skip(sym, ts, block)
                else:
                    pending[sym] = _Order(new.signal_ts, new.limit, new.stop, new.target, ts + ttl)

            last_bar[sym] = (ts, c)

        for sym, order in pending.items():
            _log_skip(sym, order.signal_ts, "limit order unfilled at end of day")
        # end of data for the day: never carry a position overnight
        for sym, pos in list(positions.items()):
            ts_last, close_last = last_bar[sym]
            state.record(close(sym, pos, ts_last, close_last, ExitReason.END_OF_DAY))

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
