# Trading3 — Spot & Futures Market Scanner

**Audit fixes applied:** health() shape, market API futures params, requirements dedupe, rankings geo-block errors, exchange-info market support.

**Upgraded:** Binance Spot + USDT-M Futures · **Forex majors (Yahoo Finance)** · full USDT pair scanner · interactive charts with entry/SL/TP overlays · multi-timeframe TA · research-only (no live orders).

---

# GrokTrade AI — Vercel Single Deploy

One repository. **One Vercel project. One Deploy button.**

Frontend (Vite/React) + Backend (FastAPI) run together via Vercel Services.

**No Railway. No separate backend deploy.**

---

## Deploy on Vercel (single project)

1. Push this repo to GitHub
2. Open [vercel.com/new](https://vercel.com/new)
3. Import the repository
4. **Root Directory:** leave as `./` (repo root)
5. Vercel will read root `vercel.json` and deploy both services
6. Click **Deploy**

That is it. Frontend and backend share the same domain.

### After deploy

Optional environment variables (Vercel → Project → Settings → Environment Variables):

| Name | Value | Notes |
|------|--------|--------|
| `CORS_ORIGINS` | `https://your-project.vercel.app` | Use the exact deployed frontend origin; do not use `*` with credentials. |
| `BINANCE_ENABLED` | `true` | Public market data only |
| `SUPABASE_ENABLED` | `false` | Optional |

No API keys required for public market data / paper trading.

---

## Project structure

```
/
├── vercel.json          ← single-deploy config (Services)
├── frontend/            ← Vite + React UI
├── backend/             ← FastAPI + AI agents + paper trading
├── supabase/            ← optional migrations
├── docs/
└── README.md
```

### Routing (same domain)

| Path | Service |
|------|---------|
| `/api/*` | Backend (FastAPI) |
| `/health` | Backend |
| everything else | Frontend |

Frontend calls `/api/...` on the same origin (no extra API URL needed).

---

## Local development

### Backend
```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### Frontend
```bash
cd frontend
npm install
# For local backend:
echo 'VITE_API_BASE_URL=http://localhost:8000' > .env
npm run dev
```

Or use `vercel dev` from the repo root if you have Vercel CLI.

---

## Features

- Top assets market snapshot (CoinGecko) plus a separate dynamic Binance USDT pair directory
- Spot and USDT-M Futures scanner (up to 200 highest-volume eligible USDT pairs per scan; adjust server cap carefully)
- **Forex majors & crosses** (EURUSD, GBPUSD, USDJPY, … + Gold/Silver proxies) via Yahoo Finance public chart API
- Binance + Forex pair search, candlestick charts, periodic candle refresh and ATR-based entry-zone / SL / TP overlays
- Spot bearishness is informational only; short plans are shown for Futures **and Forex**
- 10 AI agents with risk veto + trade plan
- Virtual paper-trading engine (no real money)
- Frontend polls the CoinGecko market snapshot every 60s; chart candles refresh every 15s and chart analysis every 60s

## Safety

No private exchange keys. No live orders. Paper trading only.
