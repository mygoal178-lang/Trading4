from fastapi import APIRouter

from ..config import settings
from ..database import db_health
from ..market_data import market_data_service
from ..market_data.binance_public import binance_public
from ..websocket import manager

router = APIRouter(tags=["health"])


@router.get("/health")
async def health():
    market = await market_data_service.health()
    db = await db_health()
    binance = {"status": "disabled", "healthy": False}
    if settings.binance_enabled:
        try:
            binance = await binance_public.health()
        except Exception as exc:
            binance = {"status": "unavailable", "healthy": False, "error": str(exc)}

    overall = "healthy"
    if market["status"] in ("unavailable", "waiting") and not market.get("assets_loaded"):
        overall = "degraded"
    if market["status"] == "unavailable":
        overall = "degraded"
    if db["status"] == "unavailable":
        overall = "degraded" if overall == "healthy" else overall
    if settings.binance_enabled and not binance.get("healthy", False):
        # Binance public is optional for CoinGecko top list, but required for scanner/charts
        overall = "degraded" if overall == "healthy" else overall

    return {
        "ok": overall in ("healthy", "degraded"),
        "status": overall,
        "service": "groktrade-api",
        "phase": "phase-1",
        "market": market,
        "binance_public": binance,
        "database": db,
        "websocket_connections": manager.connection_count,
        "live_trading": False,
    }


@router.get("/health/database")
async def health_database():
    return await db_health()


@router.get("/health/market")
async def health_market():
    return await market_data_service.health()


@router.get("/health/binance")
async def health_binance():
    if not settings.binance_enabled:
        return {"status": "disabled", "healthy": False, "trading_enabled": False}
    return await binance_public.health()
