import pytest

from quant import projection as pr


def test_simple_example_from_design_doc():
    """AAPL: 8.84 x 1.212^5 = 23.12; x 38.6 = $892.39; total +165.1%, anual 21.5%."""
    r = pr.project(pr.Params(start_eps=8.84, current_price=336.64, growth=[21.2] * 5, future_pe=38.6))
    assert r.projected_eps == pytest.approx(23.12, abs=0.01)
    assert r.projected_price == pytest.approx(892.39, abs=0.5)
    assert r.total_return == pytest.approx(1.651, abs=0.002)
    assert r.annual_return == pytest.approx(0.215, abs=0.001)
    assert r.price[0] == 336.64 and len(r.price) == 6          # el primer punto es el precio actual


def test_advanced_example_from_design_doc():
    """MoS 15, dilución 1, recompras 2, dividendo 1.06 (+5%): $797.62, 136.9%, dividendos $6.15."""
    p = pr.Params(8.84, 336.64, [21.2] * 5, 38.6, mos=15, dilution=1, buybacks=2, dividend=1.06, dividend_growth=5)
    r = pr.project(p)
    assert r.projected_eps == pytest.approx(24.30, abs=0.05)             # el sitio muestra 24.31
    assert r.projected_price_pre_mos == pytest.approx(938.38, abs=2.5)
    assert r.projected_price == pytest.approx(797.62, abs=2.0)
    assert r.total_return == pytest.approx(1.369, abs=0.01)
    assert r.annual_return == pytest.approx(0.188, abs=0.002)
    assert r.dividends == pytest.approx(6.15, abs=0.01)
    assert r.return_incl_dividends == pytest.approx(1.388, abs=0.01)


def test_growth_by_year_is_applied_in_order():
    path = pr.eps_path(10.0, [10.0, 20.0])
    assert path == pytest.approx([10.0, 11.0, 13.2])


def test_weighted_is_probability_average():
    cur = 100.0
    mk = lambda g: pr.project(pr.Params(10.0, cur, [g] * 2, 10.0))  # noqa: E731
    res = {"Bear": mk(0.0), "Base": mk(10.0), "Bull": mk(20.0)}
    w = pr.weighted(res, {"Bear": 25, "Base": 50, "Bull": 25})
    expected = 0.25 * res["Bear"].price[-1] + 0.5 * res["Base"].price[-1] + 0.25 * res["Bull"].price[-1]
    assert w.projected_price == pytest.approx(expected)
    assert w.price[0] == cur


def test_negative_prices_do_not_crash_annual_return():
    r = pr.project(pr.Params(-5.0, 100.0, [10.0] * 3, 20.0))
    assert r.annual_return != r.annual_return                      # NaN, no excepción


def test_saved_projections_roundtrip(tmp_path):
    f = tmp_path / "p.json"
    assert pr.load_saved(f) == []
    pr.save_projection({"ticker": "AAPL", "price": 892.0}, f)
    pr.save_projection({"ticker": "MSFT", "price": 500.0}, f)
    saved = pr.load_saved(f)
    assert [s["ticker"] for s in saved] == ["AAPL", "MSFT"] and "fecha" in saved[0]
    pr.clear_saved(f)
    assert pr.load_saved(f) == []
