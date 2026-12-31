"""Strategy Validation Agent — chronological backtest with no look-ahead.

Deterministic EMA crossover example. Reports sample size, drawdown, win rate,
profit factor, expectancy. Rejects insufficient samples. Configurable fees/slippage.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from .base import AgentResult, BaseAgent


def _ema_series(arr: np.ndarray, period: int) -> np.ndarray:
    alpha = 2.0 / (period + 1)
    out = np.empty_like(arr, dtype=float)
    out[0] = arr[0]
    for i in range(1, len(arr)):
        out[i] = alpha * arr[i] + (1 - alpha) * out[i - 1]
    return out


def chronological_backtest(
    closes: list[float],
    fast: int = 10,
    slow: int = 30,
    fee_bps: float = 10.0,
    slippage_bps: float = 5.0,
    min_trades: int = 15,
) -> dict[str, Any]:
    n = len(closes)
    if n < slow + min_trades + 10:
        return {
            "status": "insufficient_data",
            "n_bars": n,
            "reason": f"Need more bars (have {n})",
        }

    c = np.array(closes, dtype=float)
    e_fast = _ema_series(c, fast)
    e_slow = _ema_series(c, slow)

    position = 0
    trades: list[dict[str, float]] = []
    entry_price = 0.0
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    cost = (fee_bps + slippage_bps) / 10000.0

    for i in range(slow, n):
        if e_fast[i] > e_slow[i] and e_fast[i - 1] <= e_slow[i - 1]:
            if position == 0:
                position = 1
                entry_price = c[i] * (1 + cost)
        elif e_fast[i] < e_slow[i] and e_fast[i - 1] >= e_slow[i - 1]:
            if position == 1:
                exit_price = c[i] * (1 - cost)
                ret = (exit_price - entry_price) / entry_price
                trades.append({"ret": ret})
                equity *= 1 + ret
                peak = max(peak, equity)
                dd = (peak - equity) / peak
                max_dd = max(max_dd, dd)
                position = 0

    nt = len(trades)
    if nt < min_trades:
        return {
            "status": "insufficient_samples",
            "n_trades": nt,
            "min_required": min_trades,
            "max_drawdown": max_dd,
            "reason": f"Only {nt} trades; need >= {min_trades}",
        }

    i1 = int(nt * 0.6)
    i2 = int(nt * 0.8)
    train = trades[:i1]
    val = trades[i1:i2]
    oos = trades[i2:]

    def stats(ts: list[dict[str, float]]) -> dict[str, Any]:
        if not ts:
            return {"n": 0, "win_rate": None, "profit_factor": None, "expectancy": None}
        rets = [t["ret"] for t in ts]
        wins = [r for r in rets if r > 0]
        losses = [r for r in rets if r <= 0]
        gross_win = sum(wins) if wins else 0.0
        gross_loss = abs(sum(losses)) if losses else 0.0
        pf = (gross_win / gross_loss) if gross_loss > 0 else (None if not wins else 99.0)
        return {
            "n": len(ts),
            "win_rate": len(wins) / len(ts),
            "profit_factor": pf,
            "expectancy": float(np.mean(rets)),
            "avg_win": float(np.mean(wins)) if wins else 0.0,
            "avg_loss": float(np.mean(losses)) if losses else 0.0,
        }

    oos_stats = stats(oos)
    train_stats = stats(train)
    val_stats = stats(val)

    rejected = False
    reject_reason = None
    if oos_stats["n"] < max(5, min_trades // 3):
        rejected = True
        reject_reason = "OOS sample too small"
    elif oos_stats.get("expectancy") is not None and oos_stats["expectancy"] < 0 and (
        oos_stats.get("profit_factor") or 0
    ) < 1.0:
        rejected = True
        reject_reason = "OOS expectancy negative and PF < 1"

    return {
        "status": "ok" if not rejected else "rejected",
        "strategy": "ema_cross_long_only",
        "n_bars": n,
        "n_trades": nt,
        "max_drawdown": max_dd,
        "fee_bps": fee_bps,
        "slippage_bps": slippage_bps,
        "train": train_stats,
        "validation": val_stats,
        "oos": oos_stats,
        "rejected": rejected,
        "reject_reason": reject_reason,
    }


class StrategyValidationAgent(BaseAgent):
    agent_id = "strategy_validation"
    agent_name = "Strategy Validation"
    weight = 0.08

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        asset = kwargs.get("asset") or (market_data.get("assets") or [None])[0]
        if not asset:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="No asset for strategy validation",
            )

        symbol = asset.get("symbol") or asset.get("id") or "unknown"
        ohlcv = asset.get("ohlcv") or {}
        closes = list(ohlcv.get("closes") or asset.get("sparkline_7d") or [])
        fee_bps = float(kwargs.get("fee_bps", 10.0))
        slippage_bps = float(kwargs.get("slippage_bps", 5.0))

        if len(closes) < 80:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation=f"Need longer history for backtest on {symbol} (have {len(closes)} bars)",
                input_summary={"symbol": symbol, "bars": len(closes)},
            )

        report = chronological_backtest(closes, fee_bps=fee_bps, slippage_bps=slippage_bps)

        if report.get("status") != "ok":
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="ok",
                signal="NO_TRADE",
                confidence=0.2,
                explanation=(
                    f"Strategy validation for {symbol}: {report.get('status')}. "
                    f"{report.get('reason') or report.get('reject_reason') or 'Insufficient evidence'}. "
                    "Do not treat unvalidated strategies as edge."
                ),
                supporting_indicators=report,
                input_summary={"symbol": symbol, "bars": len(closes)},
            )

        oos = report["oos"]
        exp = oos.get("expectancy") or 0.0
        pf = oos.get("profit_factor")
        signal = "HOLD"
        confidence = 0.4
        if exp > 0 and pf is not None and pf >= 1.2 and (oos.get("n") or 0) >= 5:
            signal = "BUY"
            confidence = min(0.65, 0.4 + min(exp * 5, 0.2))
        elif exp < 0:
            signal = "NO_TRADE"
            confidence = 0.5

        explanation = (
            f"EMA cross long-only OOS: n={oos.get('n')}, win_rate={oos.get('win_rate')}, "
            f"PF={pf}, expectancy={exp:.4f}, maxDD={report.get('max_drawdown'):.3f}. "
            "Chronological split; fees+slippage applied. Not a guarantee of future performance."
        )

        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            signal=signal,
            confidence=round(confidence, 3),
            explanation=explanation,
            supporting_indicators=report,
            input_summary={"symbol": symbol, "bars": len(closes)},
        )
