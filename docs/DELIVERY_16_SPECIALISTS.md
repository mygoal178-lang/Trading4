# Delivery — 16-Specialist Upgrade

## Implemented features

1. **6 new specialist agents** with functional logic (not placeholders):
   - Market Regime Detection (ADX proxy, ATR%, Bollinger bandwidth)
   - Multi-Timeframe Confluence (only available TFs; alignment score)
   - Order Flow & Liquidity (book imbalance, spread, funding, OI)
   - Strategy Validation (chronological EMA backtest, fees/slippage, OOS)
   - News & Fundamental (provider-driven; INSUFFICIENT_DATA if unavailable)
   - Chief Market Intelligence (agreement/conflict, freshness, invalidation)

2. **Hierarchical pipeline**: specialists → chief → risk → aggregation.

3. **Extended aggregation result**: directional score, evidence, conflicts, regime, MTF, freshness, invalidation, chief classification.

4. **Market rules**: Spot never recommends shorts; futures funding/OI enrichment.

5. **Secrets removed** from `config.py` and `.env.example` (rotate any previously exposed FCS keys).

6. **Optional LLM client** with validation, timeout, retries, budget, cache.

7. **Tests** for new agents, missing data, conflicts, spot no-short, backtest samples.

8. **Architecture doc**: `docs/ARCHITECTURE_16_SPECIALISTS.md`.

## Preserved

- React + TypeScript frontend, TradingChart, scanner, paper trading
- FastAPI backend, Binance spot/futures, Forex path, indicators
- Existing 10 agents (still registered and executed)

## How to run tests

```bash
cd backend
pip install -r requirements.txt
PYTHONPATH=. pytest tests/ -q
```

## Deployment

Same as before (Vercel single project or local uvicorn + vite).  
Set env vars from `.env.example` — especially `FCS_*` if using forex, and never commit keys.

## Remaining limitations

- Full multi-TF series requires the API layer to attach `multi_tf` per symbol (primary interval always used).
- News requires `NEWS_PROVIDER` + `NEWS_API_KEY`.
- LLM is optional and does not invent prices; disabled by default.
- Frontend AI Intelligence dashboard uses extended aggregation fields from `/api/agents/run`.
- No live exchange execution (by design).

## Security note

Rotate the FCS API key that was previously committed in `.env.example` / `config.py` defaults.  
New defaults are empty strings; keys must be supplied via environment.
