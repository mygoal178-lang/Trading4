# Phase 1 acceptance checklist

- [ ] Backend starts and `/health` returns `ok: true`.
- [ ] `/api/market/assets` returns up to 50 ranked assets.
- [ ] Market cache refreshes at the configured interval (minimum 30 seconds).
- [ ] WebSocket sends an initial snapshot and subsequent refresh events.
- [ ] Frontend displays assets, price, 24h change, market cap and volume.
- [ ] Search and sorting work.
- [ ] REST fallback works if WebSocket is unavailable.
- [ ] CORS is restricted to the deployed frontend origin.
- [ ] Supabase migration executes successfully.
- [ ] Railway health check succeeds.
- [ ] Vercel production build succeeds.

Phase 1 is not complete until these checks pass in the deployed environment.
