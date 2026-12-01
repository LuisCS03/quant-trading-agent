"""Opciones: lectura de Cboe, respaldo en Yahoo y cálculos sobre la cadena (sin red)."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from quant import options
from quant.errors import DataUnavailableError

EXP = date.today() + timedelta(days=20)
EXP2 = date.today() + timedelta(days=60)


def _occ(root: str, exp: date, kind: str, strike: float) -> str:
    return f"{root}{exp:%y%m%d}{kind}{int(strike * 1000):08d}"


def _payload() -> dict:
    rows = []
    for exp in (EXP, EXP2):
        for k in (90, 100, 110):
            rows.append(
                {"option": _occ("ABC", exp, "C", k), "open_interest": 100 + k, "volume": 10, "iv": 0.3, "gamma": 0.02}
            )
            rows.append(
                {"option": _occ("ABC", exp, "P", k), "open_interest": 300 - k, "volume": 5, "iv": 0.35, "gamma": 0.02}
            )
    # Serie semanal del mismo strike (como SPXW en el SPX): debe sumarse.
    rows.append({"option": _occ("ABCW", EXP, "C", 100), "open_interest": 50, "volume": 1, "iv": 0.3, "gamma": 0.02})
    return {"data": {"current_price": 101.5, "options": rows}}


def test_cboe_symbol_maps_indices_and_share_classes():
    assert options.cboe_symbol("^GSPC") == "_SPX"
    assert options.cboe_symbol("brk-b") == "BRK.B"
    assert options.cboe_symbol("AAPL") == "AAPL"


def test_parse_cboe_reads_occ_symbols_and_merges_series():
    data = options.parse_cboe(_payload())
    assert data.spot == 101.5
    assert data.expirations() == [EXP.isoformat(), EXP2.isoformat()]
    calls = data.side(EXP.isoformat(), "C").set_index("strike")
    assert list(calls.index) == [90.0, 100.0, 110.0]
    assert calls.loc[100.0, "openInterest"] == 200 + 50
    assert options.parse_cboe({"data": {"options": []}}) is None


def test_load_chain_uses_source_gamma_and_finds_walls():
    d = options.load_chain(options.parse_cboe(_payload()), EXP.isoformat())
    assert d["call_wall"] == 100.0  # 200 + 50 de la serie semanal
    assert d["put_wall"] == 90.0
    expected = 0.02 * 250 * options.CONTRACT_SIZE * 101.5**2 * 0.01
    i = list(d["strikes"]).index(100.0)
    put_oi = 200
    assert d["gex"][i] == pytest.approx(expected - 0.02 * put_oi * options.CONTRACT_SIZE * 101.5**2 * 0.01)


def test_term_positioning_works_on_the_full_chain():
    hz = options.term_positioning(options.parse_cboe(_payload()))
    assert len(hz) >= 1 and set(hz["Sesgo"]) <= {"Optimista", "Neutral", "Defensivo", "Sin datos"}


def test_load_options_falls_back_to_yahoo(monkeypatch):
    fallback = options.OptionsData(100.0, options.parse_cboe(_payload()).chain)

    def boom(_):
        raise RuntimeError("caído")

    monkeypatch.setattr(options, "_from_cboe", boom)
    monkeypatch.setattr(options, "_from_yahoo", lambda _: fallback)
    assert options.load_options("ABC") is fallback


def test_load_options_distinguishes_no_options_from_failure(monkeypatch):
    monkeypatch.setattr(options, "_from_cboe", lambda _: None)
    monkeypatch.setattr(options, "_from_yahoo", lambda _: None)
    assert options.load_options("ABC") is None

    def boom(_):
        raise RuntimeError("caído")

    monkeypatch.setattr(options, "_from_yahoo", boom)
    with pytest.raises(DataUnavailableError):
        options.load_options("ABC")


def test_retry_recovers_from_empty_answers(monkeypatch):
    monkeypatch.setattr(options.time, "sleep", lambda _: None)
    answers = iter([[], [], ["2026-11-20"]])
    assert options._retry(lambda: next(answers)) == ["2026-11-20"]


def test_expired_contracts_are_ignored():
    old = date.today() - timedelta(days=3)
    chain = pd.DataFrame(
        {
            "expiry": [old.isoformat()],
            "kind": ["C"],
            "strike": [1.0],
            "openInterest": [1],
            "volume": [0],
            "impliedVolatility": [0.2],
            "gamma": [np.nan],
        }
    )
    assert options.OptionsData(1.0, chain).expirations() == []
