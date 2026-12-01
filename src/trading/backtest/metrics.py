"""Performance metrics computed from a trade list (net of costs)."""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class Metrics:
    n_trades: int
    net_pnl: float
    gross_pnl: float
    total_costs: float
    win_rate: float | None
    profit_factor: float | None
    avg_net_pnl: float | None
    max_drawdown: float  # in money, from the running peak of cumulative net P&L (start = 0)


def compute_metrics(trades: pd.DataFrame) -> Metrics:
    n = len(trades)
    if n == 0:
        return Metrics(0, 0.0, 0.0, 0.0, None, None, None, 0.0)

    ordered = trades.sort_values("exit_ts_utc", kind="stable")
    net = ordered["net_pnl"].astype(float)
    wins = float(net[net > 0].sum())
    losses = float(-net[net < 0].sum())
    if losses > 0:
        profit_factor: float | None = wins / losses
    else:
        profit_factor = math.inf if wins > 0 else None

    equity = net.cumsum()
    peak = equity.cummax().clip(lower=0.0)  # account starts flat at 0
    max_dd = float((peak - equity).max())

    return Metrics(
        n_trades=n,
        net_pnl=float(net.sum()),
        gross_pnl=float(ordered["gross_pnl"].sum()),
        total_costs=float(ordered["costs"].sum()),
        win_rate=float((net > 0).sum()) / n,
        profit_factor=profit_factor,
        avg_net_pnl=float(net.mean()),
        max_drawdown=max(max_dd, 0.0),
    )
