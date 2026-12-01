import numpy as np
import pandas as pd
import pytest

from quant import flows


def _ohlc(n=120, drift=0.001, close_pos=0.5, volume=1000.0):
    idx = pd.bdate_range("2026-01-01", periods=n)
    close = 100 * (1 + drift) ** np.arange(n)
    high, low = close * 1.01, close * 0.99
    # close_pos: dónde cierra dentro del rango del día (1 = en el máximo, 0 = en el mínimo)
    close = low + (high - low) * close_pos
    return pd.DataFrame({"Open": close, "High": high, "Low": low, "Close": close, "Volume": volume}, index=idx)


def test_period_return_uses_the_close_before_the_calendar_offset():
    close = pd.Series([100.0, 110.0, 121.0], index=pd.to_datetime(["2026-01-01", "2026-01-31", "2026-03-02"]))
    assert flows.period_return(close, 60) == pytest.approx(0.21)  # 2026-01-01 es el cierre previo a 60 días
    assert np.isnan(flows.period_return(close, 365))  # no hay historia tan atrás


def test_ytd_return_starts_at_last_close_of_previous_year():
    close = pd.Series([100.0, 120.0, 150.0], index=pd.to_datetime(["2025-12-31", "2026-01-15", "2026-06-01"]))
    assert flows.ytd_return(close) == pytest.approx(0.5)


def test_cmf_sign_follows_where_the_day_closes():
    assert flows.chaikin_money_flow(_ohlc(close_pos=1.0)) == pytest.approx(1.0)  # siempre cierra en el máximo
    assert flows.chaikin_money_flow(_ohlc(close_pos=0.0)) == pytest.approx(-1.0)
    assert flows.chaikin_money_flow(_ohlc(close_pos=0.5)) == pytest.approx(0.0, abs=1e-9)


def test_relative_volume_compares_recent_with_normal():
    df = _ohlc()
    df.iloc[-5:, df.columns.get_loc("Volume")] = 3000.0
    assert flows.relative_volume(df) == pytest.approx(3.0)


def test_verdict_rules():
    assert flows.verdict(0.02, 0.10) == "Entra"
    assert flows.verdict(0.02, -0.10) == "Mixto"  # sube pero con presión de venta
    assert flows.verdict(-0.02, -0.10) == "Sale"
    assert flows.verdict(-0.008, 0.09) == "Mixto"  # plano
    assert flows.verdict(0.0, 0.10) == "Entra"
    assert flows.verdict(float("nan"), 0.1) == "Sin datos"


def test_class_summary_and_risk_signals():
    prices = {
        "SPY": _ohlc(drift=0.002, close_pos=0.9),
        "QQQ": _ohlc(drift=0.003, close_pos=0.8),
        "TLT": _ohlc(drift=-0.001, close_pos=0.2),
    }
    table = flows.flow_table(prices)
    summary = flows.class_summary(table, "1M")
    assert summary.loc["Acciones", "Veredicto"] == "Entra"
    assert "Bonos" in summary.index and summary.loc["Bonos", "Veredicto"] == "Sale"
    sig = flows.risk_signals(table, "1M")
    row = sig[sig["Señal"] == "Apetito de riesgo"].iloc[0]
    assert row["Diferencia"] > 0 and row["Gana"] == flows.NAMES["SPY"]


def test_class_index_is_aligned_even_with_weekend_crypto():
    stocks = _ohlc()
    crypto = _ohlc().set_index(pd.date_range("2026-01-01", periods=120, freq="D"))
    idx = flows.class_index({"SPY": stocks, "BTC-USD": crypto})
    assert idx.iloc[-1].notna().all() and set(idx.columns) == {"Acciones", "Cripto"}


def _index(n=400, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2023-01-02", periods=n)
    drifts = {
        "Acciones": 0.0012,
        "Bonos": -0.0008,
        "Materias primas": 0.0002,
        "Cripto": 0.0005,
        "Efectivo y dólar": 0.0001,
    }
    return pd.DataFrame({k: 100 * np.cumprod(1 + rng.normal(d, 0.006, n)) for k, d in drifts.items()}, index=idx)


def test_historical_growth_is_the_compound_annual_rate():
    s = pd.Series([100.0, 121.0], index=pd.to_datetime(["2020-01-01", "2022-01-01"]))
    assert flows.historical_growth(s) == pytest.approx(0.10, abs=0.002)


def test_projection_cone_widens_with_the_horizon_and_is_centered():
    cone = flows.projection_cone(_index()["Acciones"], horizons=(30, 90))
    assert cone.loc[90, "Alto 1σ"] - cone.loc[90, "Bajo 1σ"] > cone.loc[30, "Alto 1σ"] - cone.loc[30, "Bajo 1σ"]
    assert cone.loc[30, "Bajo 2σ"] < cone.loc[30, "Bajo 1σ"] < cone.loc[30, "Central"] < cone.loc[30, "Alto 1σ"]
    assert cone.loc[30, "Tendencia histórica"] > cone.loc[30, "Central"]  # la serie de prueba sube


def test_projection_table_is_in_percent_change_and_ordered():
    proj = flows.projection_table(_index(), 60)
    assert set(proj.index) == set(_index().columns)
    row = proj.loc["Acciones"]
    assert row["Bajo 2σ"] < row["Bajo 1σ"] < 0 < row["Alto 1σ"] < row["Alto 2σ"]
    assert proj.loc["Bonos", "Tendencia histórica"] < 0 < proj.loc["Acciones", "Tendencia histórica"]


def test_range_coverage_is_calibrated_on_random_walks():
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2015-01-01", periods=2500)
    frame = pd.DataFrame(
        {f"c{i}": 100 * np.cumprod(1 + rng.normal(0.0003, 0.01, len(idx))) for i in range(5)}, index=idx
    )
    cov = flows.range_coverage(frame, 30)
    assert cov["n"] > 300
    assert 0.60 <= cov["dentro_1"] <= 0.76 and 0.90 <= cov["dentro_2"] <= 0.99
