"""Execution simulation: timing (no look-ahead), fills, exits, limits, costs."""

from __future__ import annotations

import math

import pandas as pd
import pytest
from pydantic import ValidationError

from tests.conftest import OHLC, MinuteBarsFactory, flat_rows
from trading.backtest.costs import CostModel
from trading.backtest.engine import (
    TRADE_COLUMNS,
    BacktestConfig,
    ExitReason,
    run_backtest,
)
from trading.data.quality import DataQualityError
from trading.data.session import session_date
from trading.strategies.base import empty_signals

ZERO_COSTS = CostModel(spread_bps=0.0, slippage_bps=0.0, commission_per_order=0.0)
CONFIG = BacktestConfig(notional_per_trade=100.0)


def signals(
    bars: pd.DataFrame,
    rows: list[tuple[int, float, float, float | None]],
    symbol: str = "ABCD",
) -> pd.DataFrame:
    """rows = (bar index of signal, limit, stop, take_profit or None)."""
    if not rows:
        return empty_signals()
    sym_bars = bars[bars["symbol"] == symbol].reset_index(drop=True)
    return pd.DataFrame(
        {
            "symbol": [symbol] * len(rows),
            "ts_utc": [sym_bars.loc[i, "ts_utc"] for i, *_ in rows],
            "limit_price": [r[1] for r in rows],
            "stop_price": [r[2] for r in rows],
            "take_profit": [math.nan if r[3] is None else r[3] for r in rows],
        }
    )


def run(bars: pd.DataFrame, sig: pd.DataFrame, **kw: object) -> pd.DataFrame:
    config = kw.pop("config", CONFIG)
    costs = kw.pop("costs", ZERO_COSTS)
    assert not kw
    return run_backtest(bars, sig, config, costs).trades  # type: ignore[arg-type]


# --- configuration ----------------------------------------------------------------------


def test_costs_must_be_explicit_and_non_negative() -> None:
    with pytest.raises(ValidationError):
        CostModel()  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        CostModel(spread_bps=-1.0, slippage_bps=0.0, commission_per_order=0.0)


def test_costs_scaled() -> None:
    c = CostModel(spread_bps=20.0, slippage_bps=5.0, commission_per_order=0.1).scaled(2.0)
    assert (c.spread_bps, c.slippage_bps, c.commission_per_order) == (40.0, 10.0, 0.2)


def test_cost_model_prices() -> None:
    c = CostModel(spread_bps=20.0, slippage_bps=5.0, commission_per_order=0.0)
    # buyer pays half spread (10 bps) + slippage (5 bps)
    assert c.buy_price(100.0) == pytest.approx(100.15)
    assert c.sell_price(100.0) == pytest.approx(99.85)


def test_config_defaults_follow_project_limits() -> None:
    assert CONFIG.max_trades_per_day == 5
    assert CONFIG.flat_before_close_minutes == 15
    assert CONFIG.order_ttl_bars == 1
    with pytest.raises(ValidationError):
        BacktestConfig(notional_per_trade=0.0)


# --- input validation (fail-closed) ---------------------------------------------------------


def test_empty_signals_give_no_trades(minute_bars: MinuteBarsFactory) -> None:
    bars = minute_bars(flat_rows(10))
    trades = run(bars, signals(bars, []))
    assert list(trades.columns) == list(TRADE_COLUMNS)
    assert trades.empty


def test_bars_with_quality_errors_refused(minute_bars: MinuteBarsFactory) -> None:
    bars = minute_bars(flat_rows(10))
    bars.loc[3, "high"] = 1.0  # OHLC inconsistent
    with pytest.raises(DataQualityError):
        run(bars, signals(bars, []))


def test_daily_bars_refused(minute_bars: MinuteBarsFactory) -> None:
    bars = minute_bars(flat_rows(3))
    bars["timeframe"] = "1d"
    bars["ts_utc"] = pd.bdate_range("2024-01-02", periods=3, tz="UTC")
    with pytest.raises(ValueError, match="minute"):
        run(bars, signals(bars, []))


def test_signal_with_stop_not_below_limit_refused(minute_bars: MinuteBarsFactory) -> None:
    bars = minute_bars(flat_rows(10))
    with pytest.raises(ValueError, match="stop"):
        run(bars, signals(bars, [(1, 10.0, 10.0, None)]))


def test_signal_without_matching_bar_refused(minute_bars: MinuteBarsFactory) -> None:
    bars = minute_bars(flat_rows(10))
    sig = signals(bars, [(1, 10.0, 9.0, None)])
    sig.loc[0, "ts_utc"] += pd.Timedelta(seconds=30)
    with pytest.raises(ValueError, match="bar"):
        run(bars, sig)


# --- timing: no look-ahead ----------------------------------------------------------------


def test_entry_happens_on_bar_after_signal(minute_bars: MinuteBarsFactory) -> None:
    rows: list[OHLC] = [*flat_rows(3), (9.9, 10.0, 9.8, 9.95), *flat_rows(30, 9.95)]
    bars = minute_bars(rows)
    trades = run(bars, signals(bars, [(2, 10.0, 9.0, None)]))
    assert len(trades) == 1
    t = trades.iloc[0]
    assert t["entry_ts_utc"] == bars.loc[3, "ts_utc"]  # bar t+1, never bar t
    assert t["signal_ts_utc"] == bars.loc[2, "ts_utc"]
    assert t["entry_price"] == pytest.approx(9.9)  # min(open, limit)


