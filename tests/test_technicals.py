import numpy as np
import pandas as pd

from quant.technicals import compute_technicals, momentum_label, rsi, snapshot, trend_label


def test_rsi_bounds_and_extremes():
    up = pd.Series(np.arange(1, 101, dtype=float))
    down = pd.Series(np.arange(100, 0, -1, dtype=float))
    assert rsi(up).iloc[-1] == 100
    assert rsi(down).iloc[-1] < 1
    mixed = rsi(pd.Series(np.random.default_rng(0).normal(100, 2, 200)))
    assert mixed.dropna().between(0, 100).all()


def test_technicals_have_no_lookahead(prices):
    full = compute_technicals(prices)
    part = compute_technicals(prices.iloc[:300])
    pd.testing.assert_frame_equal(full.iloc[:300], part)


def test_labels():
    assert trend_label(110, 105, 100) == "Alcista"
    assert trend_label(90, 95, 100) == "Bajista"
    assert trend_label(110, 95, 100) == "Mixta"
    assert trend_label(100, float("nan"), float("nan")) == "Sin datos"
    assert momentum_label(75) == "Sobrecompra"
    assert momentum_label(25) == "Sobreventa"
    assert momentum_label(50) == "Neutral"


def test_snapshot_consistency(prices):
    p = prices.assign(High=prices["Close"] * 1.01, Low=prices["Close"] * 0.99)
    s = snapshot(p)
    assert s.low_52w <= s.price <= s.high_52w * 1.0001
    assert 0 <= s.from_high_52w < 1
    assert s.trend in {"Alcista", "Bajista", "Mixta"}
