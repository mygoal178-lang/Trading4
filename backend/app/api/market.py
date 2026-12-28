from fastapi import APIRouter, HTTPException, Query

from ..config import settings
from ..core.exceptions import MarketDataError
from ..market_data import market_data_service
from ..market_data.binance_public import binance_public, to_binance_symbol

router = APIRouter(prefix="/api/market", tags=["market"])


@router.get("/assets")
async def get_assets():
    # On-demand refresh for serverless (no background worker on Vercel)
    snap = await market_data_service.snapshot()
    if snap["count"] == 0 or snap.get("stale"):
        try:
            await market_data_service.refresh()
            snap = await market_data_service.snapshot()
        except MarketDataError as exc:
            if snap["count"] == 0:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            snap = await market_data_service.snapshot()
    return snap


@router.get("/assets/{coin_id}")
async def get_asset(coin_id: str):
    snapshot = await market_data_service.snapshot()
    for asset in snapshot["assets"]:
        if asset["id"] == coin_id or asset.get("symbol") == coin_id.upper():
            return asset
    raise HTTPException(status_code=404, detail="Asset not found")


@router.get("/overview")
async def market_overview():
    snap = await market_data_service.snapshot()
    assets = snap["assets"]
    gainers = sum(1 for a in assets if (a.get("change_24h_pct") or 0) > 0)
    losers = sum(1 for a in assets if (a.get("change_24h_pct") or 0) < 0)
    total_mcap = sum(a.get("market_cap_usd") or 0 for a in assets)
    total_vol = sum(a.get("volume_24h_usd") or 0 for a in assets)
    avg_change = (
        sum((a.get("change_24h_pct") or 0) for a in assets) / len(assets) if assets else 0
    )
    breadth = "neutral"
    if assets:
        ratio = gainers / max(len(assets), 1)
        if ratio >= 0.6:
            breadth = "risk_on"
        elif ratio <= 0.4:
            breadth = "risk_off"
    return {
        "count": snap["count"],
        "status": snap["status"],
        "updated_at": snap["updated_at"],
        "gainers": gainers,
        "losers": losers,
        "avg_change_24h_pct": round(avg_change, 3),
        "breadth": breadth,
        "total_market_cap_usd": total_mcap,
        "total_volume_24h_usd": total_vol,
        "stale": snap.get("stale", False),
        "error": snap.get("error"),
    }


@router.get("/candles")
async def get_candles(
    symbol: str = Query(...),
    interval: str = Query("1h"),
    limit: int = Query(200, ge=1, le=1500),
    market: str = Query("spot", description="spot or futures"),
):
    if not settings.binance_enabled:
        raise HTTPException(status_code=503, detail="Binance public adapter disabled")
    if market not in ("spot", "futures"):
        raise HTTPException(status_code=400, detail="market must be spot or futures")
    try:
        candles = await binance_public.get_klines(symbol, interval=interval, limit=limit, market=market)  # type: ignore[arg-type]
        return {
            "symbol": to_binance_symbol(symbol),
            "interval": interval,
            "market": market,
            "count": len(candles),
            "candles": candles,
            "provider": "binance_public",
            "trading": False,
        }
    except MarketDataError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/candles/multi")
async def get_candles_multi(
    symbol: str = Query(...),
    intervals: str = Query("15m,1h,4h,1d", description="Comma-separated Binance intervals"),
    limit: int = Query(100, ge=10, le=500),
    market: str = Query("spot", description="spot or futures"),
):
    """Fetch several timeframes at once for multi-TF research."""
    if not settings.binance_enabled:
        raise HTTPException(status_code=503, detail="Binance public adapter disabled")
    if market not in ("spot", "futures"):
        raise HTTPException(status_code=400, detail="market must be spot or futures")
    out = {}
    errors = {}
    for part in intervals.split(","):
        iv = part.strip()
        if not iv:
            continue
        try:
            candles = await binance_public.get_klines(symbol, interval=iv, limit=limit, market=market)  # type: ignore[arg-type]
            closes = [c["close"] for c in candles]
            out[iv] = {
                "count": len(candles),
                "last_close": closes[-1] if closes else None,
                "change_pct": (
                    round((closes[-1] / closes[0] - 1) * 100, 3) if len(closes) > 1 and closes[0] else None
                ),
                "candles": candles,
            }
        except Exception as exc:
            errors[iv] = str(exc)
    return {
        "symbol": to_binance_symbol(symbol),
        "market": market,
        "timeframes": out,
        "errors": errors or None,
        "provider": "binance_public",
        "trading": False,
    }


@router.get("/depth")
async def get_depth(
    symbol: str = Query(...),
    limit: int = Query(20),
    market: str = Query("spot", description="spot or futures"),
):
    if not settings.binance_enabled:
        raise HTTPException(status_code=503, detail="Binance public adapter disabled")
    if market not in ("spot", "futures"):
        raise HTTPException(status_code=400, detail="market must be spot or futures")
    try:
        return await binance_public.get_depth(symbol, limit=limit, market=market)  # type: ignore[arg-type]
    except MarketDataError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exp
    except Exception as exp:
        raise HTTPException(status_code=502, detail=str(exc)) from exp


@router.get("/ticker")
async def get_ticker(
    symbol: str = Query(...),
    market: str = Query("spot", description="spot or futures"),
):
    if not settings.binance_enabled:
        raise HTTPException(status_code=503, detail="Binance public adapter disabled")
    if market not in ("spot", "futures"):
        raise HTTPException(status_code=400, detail="market must be spot or futures")
    try:
        return await binance_public.get_ticker_24h(symbol, market=market)  # type: ignore[arg-type]
    except MarketDataError as exp:
        raise HTTPException(status_code=400, detail=str(exc)) from exp
    except Exception as exp:
        raise HTTPException(status_code=502, detail=str(exc)) from exp


@router.get("/exchange-info")
async def exchange_info(
    symbol: str = Query(..., description="e.g. BTC or BTCUSDT"),
    market: str = Query("spot", description="spot or futures"),
):
    """Public symbol filters (tick/step/min notional) to help manual order sizing."""
    if not settings.binance_enabled:
        raise HTTPException(status_code=503, detail="Binance public adapter disabled")
    if market not in ("spot", "futures"):
        raise HTTPException(status_code=400, detail="market must be spot or futures")
    try:
        pair = to_binance_symbol(symbol)
        data = await binance_public.get_exchange_info(market)  # type: ignore[arg-type]
        info = next((item for item in data.get("symbols", []) if item.get("symbol") == pair), None)
        if not info:
            raise HTTPException(status_code=404, detail=f"Symbol not found on Binance {market}")
        return {
            "symbol": info.get("symbol"),
            "status": info.get("status"),
            "base_asset": info.get("base_asset") or info.get("baseAsset"),
            "quote_asset": info.get("quote_asset") or info.get("quoteAsset"),
            "tick_size": info.get("tick_size"),
            "step_size": info.get("step_size"),
            "min_qty": info.get("min_qty"),
            "min_notional": info.get("min_notional"),
            "market": market,
            "provider": "binance_public",
            "trading": False,
            "note": "Use these filters when placing manual orders on Binance. GrokTrade does not place orders.",
        }
    except HTTPException:
        raise
    except Exception as exp:
        raise HTTPException(status_code=502, detail=str(exc)) from exp
