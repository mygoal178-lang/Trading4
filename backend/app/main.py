"""GrokTrade AI FastAPI application entrypoint."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware

from .api.agents import router as agents_router
from .api.health import router as health_router
from .api.market import router as market_router
from .api.paper import router as paper_router
from .api.research import router as research_router
from .api.signals import router as signals_router
from .api.scanner import router as scanner_router
from .config import settings
from .core.logging import setup_logging
from .market_data import market_data_service
from .websocket import manager, websocket_loop

setup_logging()
logger = logging.getLogger("groktrade")


async def market_refresh_loop() -> None:
    while True:
        try:
            assets = await market_data_service.refresh()
            await manager.broadcast({
                "type": "market_snapshot",
                "data": await market_data_service.snapshot(),
            }, channel="market")
            logger.info("Refreshed %s crypto assets", len(assets))
        except Exception as exc:
            logger.exception("Market refresh failed")
            await market_data_service.set_error(str(exc))
            await manager.broadcast({
                "type": "market_error",
                "data": await market_data_service.snapshot(),
            }, channel="market")
        await asyncio.sleep(max(settings.market_refresh_seconds, 30))


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Serverless-friendly lifespan.

    On Vercel each invocation is short-lived, so we do NOT start a permanent
    background refresh loop. Market data is refreshed on-demand when endpoints
    are called (see market router). Locally you can still rely on frontend polling.
    """
    logger.info(
        "GrokTrade API starting | refresh=%ss | top=%s | binance=%s | supabase=%s | mode=serverless-safe",
        settings.market_refresh_seconds,
        settings.top_asset_count,
        settings.binance_enabled,
        settings.supabase_configured,
    )
    # One best-effort warm-up (ignored if it fails / times out)
    try:
        await market_data_service.refresh()
    except Exception as exc:
        logger.warning("Initial market warm-up skipped: %s", exc)
    yield
    logger.info("GrokTrade API shutdown")


app = FastAPI(
    title="GrokTrade AI API",
    version="1.0.0",
    description=(
        "Cryptocurrency market intelligence and paper-trading platform. "
        "This service never places real-money trades."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(market_router)
app.include_router(agents_router)
app.include_router(signals_router)
app.include_router(paper_router)
app.include_router(research_router)
app.include_router(scanner_router)


@app.websocket("/ws/market")
async def ws_market(websocket: WebSocket):
    ok = await manager.connect(websocket, channel="market")
    if not ok:
        return
    try:
        await websocket.send_text(json.dumps({
            "type": "market_snapshot",
            "data": await market_data_service.snapshot(),
        }, default=str))
        await websocket_loop(websocket, channel="market")
    finally:
        manager.disconnect(websocket)


@app.websocket("/ws/{channel}")
async def ws_channel(websocket: WebSocket, channel: str):
    ok = await manager.connect(websocket, channel=channel)
    if not ok:
        return
    try:
        if channel == "market":
            await websocket.send_text(json.dumps({
                "type": "market_snapshot",
                "data": await market_data_service.snapshot(),
            }, default=str))
        await websocket_loop(websocket, channel=channel)
    finally:
        manager.disconnect(websocket)
