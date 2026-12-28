"""Research-only position sizing helpers. Never places orders."""

from __future__ import annotations

from typing import Any, Literal


def risk_reward(
    entry: float,
    stop: float,
    take_profit: float,
    side: Literal["LONG", "SHORT"] = "LONG",
) -> dict[str, Any]:
    if entry <= 0 or stop <= 0 or take_profit <= 0:
        return {"ok": False, "error": "entry/stop/tp must be positive"}

    if side == "LONG":
        risk = entry - stop
        reward = take_profit - entry
    else:
        risk = stop - entry
        reward = entry - take_profit

    if risk <= 0:
        return {"ok": False, "error": "Invalid stop relative to entry for side"}
    if reward <= 0:
        return {"ok": False, "error": "Take profit on wrong side of entry"}

    return {
        "ok": True,
        "side": side,
        "entry": entry,
        "stop": stop,
        "take_profit": take_profit,
        "risk_per_unit": round(risk, 8),
        "reward_per_unit": round(reward, 8),
        "risk_reward": round(reward / risk, 3),
        "research_only": True,
    }


def position_size(
    *,
    account_equity: float,
    risk_percent: float,
    entry: float,
    stop: float,
    side: Literal["LONG", "SHORT"] = "LONG",
    tick_size: float | None = None,
    step_size: float | None = None,
    min_qty: float | None = None,
    min_notional: float | None = None,
) -> dict[str, Any]:
    """Compute suggested quantity from equity risk % and stop distance.

    Example: $1000 equity, 0.5% risk, entry 50000, stop 49000
    => risk_$ = 5, risk/unit = 1000 => qty = 0.005
    """
    if account_equity <= 0:
        return {"ok": False, "error": "account_equity must be > 0"}
    if risk_percent <= 0 or risk_percent > 100:
        return {"ok": False, "error": "risk_percent must be in (0, 100]"}
    if entry <= 0 or stop <= 0:
        return {"ok": False, "error": "entry and stop must be positive"}

    risk_budget = account_equity * (risk_percent / 100.0)
    if side == "LONG":
        per_unit = entry - stop
    else:
        per_unit = stop - entry

    if per_unit <= 0:
        return {"ok": False, "error": "Stop must be below entry for LONG and above for SHORT"}

    qty = risk_budget / per_unit

    # Optional exchange filter rounding (research aid for manual orders)
    if step_size and step_size > 0:
        qty = (qty // step_size) * step_size
    if min_qty and qty < min_qty:
        return {
            "ok": False,
            "error": f"Computed qty {qty} below min_qty {min_qty}",
            "raw_qty": risk_budget / per_unit,
        }

    notional = qty * entry
    if min_notional and notional < min_notional:
        return {
            "ok": False,
            "error": f"Notional {notional} below min_notional {min_notional}",
            "qty": qty,
            "notional": notional,
        }

    return {
        "ok": True,
        "side": side,
        "account_equity": account_equity,
        "risk_percent": risk_percent,
        "risk_budget_usd": round(risk_budget, 4),
        "entry": entry,
        "stop": stop,
        "risk_per_unit": round(per_unit, 8),
        "suggested_qty": round(qty, 8),
        "notional_usd": round(notional, 4),
        "loss_if_stopped_usd": round(qty * per_unit, 4),
        "filters_applied": {
            "tick_size": tick_size,
            "step_size": step_size,
            "min_qty": min_qty,
            "min_notional": min_notional,
        },
        "research_only": True,
        "disclaimer": (
            "Suggested size only. Not an order. Confirm filters on Binance before trading."
        ),
    }
