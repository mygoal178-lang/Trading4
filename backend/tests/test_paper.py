from app.paper_trading import PaperTradingEngine


def test_paper_buy_sell_cycle():
    eng = PaperTradingEngine()
    eng.start()
    # Max risk 0.5% of $1000 => $5 notional; use tiny size
    buy = eng.place_order("BTC", "BUY", 0.00005, 50000)  # $2.5 notional
    assert buy["accepted"] is True, buy
    assert eng.balance_usdt < eng.starting_balance
    assert "BTC" in eng.positions
    sell = eng.place_order("BTC", "SELL", 0.00005, 51000)
    assert sell["accepted"] is True, sell
    assert "BTC" not in eng.positions


def test_paper_risk_limits():
    eng = PaperTradingEngine()
    eng.start()
    # Oversized relative to 0.5% risk on 1000 balance => $5 max
    result = eng.place_order("ETH", "BUY", 1.0, 3000)
    assert result["accepted"] is False


def test_paper_requires_start():
    eng = PaperTradingEngine()
    result = eng.place_order("BTC", "BUY", 0.00005, 50000)
    assert result["accepted"] is False
