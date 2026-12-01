import numpy as np
import pandas as pd
import pytest

from quant import fundamentals as f
from quant.errors import DataUnavailableError


def _stmt(rows: dict, dates) -> pd.DataFrame:
    """Forma que entrega Yahoo ya ordenada: filas = fechas, columnas = partidas."""
    return pd.DataFrame(rows, index=pd.to_datetime(dates), dtype=float)


@pytest.fixture
def statements():
    q = pd.date_range("2025-03-31", periods=5, freq="QE")
    a = pd.to_datetime(["2022-12-31", "2023-12-31", "2024-12-31", "2025-12-31"])
    income_q = _stmt(
        {
            "Total Revenue": [100, 110, 120, 130, 140],
            "Gross Profit": [50, 55, 60, 65, 70],
            "Operating Income": [20, 22, 24, 26, 28],
            "Net Income": [10, 11, 12, 13, 14],
            "Diluted EPS": [1.0, 1.1, 1.2, 1.3, 1.4],
        },
        q,
    )
    balance_q = _stmt(
        {
            "Stockholders Equity": [100] * 5,
            "Total Assets": [400] * 5,
            "Long Term Debt": [50] * 5,
            "Current Debt": [10] * 5,
            "Current Assets": [200] * 5,
            "Current Liabilities": [100] * 5,
            "Inventory": [40] * 5,
            "Ordinary Shares Number": [10] * 5,
        },
        q,
    )
    cash_q = _stmt(
        {"Free Cash Flow": [5, 6, 7, 8, 9], "Capital Expenditure": [-3] * 5, "Repurchase Of Capital Stock": [-2] * 5}, q
    )
    income_a = _stmt({"Total Revenue": [100, 110, 121, 133.1], "Diluted EPS": [1.0, 1.1, 1.21, 1.331]}, a)
    return f.Statements(
        info={"trailingPE": 20.0, "forwardPE": 18.0, "currentPrice": 120.0, "marketCap": 1200.0},
        income_q=income_q,
        balance_q=balance_q,
        cashflow_q=cash_q,
        income_a=income_a,
        balance_a=pd.DataFrame(),
        cashflow_a=pd.DataFrame(),
        eps_est=pd.DataFrame(
            {
                "avg": [1.5, 1.6, 6.0, 6.6],
                "low": [1.4, 1.5, 5.5, 6.0],
                "high": [1.6, 1.7, 6.5, 7.0],
                "growth": [0.07, 0.03, 0.18, 0.10],
                "numberOfAnalysts": [20, 18, 30, 28],
            },
            index=["0q", "+1q", "0y", "+1y"],
        ),
        rev_est=pd.DataFrame(
            {
                "avg": [150.0, 160.0, 600.0, 650.0],
                "low": [140.0, 150.0, 580.0, 620.0],
                "high": [160.0, 170.0, 620.0, 680.0],
                "growth": [0.10, 0.08, 0.15, 0.08],
            },
            index=["0q", "+1q", "0y", "+1y"],
        ),
    )


def test_derived_metrics(statements):
    m = f.build_metrics(statements, "Q")
    last = m.iloc[-1]
    assert last["gross_margin"] == pytest.approx(50.0)
    assert last["net_margin"] == pytest.approx(10.0)
    assert last["roe"] == pytest.approx(14 * 4 / 100 * 100)  # anualizado
    assert last["debt_equity"] == pytest.approx(0.6)  # (50 + 10) / 100
    assert last["current_ratio"] == pytest.approx(2.0)
    assert last["quick_ratio"] == pytest.approx(1.6)  # (200 - 40) / 100
    assert last["capex"] == 3  # se muestra en positivo
    assert last["buybacks"] == 2
    assert last["fcf_ps"] == pytest.approx((6 + 7 + 8 + 9) / 10)  # 12 meses por acción


def test_missing_items_become_nan_not_errors(statements):
    m = f.build_metrics(statements, "Q")
    assert m["inventory"].notna().all()
    assert m["deferred_revenue"].isna().all()


def test_growth_previous(statements):
    g = f.growth_previous(statements)
    assert g.loc["Ingresos", "1A"] == pytest.approx(0.10)
    assert g.loc["Ingresos", "3A"] == pytest.approx(0.10)
    assert np.isnan(g.loc["Ingresos", "5A"])  # Yahoo solo entrega ~4 años


