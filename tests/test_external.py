"""Tests de los módulos con datos externos, usando mocks (sin red)."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from quant import config, data, options, rates, screener
from quant.errors import DataUnavailableError


# ── data ──
def test_validate_ticker():
    assert data.validate_ticker(" spy ") == "SPY"
    with pytest.raises(ValueError):
        data.validate_ticker("DROP TABLE;")


def test_load_prices_rejects_short_history(monkeypatch, prices):
    monkeypatch.setattr(data.yf, "download", lambda *a, **k: prices.iloc[:20])
    with pytest.raises(DataUnavailableError):
        data.load_prices("SPY")


# ── rates ──
def test_probabilities_hike_and_cut():
    d = date(2026, 10, 10)
    hike = rates.probabilities_from_rates(3.88, 3.925, date(2026, 10, 28), d)
    assert hike.p_sube == pytest.approx(0.18, abs=0.01) and hike.p_baja == 0
    cut = rates.probabilities_from_rates(3.88, 3.755, date(2026, 10, 28), d)
    assert cut.p_baja == pytest.approx(0.5, abs=0.01)
    assert hike.p_sube + hike.p_baja + hike.p_mantiene == pytest.approx(1 + hike.p_sube * 0 + hike.p_baja)


def test_next_meeting_and_calendar_end():
    assert rates.next_meeting(date(2026, 10, 10)) == date(2026, 10, 28)
    assert rates.next_meeting(date(2030, 1, 1)) is None


def test_fed_probabilities_without_calendar_raises_friendly(monkeypatch):
    with pytest.raises(DataUnavailableError):
        rates.fed_probabilities(date(2030, 1, 1))


def test_implied_rate_uses_next_month_when_no_meeting():
    r1 = rates.implied_post_meeting_rate(3.88, date(2026, 10, 28), lambda y, m: 3.9 if (y, m) == (2026, 11) else 0)
    assert r1 == 3.9


def test_meeting_path_counts_missing():
    futures = {(2026, 10): 3.9, (2026, 12): 4.0}      # falta noviembre
    path, missing = rates.meeting_path(date(2026, 10, 10), months=3, futures=futures)
    assert missing == 1 and len(path) == 2


def test_fetch_future_rates_reorders_and_skips_missing(monkeypatch):
    cols = pd.MultiIndex.from_product([["Close"], ["ZQV26.CBT", "ZQX26.CBT"]])
    raw = pd.DataFrame([[96.1, np.nan]], columns=cols)   # orden alfabético del servicio; X sin datos
    monkeypatch.setattr(rates.yf, "download", lambda *a, **k: raw)
    out = rates.fetch_future_rates([(2026, 11), (2026, 10)])
    assert out == {(2026, 10): pytest.approx(3.9)}


# ── options ──
def test_pick_chooses_closest_expiry():
    exps = ["2026-10-16", "2026-10-30", "2026-12-18"]
    assert options._pick(exps, 1, 30, (7, 21), today=date(2026, 10, 10)) == ["2026-10-16", "2026-10-30"]


def test_classify_bias():
    assert options.classify_bias(0.5, 0.0) == "Optimista"
    assert options.classify_bias(1.5, 0.1) == "Defensivo"
    assert options.classify_bias(0.85, 0.05) == "Neutral"
    assert options.classify_bias(float("nan"), 0.0) == "Sin datos"


def test_gamma_is_finite_and_zero_without_iv():
    g = options._gamma(100.0, np.array([90.0, 100.0, 110.0]), np.array([0.2, 0.2, 0.0]), 0.1)
    assert np.isfinite(g).all() and g[2] == 0


def test_iv_near_handles_empty_and_nan():
    empty = pd.DataFrame({"strike": [], "impliedVolatility": []})
    assert np.isnan(options._iv_near(empty, 100))
    df = pd.DataFrame({"strike": [95, 100, 105], "impliedVolatility": [0.3, np.nan, 0.2]})
    assert options._iv_near(df, 100) in (0.3, 0.2)


# ── screener ──
def test_screener_filters_by_drop(monkeypatch):
    cons = pd.DataFrame({"Ticker": ["AAA", "BBB"], "Empresa": ["A", "B"], "Sector": ["Tech", "Tech"]})
    monkeypatch.setattr(screener, "sp500_constituents", lambda: cons)
    cols = pd.MultiIndex.from_product([["AAA", "BBB"], ["High", "Close"]])
    raw = pd.DataFrame([[100, 90, 100, 99], [100, 40, 100, 98]], columns=cols)
    raw.columns = pd.MultiIndex.from_tuples([("AAA", "High"), ("AAA", "Close"), ("BBB", "High"), ("BBB", "Close")])
    raw = pd.DataFrame({("AAA", "High"): [100, 100], ("AAA", "Close"): [90, 40],
                        ("BBB", "High"): [100, 100], ("BBB", "Close"): [99, 98]})
    monkeypatch.setattr(screener.yf, "download", lambda *a, **k: raw)
    out = screener.drawdown_table(0.5)
    assert out["Ticker"].tolist() == ["AAA"]
    assert out.attrs["failed_batches"] == 0


def test_screener_all_batches_fail(monkeypatch):
    monkeypatch.setattr(screener, "sp500_constituents",
                        lambda: pd.DataFrame({"Ticker": ["AAA"], "Empresa": ["A"], "Sector": ["Tech"]}))

    def boom(*a, **k):
        raise RuntimeError("red caída")
    monkeypatch.setattr(screener.yf, "download", boom)
    with pytest.raises(DataUnavailableError):
        screener.drawdown_table(0.5)


def test_config_thresholds_consistent():
    assert config.PC_OPTIMISTA < config.PC_DEFENSIVO
    assert config.FED_WATCH < config.FED_ALERT


# ── valuación ──
def test_classify_pe():
    from quant.valuation import classify_pe
    assert classify_pe(8.0) == "Barata"
    assert classify_pe(20.0) == "Neutral"
    assert classify_pe(40.0) == "Cara"
    assert classify_pe(float("nan")) == "Sin dato"
    assert classify_pe(float("nan"), eps=-2.1) == "Sin ganancias"
    assert classify_pe(-5.0) == "Sin ganancias"


def test_sectors_are_translated():
    assert set(config.SECTORS_ES) >= {"Information Technology", "Health Care", "Real Estate"}
    assert all(v for v in config.SECTORS_ES.values())


def test_nasdaq_constituents_handle_footnote_columns(monkeypatch):
    rows = "".join(f"<tr><td>T{i}</td><td>Empresa {i}</td><td>Technology</td></tr>" for i in range(60))
    html = ("<table><tr><th>Ticker</th><th>Company</th><th>ICB Industry[2]</th></tr>" + rows + "</table>")
    monkeypatch.setattr(screener, "http_get_text", lambda url: html)
    cons = screener.constituents("nasdaq100")
    assert len(cons) == 60 and list(cons.columns) == ["Ticker", "Empresa", "Sector"]
    assert set(cons["Sector"]) == {"Tecnología"}


def test_constituents_rejects_changed_format(monkeypatch):
    monkeypatch.setattr(screener, "http_get_text", lambda url: "<table><tr><th>X</th></tr><tr><td>1</td></tr></table>")
    with pytest.raises(DataUnavailableError):
        screener.constituents("nasdaq100")


def _fake_screen(per_sector: int):
    """yf.screen falso: `per_sector` acciones por sector, entregadas en páginas."""

    def screen(query, size, offset, **k):
        sector = str(query).split("sector")[-1]
        n = min(size, per_sector - offset)
        quotes = [{"symbol": f"S{abs(hash(sector)) % 997}X{offset + i}", "longName": f"Empresa {offset + i}",
                   "marketCap": 5e9} for i in range(max(n, 0))]
        return {"total": per_sector, "quotes": quotes}

    return screen


def test_nyse_constituents_pages_through_every_sector(monkeypatch):
    monkeypatch.setattr(screener, "SCREEN_PAGE", 3)
    monkeypatch.setattr(screener.yf, "screen", _fake_screen(7))
    cons = screener.nyse_constituents(2e9)
    assert list(cons.columns) == ["Ticker", "Empresa", "Sector", "Capitalización"]
    assert len(cons) == 7 * len(screener.YAHOO_SECTORS)
    assert {"Salud", "Financieras", "Consumo discrecional"} <= set(cons["Sector"])


def test_nyse_constituents_rejects_empty_or_failed_answers(monkeypatch):
    monkeypatch.setattr(screener.yf, "screen", _fake_screen(0))
    with pytest.raises(DataUnavailableError):
        screener.nyse_constituents()

    def boom(*a, **k):
        raise RuntimeError("caído")

    monkeypatch.setattr(screener.yf, "screen", boom)
    with pytest.raises(DataUnavailableError):
        screener.nyse_constituents()


def test_nyse_drawdown_passes_size_filter_to_the_list(monkeypatch):
    cons = pd.DataFrame({"Ticker": ["BIG"], "Empresa": ["B"], "Sector": ["Salud"], "Capitalización": [5e9]})
    sizes = []
    monkeypatch.setattr(screener, "nyse_constituents", lambda min_cap: sizes.append(min_cap) or cons)
    prices = pd.DataFrame({("BIG", "High"): [100, 100], ("BIG", "Close"): [90, 40]})
    monkeypatch.setattr(screener.yf, "download", lambda chunk, **k: prices)
    out = screener.drawdown_table(0.5, index="nyse", min_cap=1e9)
    assert sizes == [1e9] and out["Ticker"].tolist() == ["BIG"]
