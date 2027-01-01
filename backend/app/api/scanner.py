"""Scanner API: universe scan, single-pair analysis, rankings."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..config import settings
from ..core.exceptions import MarketDataError
from ..market_data.binance_public import binance_public
from ..market_data.forex_public import forex_public
from ..scanner import scanner_engine

router = APIRouter(prefix="/api/scanner", tags=["scanner"])


@router.get("/pairs")
async def list_pairs(
    market: str = Query("spot"),
    search: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=10, le=200),
):
    if market not in ("spot", "futures", "forex"):
        raise HTTPException(400, "market must be spot, futures, or forex")
    if market == "forex":
        symbols = forex_public.list_pairs()
        if search:
            q = search.strip().upper()
            symbols = [
                s for s in symbols
                if q in (s.get("symbol") or "")
                or q in (s.get("base_asset") or "")
                or q in (s.get("name") or "").upper()
            ]
        total = len(symbols)
        start = (page - 1) * page_size
        return {
            "market": "forex",
            "total": total,
            "page": page,
            "page_size": page_size,
            "pairs": symbols[start : start + page_size],
            "provider": "yahoo_finance_or_fcs",
        }
    if not settings.binance_enabled:
        raise HTTPException(503, "Binance disabled")
    try:
        # Prefer ticker-derived list (lighter than full exchangeInfo ~18MB)
        # Use the same market as requested (spot→spot, futures→futures)
        tick_market = "futures" if market == "futures" else "spot"
        tickers = await binance_public.get_ticker_24h(None, market=tick_market)  # type: ignore[arg-type]
        if not isinstance(tickers, list):
            raise MarketDataError("Unexpected ticker response")
        symbols = []
        for t in tickers:
            sym = t.get("symbol")
            if not sym or not str(sym).endswith("USDT"):
                continue
            base = str(sym)[:-4]
            symbols.append({
                "symbol": sym,
                "base_asset": base,
                "quote_asset": "USDT",
                "market": market,
                "status": "TRADING",
                "quote_volume": t.get("quote_volume"),
                "price_change_pct": t.get("price_change_pct"),
            })
        symbols.sort(key=lambda s: float(s.get("quote_volume") or 0), reverse=True)
    except Exception as exc:
        try:
            info = await binance_public.get_exchange_info(market)  # type: ignore[arg-type]
            symbols = info.get("symbols") or []
        except Exception as exc2:
            raise HTTPException(502, f"Binance pairs unavailable: {exc2}") from exp2 if False else exc2
    if search:
        q = search.strip().upper()
        symbols = [s for s in symbols if q in (s.get("symbol") or "") or q in (s.get("base_asset") or "")]
    total = len(symbols)
    start = (page - 1) * page_size
    return {
        "market": market, "total": total, "page": page, "page_size": page_size,
        "pairs": symbols[start : start + page_size], "provider": "binance_public",
    }


@router.get("/analyze")
async def analyze(
    symbol: str = Query(...),
    market: str = Query("spot"),
    interval: str = Query("1h"),
    force: bool = Query(False),
):
    if market not in ("spot", "futures", "forex"):
        raise HTTPException(400, "market must be spot, futures, or forex")
    if market != "forex" and not settings.binance_enabled:
        raise HTTPException(503, "Binance disabled")
    try:
        result = await scanner_engine.get_cached_or_analyze(
            symbol, market=market, interval=interval, force=force  # type: ignore[arg-type]
        )
        return result.to_dict()
    except MarketDataError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:
        raise HTTPException(502, str(e)) from e


@router.post("/scan")
async def run_scan(
    market: str = Query("spot"),
    interval: str = Query("1h"),
    max_pairs: int = Query(200, ge=5, le=200),
    min_quote_volume: float = Query(100_000, ge=0, description="Min 24h quote volume (USDT). Lower = more pairs."),
):
    if market not in ("spot", "futures", "forex"):
        raise HTTPException(400, "market must be spot, futures, or forex")
    if market != "forex" and not settings.binance_enabled:
        raise HTTPException(503, "Binance disabled")
    try:
        result = await scanner_engine.scan_universe(
            market=market,  # type: ignore[arg-type]
            interval=interval, max_pairs=max_pairs, min_quote_volume=min_quote_volume,
        )
        if result.get("status") == "error":
            return result
        return result
    except Exception as e:
        raise HTTPException(502, str(e)) from e


@router.get("/rankings")
async def rankings(market: str = Query("spot"), interval: str = Query("1h")):
    if market not in ("spot", "futures", "forex"):
        raise HTTPException(400, "market must be spot, futures, or forex")
    last = scanner_engine.last_rankings()
    if last.get("status") in ("ok", "degraded", "busy") and last.get("market") == market and last.get("interval") == interval:
        return last
    try:
        return await scanner_engine.scan_universe(
            market=market,  # type: ignore[arg-type]
            interval=interval,
            max_pairs=settings.scanner_max_pairs if market != "forex" else 40,
            min_quote_volume=100_000,
        )
    except Exception as e:
        msg = str(e)
        if "451" in msg or "restricted location" in msg.lower():
            raise HTTPException(
                503,
                detail="Binance geo-blocked from this region. Forex still works; try market=forex.",
            ) from e
        raise HTTPException(502, str(e)) from e
