import pytest

from app.agents import list_agents, get_agent, run_all_agents
from app.signal_engine import aggregate_signals


def test_registry_has_sixteen_agents():
    agents = list_agents()
    assert len(agents) >= 16
    ids = {a["agent_id"] for a in agents}
    assert "risk_analyst" in ids
    assert "market_scout" in ids
    assert "chief_intelligence" in ids
    assert "market_regime" in ids


@pytest.mark.asyncio
async def test_run_agents_empty_market():
    results = await run_all_agents({"assets": [], "status": "waiting", "count": 0})
    assert len(results) >= 16
    agg = aggregate_signals(results)
    assert agg.signal in ("NO_TRADE", "HOLD")


@pytest.mark.asyncio
async def test_market_scout_with_data():
    agent = get_agent("market_scout")
    assert agent is not None
    data = {
        "assets": [
            {"symbol": "BTC", "change_24h_pct": 5.0, "volume_24h_usd": 1e9},
            {"symbol": "ETH", "change_24h_pct": -2.0, "volume_24h_usd": 5e8},
        ],
        "status": "live",
        "count": 2,
    }
    result = await agent.run(data)
    assert result.status in ("ok", "skipped")
    assert result.agent_id == "market_scout"
