"""Isolated virtual (paper) trading engine. Never touches real exchange APIs."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from ..config import settings

logger = logging.getLogger("groktrade.paper")

Side = Literal["BUY", "SELL"]


class PaperTradingEngine:
    def __init__(self) -> None:
        self.balance_usdt: float = settings.paper_starting_balance
        self.starting_balance: float = settings.paper_starting_balance
        self.positions: dict[str, dict[str, Any]] = {}
        self.orders: list[dict[str, Any]] = []
        self.fills: list[dict[str, Any]] = []
        self.trade_history: list[dict[str, Any]] = []
        self.daily_realized_pnl: float = 0.0
        self.enabled: bool = False
        self.paused: bool = False

    def status(self) -> dict[str, Any]:
        unrealized = sum(p.get("unrealized_pnl", 0) for p in self.positions.values())
        return {
            "enabled": self.enabled,
            "paused": self.paused,
            "balance_usdt": round(self.balance_usdt, 4),
            "starting_balance": self.starting_balance,
            "open_positions": len(self.positions),
            "positions": list(self.positions.values()),
            "daily_realized_pnl": round(self.daily_realized_pnl, 4),
            "daily_pnl_pct": round(
                (self.daily_realized_pnl / self.starting_balance) * 100, 4
            ) if self.starting_balance else 0.0,
            "unrealized_pnl": round(unrealized, 4),
            "equity": round(self.balance_usdt + unrealized, 4),
            "mode": "PAPER_TRADING_ONLY",
        }

    def start(self) -> dict[str, Any]:
        self.enabled = True
        self.paused = False
        return self.status()

    def pause(self) -> dict[str, Any]:
        self.paused = True
        return self.status()

    def reset(self) -> dict[str, Any]:
        self.balance_usdt = settings.paper_starting_balance
        self.starting_balance = settings.paper_starting_balance
        self.positions.clear()
        self.orders.clear()
        self.fills.clear()
        self.trade_history.clear()
        self.daily_realized_pnl = 0.0
        self.enabled = False
        self.paused = False
        return self.status()

    def _apply_costs(self, notional: float) -> tuple[float, float]:
        fee = notional * (settings.paper_fee_bps / 10_000)
        slip = notional * (settings.paper_slippage_bps / 10_000)
        return fee, slip

    def place_order(
        self,
        symbol: str,
        side: Side,
        quantity: float,
        price: float,
        *,
        reason: str = "",
    ) -> dict[str, Any]:
        if not self.enabled or self.paused:
            return {"error": "Paper engine not running or paused", "accepted": False}
        if quantity <= 0 or price <= 0:
            return {"error": "Invalid quantity or price", "accepted": False}
        if len(self.positions) >= settings.paper_max_positions and side == "BUY" and symbol not in self.positions:
            return {"error": "Max concurrent positions reached", "accepted": False}

        notional = quantity * price
        risk_cap = self.starting_balance * (settings.paper_max_risk_pct / 100)
        if side == "BUY" and notional > risk_cap:
            return {"error": f"Exceeds max risk per trade ({settings.paper_max_risk_pct}%)", "accepted": False}

        fee, slip = self._apply_costs(notional)
        fill_price = price * (1 + settings.paper_slippage_bps / 10_000) if side == "BUY" else price * (1 - settings.paper_slippage_bps / 10_000)
        cost = quantity * fill_price + fee

        order_id = str(uuid.uuid4())
        order = {
            "order_id": order_id,
            "symbol": symbol,
            "side": side,
            "quantity": quantity,
            "requested_price": price,
            "fill_price": fill_price,
            "fee": fee,
            "slippage": slip,
            "status": "filled",
            "reason": reason,
            "ts": datetime.now(timezone.utc).isoformat(),
        }

        if side == "BUY":
            if cost > self.balance_usdt:
                return {"error": "Insufficient virtual balance", "accepted": False}
            self.balance_usdt -= cost
            pos = self.positions.get(symbol)
            if pos:
                total_qty = pos["quantity"] + quantity
                pos["avg_price"] = (pos["avg_price"] * pos["quantity"] + fill_price * quantity) / total_qty
                pos["quantity"] = total_qty
            else:
                self.positions[symbol] = {
                    "symbol": symbol,
                    "quantity": quantity,
                    "avg_price": fill_price,
                    "unrealized_pnl": 0.0,
                    "opened_at": order["ts"],
                }
        else:
            pos = self.positions.get(symbol)
            if not pos or pos["quantity"] < quantity:
                return {"error": "Insufficient position to sell", "accepted": False}
            proceeds = quantity * fill_price - fee
            realized = (fill_price - pos["avg_price"]) * quantity - fee
            self.balance_usdt += proceeds
            self.daily_realized_pnl += realized
            pos["quantity"] -= quantity
            if pos["quantity"] <= 1e-12:
                del self.positions[symbol]
            self.trade_history.append({
                "symbol": symbol,
                "side": "SELL",
                "quantity": quantity,
                "price": fill_price,
                "pnl": realized,
                "ts": order["ts"],
            })

        self.orders.append(order)
        self.fills.append(order)
        logger.info("Paper fill %s %s qty=%s @ %s", side, symbol, quantity, fill_price)
        return {"accepted": True, "order": order, "portfolio": self.status()}

    def mark_to_market(self, prices: dict[str, float]) -> None:
        for symbol, pos in self.positions.items():
            px = prices.get(symbol)
            if px is not None:
                pos["unrealized_pnl"] = (px - pos["avg_price"]) * pos["quantity"]
                pos["mark_price"] = px


paper_engine = PaperTradingEngine()