def test_signal_on_last_bar_never_fills(minute_bars: MinuteBarsFactory) -> None:
    bars = minute_bars(flat_rows(5))
    assert run(bars, signals(bars, [(4, 10.0, 9.0, None)])).empty


def test_limit_not_reached_no_fill(minute_bars: MinuteBarsFactory) -> None:
    bars = minute_bars(flat_rows(10, price=10.5))  # low 10.49 > limit 10.0
    assert run(bars, signals(bars, [(1, 10.0, 9.0, None)])).empty


def test_order_expires_after_ttl(minute_bars: MinuteBarsFactory) -> None:
    rows: list[OHLC] = [*flat_rows(3, 10.5), *flat_rows(10, 9.9)]
    bars = minute_bars(rows)
    # signal at bar 0: bars 1 and 2 do not reach 10.0 -> expired before bar 3
    assert run(bars, signals(bars, [(0, 10.0, 9.0, None)])).empty
    cfg = BacktestConfig(notional_per_trade=100.0, order_ttl_bars=3)
    trades = run(bars, signals(bars, [(0, 10.0, 9.0, None)]), config=cfg)
    assert trades.iloc[0]["entry_ts_utc"] == bars.loc[3, "ts_utc"]


# --- exits ----------------------------------------------------------------------------


def test_stop_loss_exit(minute_bars: MinuteBarsFactory) -> None:
    rows: list[OHLC] = [*flat_rows(2), (10.0, 10.0, 9.4, 9.5), *flat_rows(5, 9.5)]
    bars = minute_bars(rows)
    t = run(bars, signals(bars, [(0, 10.0, 9.6, None)])).iloc[0]
    assert t["exit_reason"] == ExitReason.STOP
    assert t["exit_price"] == pytest.approx(9.6)
    assert t["exit_ts_utc"] == bars.loc[2, "ts_utc"]


def test_gap_through_stop_fills_at_open(minute_bars: MinuteBarsFactory) -> None:
    rows: list[OHLC] = [*flat_rows(2), (9.0, 9.1, 8.9, 9.0), *flat_rows(5, 9.0)]
    bars = minute_bars(rows)
    t = run(bars, signals(bars, [(0, 10.0, 9.6, None)])).iloc[0]
    assert t["exit_price"] == pytest.approx(9.0)  # worse than the stop


def test_take_profit_exit(minute_bars: MinuteBarsFactory) -> None:
    rows: list[OHLC] = [*flat_rows(2), (10.0, 10.6, 10.0, 10.5), *flat_rows(5, 10.5)]
    bars = minute_bars(rows)
    t = run(bars, signals(bars, [(0, 10.0, 9.6, 10.4)])).iloc[0]
    assert t["exit_reason"] == ExitReason.TAKE_PROFIT
    assert t["exit_price"] == pytest.approx(10.4)


def test_stop_and_target_same_bar_assumes_stop(minute_bars: MinuteBarsFactory) -> None:
    rows: list[OHLC] = [*flat_rows(2), (10.0, 10.6, 9.4, 10.0), *flat_rows(5)]
    bars = minute_bars(rows)
    t = run(bars, signals(bars, [(0, 10.0, 9.6, 10.4)])).iloc[0]
    assert t["exit_reason"] == ExitReason.STOP  # conservative


def test_stop_checked_on_fill_bar(minute_bars: MinuteBarsFactory) -> None:
    rows: list[OHLC] = [*flat_rows(1), (10.0, 10.0, 9.0, 9.2), *flat_rows(5, 9.2)]
    bars = minute_bars(rows)
    t = run(bars, signals(bars, [(0, 10.0, 9.6, None)])).iloc[0]
    assert t["entry_ts_utc"] == t["exit_ts_utc"] == bars.loc[1, "ts_utc"]
    assert t["exit_reason"] == ExitReason.STOP


def test_forced_flat_before_close(minute_bars: MinuteBarsFactory) -> None:
    bars = minute_bars(flat_rows(390))  # full session 09:30-15:59 NY
    t = run(bars, signals(bars, [(0, 10.0, 9.0, None)])).iloc[0]
    assert t["exit_reason"] == ExitReason.END_OF_DAY
    # 15:45 NY == 20:45 UTC in January; exit at that bar's open
    assert t["exit_ts_utc"] == pd.Timestamp("2024-01-02 20:45", tz="UTC")


def test_end_of_data_closes_position_same_day(minute_bars: MinuteBarsFactory) -> None:
    bars = minute_bars(flat_rows(10))
    t = run(bars, signals(bars, [(0, 10.0, 9.0, None)])).iloc[0]
    assert t["exit_reason"] == ExitReason.END_OF_DAY
    assert t["exit_ts_utc"] == bars.loc[9, "ts_utc"]
    assert t["exit_price"] == pytest.approx(10.0)  # last close


