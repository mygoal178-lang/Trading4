# Scanner 200-pair fix

## Already applied on main
- `backend/app/api/scanner.py`: `max_pairs` default/limit is **200** (was 20/30)
- Rankings endpoint uses `settings.scanner_max_pairs` (200)
- Config already had `scanner_max_pairs: int = 200`

## Required: restore `backend/app/scanner/engine.py`
The engine file was corrupted during automated pushes. Replace it with the fixed version:

1. Download the fixed file from the conversation artifacts (`engine.py`), or apply these two changes to the last good version of `engine.py`:

```python
# In scan_universe (crypto path), change:
cap = min(max_pairs or settings.scanner_max_pairs, settings.scanner_max_pairs)
min_vol = max(float(min_quote_volume or 0), 500_000)

# And:
sem = asyncio.Semaphore(12)  # was 4
```

2. Frontend (optional ranking UI):
- `runScan(..., 200)` instead of 25
- Show ranked table by score

## Day-trader zip
The attached `day-trader-skill` zip is a **stock/Yahoo** skill pack (AAPL, TSLA, etc.). It does not merge cleanly into this Binance USDT crypto scanner. Keeping it out of the crypto app avoids broken imports.

## How to verify
```bash
curl -X POST 'http://localhost:8000/api/scanner/scan?market=spot&interval=1h&max_pairs=200'
# response should include scanned ~ up to 200 and ranked bullish/bearish by score
```
