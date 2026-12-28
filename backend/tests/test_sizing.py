from app.research.sizing import position_size, risk_reward


def test_position_size_long():
    r = position_size(
        account_equity=1000,
        risk_percent=0.5,
        entry=50000,
        stop=49000,
        side="LONG",
    )
    assert r["ok"] is True
    assert abs(r["suggested_qty"] - 0.005) < 1e-9
    assert abs(r["loss_if_stopped_usd"] - 5.0) < 1e-6


def test_risk_reward():
    r = risk_reward(100, 95, 110, side="LONG")
    assert r["ok"] is True
    assert r["risk_reward"] == 2.0
