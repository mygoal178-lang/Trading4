from __future__ import annotations

from typing import Any

from .base import AgentResult, BaseAgent

# In-memory journal until DB-backed history is wired
_JOURNAL: list[dict[str, Any]] = []


class JournalAnalystAgent(BaseAgent):
    agent_id = "journal_analyst"
    agent_name = "Journal Analyst"
    weight = 0.05

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        prior_results = kwargs.get("prior_results") or []
        trade_history = kwargs.get("trade_history") or []

        entry = {
            "market_status": market_data.get("status"),
            "asset_count": market_data.get("count"),
            "agent_signals": [
                {"id": getattr(r, "agent_id", None), "signal": getattr(r, "signal", None), "confidence": getattr(r, "confidence", None)}
                for r in prior_results
            ],
        }
        _JOURNAL.append(entry)
        if len(_JOURNAL) > 500:
            del _JOURNAL[:-500]

        wins = sum(1 for t in trade_history if (t.get("pnl") or 0) > 0)
        losses = sum(1 for t in trade_history if (t.get("pnl") or 0) < 0)
        total = wins + losses
        win_rate = (wins / total) if total else None

        # Journal does not change strategy; only reports
        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            signal="HOLD",
            confidence=0.3,
            explanation=(
                f"Recorded decision. Journal size={len(_JOURNAL)}. "
                + (f"Historical win rate={win_rate:.1%}." if win_rate is not None else "No closed trades yet.")
            ),
            supporting_indicators={
                "journal_size": len(_JOURNAL),
                "win_rate": win_rate,
                "closed_trades": total,
            },
            timeframe="session",
        )
