import pandas as pd
import pytest

from views import fundamentals_charts as c


@pytest.fixture
def metrics():
    idx = pd.date_range("2025-09-30", periods=4, freq="QE")
    return pd.DataFrame({"revenue": [100e9, 110e9, 120e9, 130e9], "eps": [1.0, 1.1, 1.2, 1.3]}, index=idx)


@pytest.fixture
def est():
    return pd.DataFrame({"label": ["T3 2026 (est.)", "T4 2026 (est.)"], "value": [140e9, 150e9]})


def test_projection_bars_follow_actuals_with_dashed_separator(metrics, est):
    fig = c.bars(metrics, "Q", "Ingresos", [("revenue", "Ingresos", "blue")], est=est)
    bar = fig.data[0]
    assert list(bar.y) == [100, 110, 120, 130, 140, 150]          # miles de millones; real y proyectado
    assert list(bar.marker.opacity) == [1.0] * 4 + [0.45] * 2    # lo proyectado va más claro
    assert fig.layout.showlegend is False                         # una sola serie: sin leyenda
    (line,) = fig.layout.shapes
    assert line.x0 == line.x1 == 3.5 and line.line.dash == "dash"


def test_growth_includes_projections(metrics, est):
    fig = c.bars(metrics, "Q", "Ingresos", [("revenue", "Ingresos", "blue")], est=est, growth="prev")
    y = list(fig.data[0].y)
    assert len(y) == 6 and y[-2] == pytest.approx((140 / 130 - 1) * 100)
    assert fig.layout.yaxis.ticksuffix == "%"


def test_no_estimates_means_no_separator(metrics):
    fig = c.bars(metrics, "Q", "Ingresos", [("revenue", "Ingresos", "blue")])
    assert not fig.layout.shapes and fig.data[0].marker.opacity is None


def test_missing_series_returns_none(metrics):
    assert c.bars(metrics.assign(inventory=float("nan")), "Q", "Inventario", [("inventory", "Inv", "orange")]) is None


def test_grouped_bars_show_legend(metrics):
    fig = c.bars(metrics, "Q", "Dos", [("revenue", "A", "blue"), ("eps", "B", "amber")])
    assert fig.layout.showlegend is True


def test_dual_axis_lines():
    idx = pd.date_range("2025-09-30", periods=4, freq="QE")
    m = pd.DataFrame({"debt_equity": [1.5, 1.4, 1.2, 1.0], "debt_assets": [30.0, 28.0, 26.0, 25.0]}, index=idx)
    fig = c.lines(m, "Q", "Ratios", [("debt_equity", "D/E", "blue"), ("debt_assets", "D/A", "amber")], "x", dual=True)
    assert fig.data[1].yaxis == "y2" and fig.layout.yaxis2.side == "right"
