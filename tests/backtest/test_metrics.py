from __future__ import annotations

import math
from datetime import date

import pandas as pd
import pytest

from tests.conftest import MinuteBarsFactory, flat_rows
from trading.backtest.costs import CostModel
from trading.backtest.engine import TRADE_COLUMNS, BacktestConfig, run_cost_sensitivity
from trading.backtest.metrics import compute_metrics
from trading.backtest.validation import split_at


def _trades(net: list[float], costs: float = 0.0) -> pd.DataFrame:
    n = len(net)
    exit_ts = pd.date_range("2024-01-02 15:00", periods=n, freq="h", tz="UTC")
    return pd.DataFrame(
        {
            "symbol": ["ABCD"] * n,
            "signal_ts_utc": exit_ts - pd.Timedelta(minutes=30),
            "entry_ts_utc": exit_ts - pd.Timedelta(minutes=29),
            "entry_price": [10.0] * n,
            "exit_ts_utc": exit_ts,
            "exit_price": [10.0] * n,
            "quantity": [1.0] * n,
            "gross_pnl": [x + costs for x in net],
            "costs": [costs] * n,
            "net_pnl": net,
            "exit_reason": ["stop"] * n,
        }
    )[list(TRADE_COLUMNS)]


def test_metrics_known_values() -> None:
    m = compute_metrics(_trades([2.0, -1.0, 3.0, -4.0, 1.0], costs=0.5))
    assert m.n_trades == 5
    assert m.net_pnl == pytest.approx(1.0)
    assert m.gross_pnl == pytest.approx(3.5)
    assert m.total_costs == pytest.approx(2.5)
    assert m.win_rate == pytest.approx(0.6)
    assert m.profit_factor == pytest.approx(6.0 / 5.0)
    assert m.avg_net_pnl == pytest.approx(0.2)
    # equity: 2, 1, 4, 0, 1 -> peak 4 then 0 -> drawdown 4
    assert m.max_drawdown == pytest.approx(4.0)


def test_drawdown_counts_from_zero() -> None:
    m = compute_metrics(_trades([-1.0, -2.0]))
    assert m.max_drawdown == pytest.approx(3.0)
    assert m.profit_factor == pytest.approx(0.0)


def test_metrics_no_losses_profit_factor_infinite() -> None:
    assert math.isinf(compute_metrics(_trades([1.0, 2.0])).profit_factor or 0.0)


def test_metrics_empty() -> None:
    m = compute_metrics(_trades([]))
    assert m.n_trades == 0
    assert m.net_pnl == 0.0
    assert m.win_rate is None
    assert m.profit_factor is None
    assert m.max_drawdown == 0.0


def test_metrics_order_by_exit_time() -> None:
    t = _trades([-4.0, 4.0]).iloc[::-1].reset_index(drop=True)
    # chronological order is -4 then +4 -> drawdown 4 regardless of row order
    assert compute_metrics(t).max_drawdown == pytest.approx(4.0)


def test_cost_sensitivity(minute_bars: MinuteBarsFactory) -> None:
    rows = [*flat_rows(2), (10.0, 11.0, 10.0, 11.0), *flat_rows(3, 11.0)]
    bars = minute_bars(rows)
    sig = pd.DataFrame(
        {
            "symbol": ["ABCD"],
            "ts_utc": [bars.loc[0, "ts_utc"]],
            "limit_price": [10.1],
            "stop_price": [9.0],
            "take_profit": [11.0],
        }
    )
    costs = CostModel(spread_bps=50.0, slippage_bps=10.0, commission_per_order=0.5)
    out = run_cost_sensitivity(
        bars, sig, BacktestConfig(notional_per_trade=100.0), costs, factors=(1.0, 2.0)
    )
    assert set(out) == {1.0, 2.0}
    assert out[2.0].net_pnl < out[1.0].net_pnl
    assert out[2.0].total_costs == pytest.approx(2 * out[1.0].total_costs, rel=0.01)


def test_split_at_is_disjoint_and_ordered(minute_bars: MinuteBarsFactory) -> None:
    day1 = minute_bars(flat_rows(5))
    day2 = minute_bars(flat_rows(5), start="2024-01-03 14:30")
    bars = pd.concat([day2, day1], ignore_index=True)
    ins, oos = split_at(bars, date(2024, 1, 3))
    assert len(ins) == 5 and len(oos) == 5
    assert ins["ts_utc"].max() < oos["ts_utc"].min()


def test_split_at_never_cuts_a_session(minute_bars: MinuteBarsFactory) -> None:
    # 15:59 NY on Jan 2 is 20:59 UTC; a UTC-midnight cut would not matter here, but a
    # session that crosses UTC midnight (not the case for US equities) must stay whole.
    bars = minute_bars(flat_rows(390))
    ins, oos = split_at(bars, date(2024, 1, 2))
    assert ins.empty and len(oos) == 390
    ins, oos = split_at(bars, date(2024, 1, 3))
    assert len(ins) == 390 and oos.empty
