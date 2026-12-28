from fastapi import APIRouter, HTTPException, Query

from ..agents import get_agent, list_agents, run_all_agents
from ..config import settings
from ..market_data import market_data_service
from ..market_data.binance_public import binance_public
from ..paper_trading import paper_engine
from ..signal_engine import aggregate_signals

router = APIRouter(prefix="/api/agents", tags=["agents"])


@router.get("")
async def agents_list():
    return {"agents": list_agents()}


@router.get("/history")
async def agents_history():
    return {
        "runs": [],
        "note": "Agent run history requires Supabase agent_runs table population",
    }


@router.get("/{agent_id}")
async def agent_detail(agent_id: str):
    agent = get_agent(agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    return {
        "agent_id": agent.agent_id,
        "agent_name": agent.agent_name,
        "weight": agent.weight,
    }


@router.post("/run")
async def run_agents(
    symbol: str | None = None,
    interval: str = Query("1h", description="Binance kline interval when enriching series"),
):
    """Run all agents and return aggregation + research-only trade plan.

    When symbol is set and Binance public is enabled, OHLCV closes from Binance
    klines enrich the asset series (better than CoinGecko sparklines).
    """
    snapshot = await market_data_service.snapshot()
    asset = None
    if symbol:
        key = symbol.strip()
        for a in snapshot.get("assets") or []:
            if (
                a.get("symbol") == key.upper()
                or a.get("id") == key.lower()
                or a.get("symbol") == key
            ):
                asset = dict(a)
                break
        if asset is None:
            # Still allow Binance-only analysis for pairs not in top-50 CG list
            asset = {
                "id": key.lower(),
                "symbol": key.upper().replace("USDT", "") if key.upper().endswith("USDT") else key.upper(),
                "name": key.upper(),
                "price_usd": None,
                "sparkline_7d": [],
                "high_24h_usd": None,
                "low_24h_usd": None,
            }

    binance_meta: dict = {"used": False}
    if asset is not None and settings.binance_enabled:
        try:
            candles = await binance_public.get_klines(symbol or asset["symbol"], interval=interval, limit=200)
            closes = [c["close"] for c in candles]
            highs = [c["high"] for c in candles]
            lows = [c["low"] for c in candles]
            if closes:
                asset["sparkline_7d"] = closes
                asset["price_usd"] = closes[-1]
                asset["high_24h_usd"] = max(highs[-24:]) if len(highs) >= 24 else max(highs)
                asset["low_24h_usd"] = min(lows[-24:]) if len(lows) >= 24 else min(lows)
                asset["ohlcv"] = {
                    "closes": closes,
                    "highs": highs,
                    "lows": lows,
                    "interval": interval,
                    "provider": "binance_public",
                }
                binance_meta = {
                    "used": True,
                    "interval": interval,
                    "candles": len(candles),
                    "provider": "binance_public",
                }
            # Optional depth for liquidity context
            try:
                depth = await binance_public.get_depth(symbol or asset["symbol"], limit=20)
                asset["order_book"] = depth
                binance_meta["depth_spread_bps"] = depth.get("spread_bps")
            except Exception:
                pass
        except Exception as exc:
            binance_meta = {"used": False, "error": str(exc)}

    portfolio = paper_engine.status()
    results = await run_all_agents(
        snapshot,
        asset=asset,
        portfolio={
            "open_positions": portfolio["open_positions"],
            "daily_pnl_pct": portfolio["daily_pnl_pct"],
        },
        trade_history=paper_engine.trade_history,
    )
    aggregation = aggregate_signals(results, asset=asset)

    return {
        "mode": "RESEARCH_ONLY",
        "live_trading": False,
        "symbol": asset.get("symbol") if asset else None,
        "reference_price": asset.get("price_usd") if asset else None,
        "binance": binance_meta,
        "results": [r.model_dump() for r in results],
        "aggregation": aggregation.model_dump(),
        "trade_plan": aggregation.trade_plan,
        "how_to_read": {
            "signal": "BUY ~ lean long, SELL ~ lean short, HOLD/NO_TRADE ~ stand aside",
            "trade_plan": "Research entry/SL/TP only — never auto-executed",
            "binance": "Public klines/depth used when available; no API keys",
            "warning": "Not financial advice. You place any Binance order yourself.",
        },
    }