def test_never_holds_overnight(minute_bars: MinuteBarsFactory) -> None:
    day1 = minute_bars(flat_rows(20))
    day2 = minute_bars(flat_rows(20), start="2024-01-03 14:30")
    bars = pd.concat([day1, day2], ignore_index=True)
    trades = run(bars, signals(bars, [(0, 10.0, 9.0, None), (25, 10.0, 9.0, None)]))
    assert len(trades) == 2
    entry_day = session_date(trades["entry_ts_utc"])
    exit_day = session_date(trades["exit_ts_utc"])
    assert (entry_day == exit_day).all()


def test_signal_after_cutoff_ignored(minute_bars: MinuteBarsFactory) -> None:
    bars = minute_bars(flat_rows(390))
    assert run(bars, signals(bars, [(376, 10.0, 9.0, None)])).empty


# --- limits ------------------------------------------------------------------------------


def test_one_position_per_symbol(minute_bars: MinuteBarsFactory) -> None:
    bars = minute_bars(flat_rows(20))
    trades = run(bars, signals(bars, [(0, 10.0, 9.0, None), (5, 10.0, 9.0, None)]))
    assert len(trades) == 1


def test_max_trades_per_day_across_symbols(minute_bars: MinuteBarsFactory) -> None:
    frames = [minute_bars(flat_rows(10), symbol=f"S{i}") for i in range(4)]
    bars = pd.concat(frames, ignore_index=True)
    sig = pd.concat(
        [signals(bars, [(0, 10.0, 9.0, None)], symbol=f"S{i}") for i in range(4)],
        ignore_index=True,
    )
    cfg = BacktestConfig(notional_per_trade=100.0, max_trades_per_day=3)
    trades = run(bars, sig, config=cfg)
    assert len(trades) == 3
    assert set(trades["symbol"]) == {"S0", "S1", "S2"}  # deterministic order


def test_max_trades_resets_next_day(minute_bars: MinuteBarsFactory) -> None:
    rows: list[OHLC] = [*flat_rows(1), (10.0, 10.0, 8.0, 8.5), *flat_rows(8, 8.5)]
    day1 = minute_bars(rows)
    day2 = minute_bars(rows, start="2024-01-03 14:30")
    bars = pd.concat([day1, day2], ignore_index=True)
    cfg = BacktestConfig(notional_per_trade=100.0, max_trades_per_day=1)
    sig = signals(bars, [(0, 10.0, 9.0, None), (3, 8.6, 8.0, None), (10, 10.0, 9.0, None)])
    trades = run(bars, sig, config=cfg)
    assert len(trades) == 2  # 1 on day 1 (second refused), 1 on day 2


# --- P&L and costs --------------------------------------------------------------------


def _winning_bars(minute_bars: MinuteBarsFactory) -> pd.DataFrame:
    rows: list[OHLC] = [*flat_rows(2), (10.0, 11.0, 10.0, 11.0), *flat_rows(3, 11.0)]
    return minute_bars(rows)


def test_pnl_without_costs(minute_bars: MinuteBarsFactory) -> None:
    bars = _winning_bars(minute_bars)
    t = run(bars, signals(bars, [(0, 10.0, 9.0, 11.0)])).iloc[0]
    assert t["quantity"] == pytest.approx(10.0)  # 100 / 10
    assert t["gross_pnl"] == pytest.approx(10.0)
    assert t["costs"] == pytest.approx(0.0)
    assert t["net_pnl"] == pytest.approx(10.0)


def test_pnl_with_costs_identity(minute_bars: MinuteBarsFactory) -> None:
    bars = _winning_bars(minute_bars)
    costs = CostModel(spread_bps=20.0, slippage_bps=5.0, commission_per_order=0.5)
    t = run(bars, signals(bars, [(0, 10.0, 9.0, 11.0)]), costs=costs).iloc[0]
    assert t["entry_price"] == pytest.approx(10.0 * 1.0015)
    assert t["exit_price"] == pytest.approx(11.0 * 0.9985)
    assert t["net_pnl"] == pytest.approx(t["gross_pnl"] - t["costs"])
    assert t["costs"] > 1.0  # 2 commissions + spread/slippage


def test_doubling_costs_reduces_net(minute_bars: MinuteBarsFactory) -> None:
    bars = _winning_bars(minute_bars)
    sig = signals(bars, [(0, 10.0, 9.0, 11.0)])
    base = CostModel(spread_bps=20.0, slippage_bps=5.0, commission_per_order=0.1)
    net1 = run(bars, sig, costs=base)["net_pnl"].sum()
    net2 = run(bars, sig, costs=base.scaled(2.0))["net_pnl"].sum()
    assert net2 < net1


def test_inputs_not_mutated(minute_bars: MinuteBarsFactory) -> None:
    bars = _winning_bars(minute_bars)
    sig = signals(bars, [(0, 10.0, 9.0, 11.0)])
    b0, s0 = bars.copy(), sig.copy()
    run(bars, sig)
    pd.testing.assert_frame_equal(bars, b0)
    pd.testing.assert_frame_equal(sig, s0)
