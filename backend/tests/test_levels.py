from app.signal_engine.levels import build_trade_plan


def _asset():
    # Synthetic rising series
    spark = [100 + i * 0.2 for i in range(80)]
    return {
        "symbol": "BTC",
        "price_usd": spark[-1],
        "sparkline_7d": spark,
        "high_24h_usd": max(spark),
        "low_24h_usd": min(spark),
    }


def test_long_plan_has_levels():
    plan = build_trade_plan("BUY", _asset())
    assert plan["research_only"] is True
    assert plan["bias"] == "LONG"
    assert plan["suggested_entry"] is not None
    assert plan["stop_loss"] is not None
    assert plan["take_profit_1"] is not None
    assert plan["stop_loss"] < plan["suggested_entry"] < plan["take_profit_1"]
    assert plan["risk_reward_1"] is not None and plan["risk_reward_1"] >= 1.0


def test_short_plan_has_levels():
    plan = build_trade_plan("SELL", _asset())
    assert plan["bias"] == "SHORT"
    assert plan["stop_loss"] > plan["suggested_entry"] > plan["take_profit_1"]


def test_hold_has_no_directional_levels():
    plan = build_trade_plan("HOLD", _asset())
    assert plan["bias"] == "NONE"
    assert plan["suggested_entry"] is None
