"""Cachés en memoria y en disco, descargas en paralelo y atajos de rendimiento (sin red)."""

import os
import threading
import time

import numpy as np
import pandas as pd
import pytest

from quant import cache, flows, macro, rates, screener, sec


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path)
    return tmp_path


# ───────── memo ─────────
def test_memo_reuses_value_until_it_expires(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(cache.time, "monotonic", lambda: now[0])
    calls = []

    @cache.memo(ttl=10)
    def f(x):
        calls.append(x)
        return x * 2

    assert f(3) == 6 and f(3) == 6 and calls == [3]
    now[0] += 11
    assert f(3) == 6 and calls == [3, 3]


def test_memo_does_not_keep_failures():
    calls = []

    @cache.memo(ttl=60)
    def f():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("fallo pasajero")
        return "ok"

    with pytest.raises(RuntimeError):
        f()
    assert f() == "ok" and len(calls) == 2


def test_memo_computes_once_for_concurrent_calls():
    calls = []

    @cache.memo(ttl=60)
    def slow(x):
        calls.append(x)
        time.sleep(0.2)
        return x

    threads = [threading.Thread(target=slow, args=("AAPL",)) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert calls == ["AAPL"]


def test_memo_drops_oldest_beyond_maxsize():
    calls = []

    @cache.memo(ttl=60, maxsize=2)
    def f(x):
        calls.append(x)
        return x

    for x in (1, 2, 3):
        f(x)
    f(3)
    f(1)  # el más antiguo se descartó: se vuelve a calcular
    assert calls == [1, 2, 3, 1]


# ───────── disk_cache ─────────
def test_disk_cache_survives_a_new_process(cache_dir):
    calls = []

    def build(x):
        calls.append(x)
        return pd.DataFrame({"v": [x]})

    first = cache.disk_cache("t", max_age=60)(build)
    second = cache.disk_cache("t", max_age=60)(build)  # como si el servidor se hubiera reiniciado
    assert first(1)["v"].iloc[0] == 1
    assert second(1)["v"].iloc[0] == 1
    assert calls == [1]
    assert second(2)["v"].iloc[0] == 2 and calls == [1, 2]


def test_disk_cache_expires(cache_dir):
    calls = []
    f = cache.disk_cache("t", max_age=60)(lambda: calls.append(1) or len(calls))
    assert f() == 1
    old = time.time() - 120
    os.utime(f.cache_path(), (old, old))
    assert f() == 2


def test_disk_cache_skips_incomplete_results_and_failures(cache_dir):
    f = cache.disk_cache("t", max_age=60, keep=lambda v: v != "parcial")(lambda x: x)
    assert f("parcial") == "parcial"
    assert not f.cache_path("parcial").exists()

    def boom():
        raise RuntimeError("red caída")

    with pytest.raises(RuntimeError):
        cache.disk_cache("b", max_age=60)(boom)()
    assert not list(cache_dir.glob("b-*"))


def test_disk_cache_ignores_corrupt_files(cache_dir):
    f = cache.disk_cache("t", max_age=60)(lambda: "nuevo")
    cache_dir.mkdir(exist_ok=True)
    f.cache_path().write_bytes(b"no es pickle")
    assert f() == "nuevo"


def test_disk_cache_removes_expired_files(cache_dir):
    f = cache.disk_cache("t", max_age=60)(lambda x: x)
    f("viejo")
    old = time.time() - 120
    os.utime(f.cache_path("viejo"), (old, old))
    f("nuevo")
    assert not f.cache_path("viejo").exists() and f.cache_path("nuevo").exists()


def test_sp500_table_keeps_attrs_and_skips_partial_lists(cache_dir, monkeypatch):
    def table(failed):
        df = pd.DataFrame({"Ticker": ["AAA"], "Caída desde máximo": [0.6]})
        df.attrs["failed_batches"] = failed
        return df

    monkeypatch.setattr(screener, "drawdown_table", lambda min_drop: table(1))
    screener.full_drawdown_table()
    assert not list(cache_dir.glob("sp500_drawdown-*"))  # incompleta: no se guarda

    monkeypatch.setattr(screener, "drawdown_table", lambda min_drop: table(0))
    screener.full_drawdown_table()
    monkeypatch.setattr(screener, "drawdown_table", lambda min_drop: pytest.fail("debió leerse del disco"))
    assert screener.full_drawdown_table().attrs["failed_batches"] == 0


def test_macro_saves_only_complete_downloads(cache_dir, monkeypatch):
    s = pd.Series([1.0, 2.0], index=pd.to_datetime(["2024-01-01", "2024-02-01"]))
    monkeypatch.setattr(macro, "fetch_all", lambda start: {"cpi": s})
    macro.fetch_all_saved("2015-01-01")
    assert not list(cache_dir.glob("fred-*"))
    monkeypatch.setattr(macro, "fetch_all", lambda start: {k: s for k in macro.SERIES})
    macro.fetch_all_saved("2015-01-01")
    assert len(list(cache_dir.glob("fred-*"))) == 1


# ───────── SEC: una sola descarga para los dos historiales ─────────
def test_sec_histories_share_one_download(cache_dir, monkeypatch, tmp_path):
    monkeypatch.setattr(sec, "CACHE_DIR", tmp_path / "sec")
    monkeypatch.setattr(sec, "cik_for", lambda ticker: 1)
    sec.company_facts.cache_clear()
    downloads = []

    def fake_get_json(url):
        downloads.append(url)
        time.sleep(0.1)
        return {"facts": {}}

    class FakeTicker:
        splits = pd.Series(dtype=float)

    monkeypatch.setattr(sec, "_get_json", fake_get_json)
    monkeypatch.setattr(sec.yf, "Ticker", lambda t: FakeTicker())
    errors = []

    def run(fn):
        try:
            fn("ZZZ")
        except sec.DataUnavailableError as ex:  # sin datos: lo esperado con hechos vacíos
            errors.append(ex)

    threads = [threading.Thread(target=run, args=(fn,)) for fn in (sec.annual_history, sec.ttm_history)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    sec.company_facts.cache_clear()
    assert len(downloads) == 1 and len(errors) == 2


# ───────── tasas: la tasa actual se puede pasar ya descargada ─────────
def test_fed_probabilities_reuses_given_current_rate(monkeypatch):
    from datetime import date

    monkeypatch.setattr(rates, "current_rate", lambda: pytest.fail("no debía descargar la tasa"))
    meeting = rates.next_meeting(date(2026, 1, 1))
    futures = {pair: 3.5 for pair in rates._months_from(meeting.year, meeting.month, 2)}
    out = rates.fed_probabilities(date(2026, 1, 1), futures, r0=3.5)
    assert out.tasa_actual == 3.5 and out.p_mantiene == pytest.approx(1.0)


# ───────── flujos: la confiabilidad rápida da lo mismo que la proyección completa ─────────
def test_range_coverage_matches_projection_cone():
    rng = np.random.default_rng(7)
    idx = pd.date_range("2016-01-01", periods=1500, freq="B")
    frame = pd.DataFrame(
        {c: 100 * np.exp(np.cumsum(rng.normal(0.0002, 0.012, len(idx)))) for c in ("A", "B")}, index=idx
    )
    expected1, expected2 = [], []
    for cls in frame.columns:
        s = frame[cls]
        for t in s.index[400::21]:
            target = t + pd.Timedelta(days=60)
            if target > s.index[-1]:
                break
            real = float(s[s.index <= target].iloc[-1])
            cone = flows.projection_cone(s[:t], (60,)).iloc[0]
            expected1.append(cone["Bajo 1σ"] <= real <= cone["Alto 1σ"])
            expected2.append(cone["Bajo 2σ"] <= real <= cone["Alto 2σ"])
    cov = flows.range_coverage(frame, 60)
    assert cov["n"] == len(expected1)
    assert cov["dentro_1"] == np.mean(expected1) and cov["dentro_2"] == np.mean(expected2)


# ───────── descargas anticipadas ─────────
def test_prefetch_runs_in_background_and_swallows_errors():
    from ui.prefetch import prefetch

    done = threading.Event()
    seen = []

    def ok(a, b):
        seen.append((a, b))
        done.set()

    def boom():
        raise RuntimeError("se reintenta en la llamada normal")

    prefetch((boom,), (ok, "AAPL", "5y"))
    assert done.wait(5) and seen == [("AAPL", "5y")]


def test_gamma_density_matches_the_normal_pdf():
    from quant.options import _norm_pdf

    x = np.array([-3.0, -1.0, 0.0, 0.5, 2.0])
    expected = np.exp(-(x**2) / 2) / np.sqrt(2 * np.pi)
    assert np.array_equal(_norm_pdf(x), expected)
    assert _norm_pdf(0.0) == pytest.approx(0.3989422804014327)
