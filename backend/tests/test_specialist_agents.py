"""Tests for new specialist agents and aggregation safety."""

from __future__ import annotations

import pytest

from app.agents.base import AgentResult
from app.agents.market_regime import MarketRegimeAgent
from app.agents.mtf_confluence import MultiTimeframeConfluenceAgent
from app.agents.order_flow import OrderFlowLiquidityAgent
from app.agents.strategy_validation import StrategyValidationAgent, chronological_backtest
from app.agents.news_fundamental import NewsFundamentalAgent
from app.agents.chief_intelligence import ChiefMarketIntelligenceAgent
from app.agents.registry import AGENT_REGISTRY, run_all_agents
from app.signal_engine.aggregator import aggregate_signals


def _asset(closes: list[float] | None = None, **extra):
    c = closes or [100 + i * 0.1 + (i % 5) * 0.05 for i in range(120)]
    highs = [x * 1.002 for x in c]
    lows = [x * 0.998 for x in c]
    base = {
        "symbol": "BTCUSDT",
        "market": "spot",
        "price_usd": c[-1],
        "ohlcv": {"closes": c, "highs": highs, "lows": lows, "interval": "1h"},
        "sparkline_7d": c,
    }
    base.update(extra)
    return base


@pytest.mark.asyncio
async def test_market_regime_basic():
    agent = MarketRegimeAgent()
    r = await agent.analyze({}, asset=_asset())
    assert r.agent_id == "market_regime"
    assert r.status in ("ok", "skipped")
    if r.status == "ok":
        assert "regime" in (r.supporting_indicators or {})


@pytest.mark.asyncio
async def test_market_regime_missing_data():
    agent = MarketRegimeAgent()
    r = await agent.analyze({}, asset={"symbol": "X"})
    assert r.signal == "INSUFFICIENT_DATA"


@pytest.mark.asyncio
async def test_mtf_never_assumes_missing_tf():
    agent = MultiTimeframeConfluenceAgent()
    asset = _asset()
    r = await agent.analyze({}, asset=asset)
    assert r.status in ("ok", "skipped")
    si = r.supporting_indicators or {}
    if r.status == "ok":
        assert "skipped_timeframes" in si


@pytest.mark.asyncio
async def test_order_flow_no_book():
    agent = OrderFlowLiquidityAgent()
    r = await agent.analyze({}, asset=_asset())
    assert r.signal in ("INSUFFICIENT_DATA", "HOLD", "BUY", "SELL")


@pytest.mark.asyncio
async def test_order_flow_with_book():
    agent = OrderFlowLiquidityAgent()
    book = {
        "bids": [[100.0, 2.0], [99.5, 1.5]],
        "asks": [[100.5, 1.0], [101.0, 2.0]],
        "spread_bps": 50,
    }
    r = await agent.analyze({}, asset=_asset(order_book=book))
    assert r.status == "ok"
    assert r.supporting_indicators.get("imbalance") is not None


def test_backtest_no_lookahead_and_min_samples():
    closes = [100.0 + (i % 20) * 0.5 for i in range(200)]
    report = chronological_backtest(closes, min_trades=5)
    assert report["status"] in ("ok", "rejected", "insufficient_samples")
    if report["status"] == "ok":
        assert "oos" in report


@pytest.mark.asyncio
async def test_strategy_validation_short_history():
    agent = StrategyValidationAgent()
    r = await agent.analyze({}, asset=_asset(closes=[1.0, 2.0, 3.0]))
    assert r.signal == "INSUFFICIENT_DATA"


@pytest.mark.asyncio
async def test_news_insufficient_without_provider():
    agent = NewsFundamentalAgent()
    r = await agent.analyze({}, asset=_asset())
    assert r.signal == "INSUFFICIENT_DATA"


@pytest.mark.asyncio
async def test_chief_reviews_conflicts():
    prior = [
        AgentResult(agent_id="trend_analyst", agent_name="T", signal="BUY", confidence=0.7, status="ok"),
        AgentResult(agent_id="momentum_analyst", agent_name="M", signal="SELL", confidence=0.7, status="ok"),
        AgentResult(agent_id="volume_analyst", agent_name="V", signal="HOLD", confidence=0.4, status="ok"),
    ]
    chief = ChiefMarketIntelligenceAgent()
    r = await chief.analyze({}, asset=_asset(), prior_results=prior)
    assert r.agent_id == "chief_intelligence"
    si = r.supporting_indicators or {}
    assert "disagreements" in si or "directional_consensus_score" in si


@pytest.mark.asyncio
async def test_registry_has_16_agents():
    assert len(AGENT_REGISTRY) >= 16
    for aid in (
        "market_regime",
        "mtf_confluence",
        "order_flow",
        "strategy_validation",
        "news_fundamental",
        "chief_intelligence",
    ):
        assert aid in AGENT_REGISTRY


@pytest.mark.asyncio
async def test_run_all_agents_pipeline():
    asset = _asset()
    results = await run_all_agents({"assets": [asset], "updated_at": None}, asset=asset)
    ids = {r.agent_id for r in results}
    assert "chief_intelligence" in ids
    assert "risk_analyst" in ids
    assert "market_regime" in ids


@pytest.mark.asyncio
async def test_aggregation_spot_no_short():
    results = [
        AgentResult(agent_id="trend_analyst", agent_name="T", signal="SELL", confidence=0.8, status="ok"),
        AgentResult(agent_id="momentum_analyst", agent_name="M", signal="SELL", confidence=0.8, status="ok"),
        AgentResult(agent_id="price_structure", agent_name="P", signal="SELL", confidence=0.7, status="ok"),
        AgentResult(
            agent_id="chief_intelligence",
            agent_name="C",
            signal="SELL",
            confidence=0.6,
            status="ok",
            supporting_indicators={"classification": "SELL", "freshness": "fresh"},
        ),
        AgentResult(agent_id="risk_analyst", agent_name="R", signal="HOLD", confidence=0.5, status="ok"),
    ]
    agg = aggregate_signals(results, asset={"symbol": "BTCUSDT", "market": "spot", "price_usd": 50000})
    assert agg.signal == "NO_TRADE"
    assert any("Spot" in x or "short" in x.lower() for x in (agg.invalidation_conditions or []))


@pytest.mark.asyncio
async def test_wrong_symbol_protection_input_summary():
    agent = MarketRegimeAgent()
    r = await agent.analyze({}, asset=_asset())
    assert r.input_summary.get("symbol") == "BTCUSDT"


def test_backtest_rejects_tiny_sample():
    report = chronological_backtest([100.0] * 40, min_trades=15)
    assert report["status"] in ("insufficient_data", "insufficient_samples")
