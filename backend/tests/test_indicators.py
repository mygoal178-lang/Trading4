import numpy as np

from app.indicators import ema, rsi, macd, bollinger_bands, volume_sma


def test_ema_basic():
    values = list(range(1, 31))
    result = ema(values, 10)
    assert result is not None
    assert result > 0


def test_rsi_bounds():
    up = list(range(1, 40))
    r = rsi(up, 14)
    assert r is not None
    assert 0 <= r <= 100


def test_macd_structure():
    values = [100 + np.sin(i / 5) * 5 for i in range(80)]
    m = macd(values)
    assert "macd" in m and "signal" in m and "histogram" in m


def test_bollinger():
    values = [100.0] * 25
    bb = bollinger_bands(values, 20)
    assert bb["middle"] == 100.0
    assert bb["upper"] is not None


def test_volume_sma():
    vols = [1000.0] * 30
    assert volume_sma(vols, 20) == 1000.0
