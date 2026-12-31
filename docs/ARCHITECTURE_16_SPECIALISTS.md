# Trading4 — 16-Specialist Multi-Agent Market Intelligence

## Architecture

```
Market data validation
    → Specialist agents (parallel)
    → Chief Market Intelligence Agent
    → Risk Analyst (veto)
    → Final aggregation
    → Consolidated research result
```

### Original agents (preserved)

| ID | Role |
|----|------|
| market_scout | Broad market context |
| trend_analyst | EMA trend |
| volume_analyst | Volume structure |
| momentum_analyst | RSI/MACD-style momentum |
| volatility_analyst | ATR / vol regime |
| price_structure | Support/resistance |
| liquidity_analyst | Liquidity heuristics |
| sentiment_analyst | Sentiment proxy |
| risk_analyst | Portfolio risk + veto |
| journal_analyst | Trade journal context |

### New specialists

| ID | Role |
|----|------|
| market_regime | Trending / ranging / high-low vol + transition risk |
| mtf_confluence | Multi-timeframe alignment (only available TFs) |
| order_flow | Order book imbalance, spread, funding, OI |
| strategy_validation | Chronological backtest, no look-ahead |
| news_fundamental | Configurable news; INSUFFICIENT_DATA if none |
| chief_intelligence | Reviews all, challenges weak evidence, consolidates |

## Market rules

- **Spot**: no short recommendations (SELL → NO_TRADE).
- **Futures**: funding rate + open interest when available.
- **Forex**: separate data path; never reuse Binance crypto series as FX.

## Final result fields

- `signal`: BUY | SELL | HOLD | NO_TRADE  
- `directional_consensus_score`: weighted agreement (−1..1), **not** P(profit)  
- `confidence`: internal confidence, not calibrated probability unless history exists  
- `evidence_supporting` / `conflicting_evidence`  
- `participating_agents` / `skipped_agents`  
- `data_freshness`, `market_regime`, `timeframe_alignment`  
- `invalidation_conditions`  
- `chief_classification`  
- Research-only `trade_plan` (never auto-executed)

## LLM layer

Optional (`LLM_ENABLED`). Interprets verified consensus JSON only.  
Strict Pydantic validation, timeout, retries, budget, cache.  
On failure → deterministic path unchanged.

## Security

- No exchange execution keys.  
- No secrets in frontend.  
- FCS / news / LLM keys via environment only.  
- Previously hardcoded FCS keys removed from `config.py` and `.env.example`.

## Testing

```bash
cd backend
pytest tests/ -q
```

## Limitations

- News agent returns INSUFFICIENT_DATA without a configured provider.  
- Multi-TF confluence uses only timeframes present in the payload.  
- Strategy validation is a deterministic EMA-cross example, not a universal edge finder.  
- LLM calibration of confidence is not implemented (would need labeled outcomes).  
- Forex depth/order-book quality depends on the FCS feed.  
