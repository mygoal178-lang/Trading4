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
    return {"agents": list_agents(), "count": len(list_agents())}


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
    market: str = Query("spot", description="spot | futures | forex"),
):
    """Run all specialist agents + chief + risk. Research-only output.

    Hierarchical pipeline: specialists → chief intelligence → risk veto → aggregation.
    """
    market = (market or "spot").lower()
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
            asset = {
                "id": key.lower(),
                "symbol": key.upper().replace("USDT", "") if key.upper().endswith("USDT") else key.upper(),
                "name": key.upper(),
                "price_usd": None,
                "sparkline_7d": [],
                "high_24h_usd": None,
                "low_24h_usd": None,
            }
        asset["market"] = market
        asset["market_type"] = market

    binance_meta: dict = {"used": False}
    if asset is not None and settings.binance_enabled and market in ("spot", "futures"):
        try:
            sym = symbol or asset.get("symbol") or ""
            if market == "futures" and not sym.upper().endswith("USDT"):
                sym = f"{sym}USDT"
            candles = await binance_public.get_klines(
                sym, interval=interval, limit=200, futures=(market == "futures")
            )
            closes = [c["close"] for c in candles]
            highs = [c["high"] for c in candles]
            lows = [c["low"] for c in candles]
            volumes = [c.get("volume", 0) for c in candles]
            if closes:
                asset["sparkline_7d"] = closes
                asset["price_usd"] = closes[-1]
                asset["high_24h_usd"] = max(highs[-24:]) if len(highs) >= 24 else max(highs)
                asset["low_24h_usd"] = min(lows[-24:]) if len(lows) >= 24 else min(lows)
                asset["ohlcv"] = {
                    "closes": closes,
                    "highs": highs,
                    "lows": lows,
                    "volumes": volumes,
                    "interval": interval,
                    "provider": "binance_public",
                    "market": market,
                }
                binance_meta = {
                    "used": True,
                    "interval": interval,
                    "candles": len(candles),
                    "provider": "binance_public",
                    "market": market,
                }
            try:
                depth = await binance_public.get_depth(sym, limit=20, futures=(market == "futures"))
                asset["order_book"] = depth
                binance_meta["depth_spread_bps"] = depth.get("spread_bps")
            except Exception:
                pass
            if market == "futures":
                try:
                    # Best-effort funding / OI if client supports it
                    if hasattr(binance_public, "get_funding_rate"):
                        fr = await binance_public.get_funding_rate(sym)
                        asset["funding_rate"] = fr
                    if hasattr(binance_public, "get_open_interest"):
                        oi = await binance_public.get_open_interest(sym)
                        asset["open_interest"] = oi
                except Exception:
                    pass
        except Exception as exc:
            binance_meta = {"used": False, "error": str(exc)}

    # Symbol/market guard: stamp expected identity into asset for agents
    if asset is not None:
        asset["_analysis_symbol"] = asset.get("symbol")
        asset["_analysis_market"] = market

    portfolio = paper_engine.status()
    results = await run_all_agents(
        snapshot,
        asset=asset,
        portfolio={
            "open_positions": portfolio["open_positions"],
            "daily_pnl_pct": portfolio["daily_pnl_pct"],
        },
        trade_history=paper_engine.trade_history,
        interval=interval,
        market=market,
        stale_data_seconds=settings.stale_data_seconds,
    )
    aggregation = aggregate_signals(results, asset=asset)

    return {
        "mode": "RESEARCH_ONLY",
        "live_trading": False,
        "symbol": asset.get("symbol") if asset else None,
        "market": market,
        "reference_price": asset.get("price_usd") if asset else None,
        "binance": binance_meta,
        "results": [r.model_dump() for r in results],
        "aggregation": aggregation.model_dump(),
        "trade_plan": aggregation.trade_plan,
        "pipeline": [
            "market_data_validation",
            "specialist_agents",
            "chief_market_intelligence",
            "risk_analyst",
            "final_validation",
            "consolidated_result",
        ],
        "how_to_read": {
            "signal": "BUY ~ lean long, SELL ~ lean short (futures/forex), HOLD/NO_TRADE ~ stand aside",
            "score": "Directional consensus only — NOT probability of profit",
            "trade_plan": "Research entry/SL/TP only — never auto-executed",
            "spot_rule": "Spot market never issues short recommendations",
            "warning": "Not financial advice. Research-only. You place any order yourself.",
        },
    }
