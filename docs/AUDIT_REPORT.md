# Trading3 Repository Audit & Fix Notes

This report describes the uploaded `Trading3-Spot-Futures-Scanner.zip` source tree. It is not a claim of successful live deployment.

## Existing capabilities found
- FastAPI backend with public Binance Spot and USDT-M Futures market data.
- Exchange-info pair listing, OHLCV candles, ticker, depth, funding-rate and open-interest adapters.
- Deterministic technical indicators and multi-timeframe scanner.
- Entry, stop-loss and take-profit calculations.
- Lightweight Charts candlestick and volume chart with price-line overlays.
- React dashboard with market selector, timeframe controls and bullish/bearish ranking lists.
- Optional Supabase market snapshot persistence and paper-trading modules.

## Issues corrected in this update
1. Manual scanner button was requesting only 50 pairs although backend configuration allowed up to 200. It now requests 200.
2. Rankings endpoint was limited to 60 pairs. It now uses the configured 200-pair cap.
3. The chart page did not offer a searchable Binance-pair selector. It now loads pair suggestions from the backend and supports symbol lookup.
4. Candles were fetched only on selection/timeframe changes. The chart now refreshes candles every 15 seconds and analysis every 60 seconds.
5. Trade levels could remain attached to a setup downgraded to waiting/neutral by multi-timeframe checks. Such levels are now cleared.
6. Bearish Spot conditions could display a short trade plan. Spot bearish analysis is now informational and does not expose short levels.
7. `/api/market/exchange-info` called the internal HTTP helper with an invalid argument signature. It now uses the cached exchange-info adapter.
8. CORS defaults no longer include wildcard origin when credentials are enabled. Set the deployed frontend URL in `CORS_ORIGINS`.
9. Chart now marks an ATR-based entry-zone band around the calculated entry level.

## Known limitations / deployment requirements
- Scanner universe is intentionally capped at 200 pairs per scan to manage Binance public API load. It does not mean every Binance listing is analyzed in one request.
- Pair search uses Binance exchange-info data; it is separate from the CoinGecko top-50 market overview.
- AI agent modules are deterministic specialist analyses unless an optional LLM provider is configured; they are not 16 independent predictive models.
- No live orders are placed and no private Binance API credentials are required.
- Supabase persistence is optional and requires applying migrations and configuring server-side environment variables.
- Frontend production build and backend pytest could not be fully executed in this environment because dependencies were not available and outbound package installation was blocked. Run the commands below before deployment.

## Verification commands
Backend: `cd backend && pip install -r requirements.txt && pytest -q`
Frontend: `cd frontend && npm install && npm run build`

Configure `CORS_ORIGINS` with the exact deployed frontend origin(s). Never place service-role or exchange private keys in frontend environment variables.
