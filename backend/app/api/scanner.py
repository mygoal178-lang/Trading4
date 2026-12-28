"""Scanner API: universe scan, single-pair analysis, rankings."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..config import settings
from ..core.exceptions import MarketDataError
from ..market_data.binance_public import binance_public
from ..scanner import scanner_engine

router = APIRouter(prefix="/api/scanner", tags=["scanner"])


@router.get("/pairs")
async def list_pairs(
    market: str = Query("spot"),
    search: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=10, le=200),
):
    if market not in ("spot", "futures"):
        raise HTTPException(400, "market must be spot or futures")
    if not settings.binance_enabled:
        raise HTTPException(503, "Binance disabled")
    try:
        info = await binance_public.get_exchange_info(market)  # type: ignore[arg-type]
    except Exception as exc:
        raise HTTPException(502, str(exc)) from exc
    symbols = info.get("symbols") or []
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
    if market not in ("spot", "futures"):
        raise HTTPException(400, "market must be spot or futures")
    if not settings.binance_enabled:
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
    max_pairs: int = Query(200, ge=10, le=200),
    min_quote_volume: float = Query(1_000_000, ge=0),
):
    if market not in ("spot", "futures"):
        raise HTTPException(400, "market must be spot or futures")
    if not settings.binance_enabled:
        raise HTTPException(503, "Binance disabled")
    try:
        return await scanner_engine.scan_universe(
            market=market,  # type: ignore[arg-type]
            interval=interval, max_pairs=max_pairs, min_quote_volume=min_quote_volume,
        )
    except Exception as e:
        raise HTTPException(502, str(e)) from e


@router.get("/rankings")
async def rankings(market: str = Query("spot"), interval: str = Query("1h")):
    last = scanner_engine.last_rankings()
    if last.get("status") == "ok" and last.get("market") == market and last.get("interval") == interval:
        return last
    try:
        return await scanner_engine.scan_universe(
            market=market,  # type: ignore[arg-type]
            interval=interval,
            max_pairs=min(60, settings.scanner_max_pairs),
            min_quote_volume=2_000_000,
        )
    except Exception as e:
        msg = str(e)
        if "451" in msg or "restricted location" in msg.lower():
            raise HTTPException(
                503,
                "Binance public API is blocked from this server region (HTTP 451). "
                "Run the backend from a non-restricted network/VPS.",
            ) from e
        raise HTTPException(502, msg) from e


@router.get("/exchange-info")
async def exchange_info(market: str = Query("spot")):
    if market not in ("spot", "futures"):
        raise HTTPException(400, "market must be spot or futures")
    try:
        return await binance_public.get_exchange_info(market)  # type: ignore[arg-type]
    except Exception as e:
        raise HTTPException(502, str(e)) from e
