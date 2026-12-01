import pandas as pd
import pytest

from quant import fundamentals as f
from quant import sec


def _facts(eps_rows, revenue_rows=()):
    def entries(rows, unit):
        return {
            "units": {unit: [{"start": s, "end": e, "val": v, "filed": fl, "form": "10-K"} for s, e, v, fl in rows]}
        }

    return {
        "facts": {
            "us-gaap": {
                "EarningsPerShareDiluted": entries(eps_rows, "USD/shares"),
                "Revenues": entries(revenue_rows, "USD"),
            }
        }
    }


def _splits(*pairs):
    return pd.Series([r for _, r in pairs], index=pd.to_datetime([d for d, _ in pairs]).tz_localize("America/New_York"))


def test_eps_is_adjusted_by_splits_after_the_filing_date():
    """Netflix: 2022 se publicó como 9.95 (enero 2025); la división 10:1 fue en nov 2025 -> 0.995."""
    facts = _facts(
        [
            ("2022-01-01", "2022-12-31", 9.95, "2025-01-27"),
            ("2023-01-01", "2023-12-31", 12.03, "2025-01-27"),
            ("2023-01-01", "2023-12-31", 1.20, "2026-01-23"),  # reexpresado después: gana la presentación más reciente
            ("2025-01-01", "2025-12-31", 2.53, "2026-01-23"),
        ]
    )
    hist = sec.build_history(facts, _splits(("2025-11-17", 10.0)))
    assert hist["eps"].round(3).tolist() == [0.995, 1.2, 2.53]


def test_only_annual_10k_entries_are_used():
    facts = _facts(
        [
            ("2024-01-01", "2024-03-31", 0.5, "2024-04-30"),  # trimestre: se ignora
            ("2024-01-01", "2024-12-31", 2.0, "2025-02-01"),
        ]
    )
    assert sec.build_history(facts, None)["eps"].tolist() == [2.0]


def test_split_factor_ignores_earlier_splits():
    s = _splits(("2014-06-09", 7.0), ("2020-08-31", 4.0))
    assert sec.split_factor(s, pd.Timestamp("2015-01-01")) == 4.0
    assert sec.split_factor(s, pd.Timestamp("2021-01-01")) == 1.0
    assert sec.split_factor(None, pd.Timestamp("2021-01-01")) == 1.0


def test_missing_contact_blocks_requests(monkeypatch, tmp_path):
    monkeypatch.delenv("SEC_CONTACT", raising=False)
    monkeypatch.setattr(sec, "CONTACT_FILE", tmp_path / "nope.txt")
    with pytest.raises(sec.DataUnavailableError):
        sec._headers()


def test_growth_uses_sec_history_for_5_and_10_years(monkeypatch):
    idx = pd.to_datetime([f"{y}-12-31" for y in range(2014, 2026)])
    hist = pd.DataFrame(
        {"revenue": [100.0 * 1.1**i for i in range(12)], "eps": [1.0 * 1.2**i for i in range(12)]}, index=idx
    )
    yahoo = pd.DataFrame(
        {"Total Revenue": [hist["revenue"].iloc[-1]], "Diluted EPS": [hist["eps"].iloc[-1]]}, index=idx[-1:]
    ).T
    st = f.Statements(
        info={},
        income_q=pd.DataFrame(),
        balance_q=pd.DataFrame(),
        cashflow_q=pd.DataFrame(),
        income_a=f._tidy(yahoo),
        balance_a=pd.DataFrame(),
        cashflow_a=pd.DataFrame(),
        sec_history=hist,
    )
    g = f.growth_previous(st)
    assert g.loc["Ingresos", "10A"] == pytest.approx(0.10)
    assert g.loc["Utilidad por acción", "5A"] == pytest.approx(0.20)
    assert g.loc["Flujo de caja libre", "5A"] != g.loc["Flujo de caja libre", "5A"]  # sin SEC: sigue vacío


# ───────── últimos 12 meses ─────────
def _entry(start, end, val, filed, form="10-Q"):
    return {"start": start, "end": end, "val": val, "filed": filed, "form": form}


def _revenue_facts():
    """Año fiscal = año calendario. 2024: 100 (Q1=20, 6M=45, 9M=72). 2025: Q1=30, 6M=66, 9M=105."""
    rows = [
        _entry("2024-01-01", "2024-12-31", 100.0, "2025-02-01", "10-K"),
        _entry("2024-01-01", "2024-03-31", 20.0, "2024-05-01"),
        _entry("2024-01-01", "2024-06-30", 45.0, "2024-08-01"),
        _entry("2024-01-01", "2024-09-30", 72.0, "2024-11-01"),
        _entry("2025-01-01", "2025-03-31", 30.0, "2025-05-01"),
        _entry("2025-01-01", "2025-06-30", 66.0, "2025-08-01"),
        _entry("2025-01-01", "2025-09-30", 105.0, "2025-11-01"),
    ]
    return {"facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}


def test_ttm_is_prior_fy_plus_ytd_minus_prior_ytd():
    ttm = sec.ttm_series(sec.duration_entries(_revenue_facts(), sec.REVENUE_CONCEPTS, "USD"))
    # 3M 2025: 100 + 30 - 20 = 110 ; 6M: 100 + 66 - 45 = 121 ; 9M: 100 + 105 - 72 = 133
    assert ttm[pd.Timestamp("2025-03-31")] == 110.0
    assert ttm[pd.Timestamp("2025-06-30")] == 121.0
    assert ttm[pd.Timestamp("2025-09-30")] == 133.0
    assert ttm[pd.Timestamp("2024-12-31")] == 100.0  # cierre de año fiscal: es el propio año


def test_ttm_growth_compares_against_the_same_quarter_n_years_ago():
    idx = pd.to_datetime(["2023-09-30", "2024-09-30", "2025-09-30"])
    ttm = pd.DataFrame({"revenue": [100.0, 110.0, 121.0], "eps": [1.0, 1.0, 1.0]}, index=idx)
    st = f.Statements(
        info={},
        income_q=pd.DataFrame(),
        balance_q=pd.DataFrame(),
        cashflow_q=pd.DataFrame(),
        income_a=pd.DataFrame(),
        balance_a=pd.DataFrame(),
        cashflow_a=pd.DataFrame(),
        sec_ttm=ttm,
    )
    g = f.growth_previous(st, f.BASIS_TTM)
    assert g.loc["Ingresos", "1A"] == pytest.approx(0.10)
    assert g.loc["Ingresos", "2A"] == pytest.approx(0.10)
    assert g.loc["Ingresos", "3A"] != g.loc["Ingresos", "3A"]  # no hay datos de hace 3 años
    assert g.loc["Flujo de caja libre"].isna().all()  # esa fila no existe en la SEC


def test_ttm_eps_is_split_adjusted():
    rows = [
        _entry("2024-01-01", "2024-12-31", 20.0, "2025-02-01", "10-K"),
        _entry("2024-01-01", "2024-03-31", 4.0, "2024-05-01"),
        _entry("2025-01-01", "2025-03-31", 0.6, "2026-05-01"),  # ya publicado con la división aplicada
    ]
    facts = {"facts": {"us-gaap": {"EarningsPerShareDiluted": {"units": {"USD/shares": rows}}}}}
    hist = sec.build_ttm(facts, _splits(("2025-11-17", 10.0)))
    # prior FY 20/10 = 2.0 ; YTD actual 0.6 ; YTD previo 4.0/10 = 0.4  ->  2.0 + 0.6 - 0.4 = 2.2
    assert hist["eps"][pd.Timestamp("2025-03-31")] == pytest.approx(2.2)
