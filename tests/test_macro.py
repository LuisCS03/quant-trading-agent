import pandas as pd
import pytest

from quant import macro
from quant.errors import DataUnavailableError

SPEC = {s.key: s for s in macro.SPECS}


def monthly(values, start="2024-01-01"):
    return pd.Series(values, index=pd.date_range(start, periods=len(values), freq="MS"), dtype=float)


def test_classify_lower_better():
    s = SPEC["inflation"]
    assert macro.classify(s, 2.0) == "verde"
    assert macro.classify(s, 3.0) == "amarillo"
    assert macro.classify(s, 4.0) == "rojo"


def test_classify_higher_better_and_info():
    s = SPEC["curve"]
    assert macro.classify(s, 0.5) == "verde"
    assert macro.classify(s, 0.1) == "amarillo"
    assert macro.classify(s, -0.2) == "rojo"
    assert macro.classify(SPEC["fed"], 3.9) == "info"
    assert macro.classify(s, float("nan")) == "info"


def test_yoy_inflation_and_payroll_change():
    cpi = monthly([100.0] * 12 + [103.0])
    raw = {"cpi": cpi, "payems": monthly([1000, 1150, 1100])}
    d = macro.derived_series(raw)
    assert d["inflation"].iloc[-1] == pytest.approx(3.0)
    assert d["payrolls"].tolist() == [150.0, -50.0]


def test_sahm_rule_triggers_on_unemployment_jump():
    flat = [4.0] * 12
    jump = [4.0, 4.5, 5.0, 5.5]
    sahm = macro.sahm_rule(monthly(flat + jump))
    assert sahm.iloc[-1] >= 0.5
    assert macro.sahm_rule(monthly([4.0] * 20)).iloc[-1] == 0


def test_build_indicators_skips_missing_series():
    inds = macro.build_indicators({"unrate": monthly([4.0, 4.2])})
    assert [i.spec.key for i in inds] == ["unrate"]
    assert inds[0].status == "verde" and inds[0].change == pytest.approx(0.2)


def test_fetch_series_parses_and_rejects_empty(monkeypatch):
    monkeypatch.setattr(macro, "http_get_text", lambda url: "observation_date,X\n2024-01-01,1.5\n2024-02-01,.\n")
    s = macro.fetch_series("X", "2024-01-01")
    assert s.tolist() == [1.5]
    monkeypatch.setattr(macro, "http_get_text", lambda url: "observation_date,X\n2024-01-01,.\n")
    with pytest.raises(DataUnavailableError):
        macro.fetch_series("X", "2024-01-01")


def test_fetch_all_omits_failed_series(monkeypatch):
    def fake(sid, start):
        if sid == "VIXCLS":
            raise DataUnavailableError("caída")
        return monthly([1.0, 2.0])
    monkeypatch.setattr(macro, "fetch_series", fake)
    out = macro.fetch_all("2020-01-01")
    assert "vix" not in out and "cpi" in out