def test_growth_forward_and_estimates_table(statements):
    g = f.growth_forward(statements)
    assert g.loc["Utilidad por acción", "Año actual"] == pytest.approx(0.18)
    assert g.loc["Ingresos", "Trim. siguiente"] == pytest.approx(0.08)
    q = f.estimates_table(statements, "Q")
    assert q["Periodo"].tolist() == ["T2 2026", "T3 2026"]  # sigue al último trimestre reportado (T1 2026)
    assert q["EPS"].tolist() == [1.5, 1.6] and q["Analistas"].tolist() == [20, 18]
    assert f.estimates_table(statements, "A")["Periodo"].tolist() == ["2026", "2027"]


def test_ttm_uses_last_four_quarters(statements):
    t = f.ttm(statements)
    assert t["revenue"] == 110 + 120 + 130 + 140
    assert t["equity"] == 100 and np.isnan(t["cash"])


def test_valuation_table_and_multiples(statements):
    v = f.valuation_table(statements)
    assert v.loc["P/E", "12M"] == 20.0 and v.loc["P/E", "Próx. 12M"] == pytest.approx(120 / (3.1 + 2.7 * 1.10))
    assert v.loc["P/E", "2026 (est.)"] == pytest.approx(120 / 6.0)
    assert v.loc["P/S", "2027 (est.)"] == pytest.approx(1200 / 650)
    assert np.isnan(v.loc["EV/EBITDA", "2026 (est.)"])
    assert f.multiples(statements.info)["P/E (12 meses)"] == 20.0


def test_valuation_history_uses_price_at_period_end(statements):
    m = f.build_metrics(statements, "Q")
    px = pd.Series(100.0, index=pd.date_range("2024-01-01", "2026-06-30", freq="D"))
    v = f.valuation_history(m, "Q", px)
    assert v["pe"].iloc[:3].isna().all()  # faltan 4 trimestres de EPS
    assert v["pe"].iloc[-1] == pytest.approx(100 / (1.1 + 1.2 + 1.3 + 1.4))


def test_eps_history_is_tidied():
    raw = pd.DataFrame(
        {"EPS Estimate": [1.9, 2.0], "Reported EPS": [np.nan, 2.1], "Surprise(%)": [np.nan, 5.0]},
        index=pd.to_datetime(["2026-11-02 15:00", "2026-07-30 16:00"]).tz_localize("America/New_York"),
    )
    out = f._tidy_eps_history(raw)
    assert out.index.is_monotonic_increasing and out.index.tz is None
    assert out.columns.tolist() == ["estimate", "actual", "surprise"]


def test_fetch_rejects_instruments_without_statements(monkeypatch):
    class Fake:
        info = {}
        quarterly_income_stmt = quarterly_balance_sheet = quarterly_cashflow = None
        income_stmt = balance_sheet = cashflow = earnings_estimate = revenue_estimate = None

    monkeypatch.setattr(f.yf, "Ticker", lambda t: Fake())
    with pytest.raises(DataUnavailableError):
        f.fetch_statements("SPY")


def test_no_statements_message_names_the_instrument():
    etf = f._no_statements_message("NFXL", {"quoteType": "ETF", "longName": "Direxion Daily NFLX Bull 2X ETF"})
    assert "NFXL es un ETF (Direxion Daily NFLX Bull 2X ETF)" in etf and "acciones de empresas" in etf
    assert "No encontré" in f._no_statements_message("ZZZZ", {})


def test_ntm_uses_two_estimated_quarters_plus_grown_year_ago_quarters(statements):
    eps, rev = f.ntm_estimates(statements)
    # EPS: 1.5 + 1.6 + (1.3 + 1.4) x (1 + 0.10) ; ingresos: 150 + 160 + (130 + 140) x (1 + 0.08)
    assert eps == pytest.approx(3.1 + 2.7 * 1.10)
    assert rev == pytest.approx(310 + 270 * 1.08)
    statements.eps_est = pd.DataFrame()
    assert f.ntm_estimates(statements)[0] != f.ntm_estimates(statements)[0]  # sin estimados: NaN
