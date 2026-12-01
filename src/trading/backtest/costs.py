"""Transaction cost model for CFD fills.

No default values on purpose: real Libertex spreads/commissions are NOT VERIFIED yet
(CLAUDE.md "À VÉRIFIER" #3). Every backtest must state its cost assumptions explicitly.
Financing is ignored because positions are never held overnight.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class CostModel(BaseModel):
    model_config = ConfigDict(frozen=True)

    spread_bps: float = Field(ge=0, description="full bid/ask spread, basis points of price")
    slippage_bps: float = Field(ge=0, description="extra adverse move per fill, basis points")
    commission_per_order: float = Field(ge=0, description="fixed fee per order, quote currency")

    def _adverse_fraction(self) -> float:
        return (self.spread_bps / 2.0 + self.slippage_bps) / 10_000.0

    def buy_price(self, raw_price: float) -> float:
        """Effective price paid when buying at ``raw_price`` (mid/bar price)."""
        return raw_price * (1.0 + self._adverse_fraction())

    def sell_price(self, raw_price: float) -> float:
        """Effective price received when selling at ``raw_price``."""
        return raw_price * (1.0 - self._adverse_fraction())

    def scaled(self, factor: float) -> CostModel:
        """All costs multiplied by ``factor`` (sensitivity tests: does it survive x2?)."""
        if factor < 0:
            raise ValueError("factor must be >= 0")
        return CostModel(
            spread_bps=self.spread_bps * factor,
            slippage_bps=self.slippage_bps * factor,
            commission_per_order=self.commission_per_order * factor,
        )
