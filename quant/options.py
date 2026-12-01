"""Posicionamiento en opciones: interés abierto por strike, put/call, max pain y gamma.
Fuente principal: cotizaciones con retraso de Cboe (una sola consulta trae todos los vencimientos,
con griegas, e incluye índices como el S&P 500). Respaldo: Yahoo Finance, con reintentos."""

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd
import requests
import yfinance as yf

from . import config
from .data import last_close
from .errors import DataUnavailableError

log = logging.getLogger(__name__)
CONTRACT_SIZE = 100
CBOE_URL = "https://cdn.cboe.com/api/global/delayed_quotes/options/{}.json"
# Índices de Yahoo -> símbolo de Cboe (en Yahoo los índices no tienen opciones).
CBOE_INDEX = {"^GSPC": "_SPX", "^SPX": "_SPX", "^NDX": "_NDX", "^RUT": "_RUT", "^VIX": "_VIX", "^XSP": "_XSP"}
COLUMNS = ["expiry", "kind", "strike", "openInterest", "volume", "impliedVolatility", "gamma"]
RETRIES = 3


@dataclass(frozen=True)
class OptionsData:
    """Cadena completa normalizada: una fila por contrato (kind = "C" call / "P" put)."""

    spot: float
    chain: pd.DataFrame

    def expirations(self) -> list[str]:
        today = date.today().isoformat()
        return sorted(e for e in self.chain["expiry"].unique() if e >= today) if len(self.chain) else []

    def side(self, expiry: str, kind: str) -> pd.DataFrame:
        c = self.chain
        return c[(c["expiry"] == expiry) & (c["kind"] == kind)].sort_values("strike")


def cboe_symbol(ticker: str) -> str:
    t = ticker.upper()
    return CBOE_INDEX.get(t, t.replace("-", "."))


def parse_cboe(payload: dict) -> OptionsData | None:
    """Convierte la respuesta de Cboe. El símbolo OCC termina en AAMMDD + C/P + strike x1000 (8 dígitos)."""
    data = payload.get("data") or {}
    rows = data.get("options") or []
    if not rows:
        return None
    df = pd.DataFrame(rows)

    def num(col: str) -> pd.Series:
        return pd.to_numeric(df[col], errors="coerce") if col in df else pd.Series(np.nan, index=df.index)

    occ = df["option"].str[-15:]
    chain = pd.DataFrame(
        {
            "expiry": pd.to_datetime(occ.str[:6], format="%y%m%d").dt.strftime("%Y-%m-%d"),
            "kind": occ.str[6],
            "strike": occ.str[7:].astype(int) / 1000,
            "openInterest": num("open_interest").fillna(0),
            "volume": num("volume").fillna(0),
            "impliedVolatility": num("iv").fillna(0),
            "gamma": num("gamma"),
        }
    )
    # El SPX trae dos series por strike (mensual y semanal): se suman.
    chain = chain.groupby(["expiry", "kind", "strike"], as_index=False).agg(
        openInterest=("openInterest", "sum"),
        volume=("volume", "sum"),
        impliedVolatility=("impliedVolatility", "max"),
        gamma=("gamma", "max"),
    )
    price = data.get("current_price") or data.get("close")
    return OptionsData(float(price) if price else float("nan"), chain[COLUMNS])


def _from_cboe(ticker: str) -> OptionsData | None:
    """None si Cboe no tiene ese símbolo (responde 403/404)."""
    r = requests.get(
        CBOE_URL.format(cboe_symbol(ticker)), headers={"User-Agent": config.USER_AGENT}, timeout=config.HTTP_TIMEOUT
    )
    if r.status_code in (403, 404):
        return None
    r.raise_for_status()
    return parse_cboe(r.json())


def _retry(fn, *args):
    """Yahoo a veces devuelve vacío o falla por saturación: se reintenta con espera creciente."""
    last = None
    for i in range(RETRIES):
        try:
            out = fn(*args)
            if out is not None and len(out):
                return out
        except Exception as ex:  # yfinance lanza tipos variados según el fallo
            last = ex
        if i < RETRIES - 1:
            time.sleep(0.8 * (i + 1))
    if last:
        raise last
    return None


def _from_yahoo(ticker: str) -> OptionsData | None:
    tk = yf.Ticker(ticker)
    exps = _retry(lambda: list(tk.options))
    if not exps:
        return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        chains = list(pool.map(lambda e: _retry(lambda: _yahoo_chain(tk, e)), exps))
    parts = [c for c in chains if c is not None]
    if not parts:
        return None
    chain = pd.concat(parts, ignore_index=True)
    return OptionsData(last_close(ticker), chain[COLUMNS])


def _yahoo_chain(tk: yf.Ticker, expiry: str) -> pd.DataFrame:
    ch = tk.option_chain(expiry)
    parts = [side.assign(expiry=expiry, kind=kind, gamma=np.nan) for kind, side in (("C", ch.calls), ("P", ch.puts))]
    out = pd.concat(parts, ignore_index=True)
    out[["openInterest", "volume", "impliedVolatility"]] = out[["openInterest", "volume", "impliedVolatility"]].fillna(
        0
    )
    return out


def load_options(ticker: str) -> OptionsData | None:
    """Cadena completa de opciones. None si el activo no tiene opciones en ninguna fuente;
    DataUnavailableError si las fuentes fallaron (para no confundir un error con "no tiene opciones")."""
    failed = False
    for name, fn in (("cboe", _from_cboe), ("yahoo", _from_yahoo)):
        try:
            data = fn(ticker)
        except Exception as ex:  # fallo de red o de formato: se prueba la siguiente fuente
            log.warning("Opciones de %s: falló %s (%s)", ticker, name, ex)
            failed = True
            continue
        if data is not None and data.expirations():
            if not np.isfinite(data.spot):
                data = OptionsData(last_close(ticker), data.chain)
            return data
    if failed:
        raise DataUnavailableError("No se pudieron consultar las opciones ahora mismo")
    return None


def _norm_pdf(x):
    """Densidad de la normal estándar (la misma fórmula que scipy.stats.norm.pdf, sin importar scipy:
    cargar scipy.stats tarda ~0.7 s la primera vez)."""
    return np.exp(-(x**2) / 2.0) / np.sqrt(2 * np.pi)


def _gamma(spot: float, strike, iv, t: float):
    """Gamma de Black-Scholes (tasa 0). Devuelve 0 si faltan datos."""
    with np.errstate(all="ignore"):
        d1 = (np.log(spot / strike) + 0.5 * iv**2 * t) / (iv * np.sqrt(t))
        g = _norm_pdf(d1) / (spot * iv * np.sqrt(t))
    return np.nan_to_num(g, nan=0.0, posinf=0.0, neginf=0.0)


def load_chain(data: OptionsData, expiry: str) -> dict:
    """Interés abierto, put/call, max pain, muros y gamma de un vencimiento."""
    spot = data.spot
    calls, puts = data.side(expiry, "C"), data.side(expiry, "P")
    if calls.empty or puts.empty:
        raise DataUnavailableError(f"Sin contratos para el vencimiento {expiry}")

    days = max((date.fromisoformat(expiry) - date.today()).days, 1)
    t = days / 365
    # Dólares de delta que cambian por 1% de movimiento: gamma * OI * 100 * spot^2 * 1%
    scale = CONTRACT_SIZE * spot**2 * 0.01

    def gamma(side: pd.DataFrame) -> np.ndarray:
        """Gamma de la fuente cuando la trae; si no, estimada con Black-Scholes."""
        bs = _gamma(spot, side["strike"].to_numpy(), side["impliedVolatility"].clip(lower=0.01).to_numpy(), t)
        given = side["gamma"].to_numpy(dtype=float)
        return np.where(np.isfinite(given) & (given > 0), given, bs)

    calls = calls.assign(gex=gamma(calls) * calls["openInterest"] * scale)
    puts = puts.assign(gex=-gamma(puts) * puts["openInterest"] * scale)

    strikes = np.sort(np.union1d(calls["strike"], puts["strike"]))
    c_oi = calls.set_index("strike")["openInterest"].reindex(strikes, fill_value=0)
    p_oi = puts.set_index("strike")["openInterest"].reindex(strikes, fill_value=0)
    # Max pain: strike donde los compradores de opciones pierden más (pago total mínimo).
    pain = [
        (np.maximum(s - strikes, 0) * c_oi.values).sum() + (np.maximum(strikes - s, 0) * p_oi.values).sum()
        for s in strikes
    ]
    max_pain = float(strikes[int(np.argmin(pain))])

    gex_by_strike = calls.set_index("strike")["gex"].reindex(strikes, fill_value=0) + puts.set_index("strike")[
        "gex"
    ].reindex(strikes, fill_value=0)
    c_vol, p_vol = calls["volume"].sum(), puts["volume"].sum()
    return {
        "spot": spot,
        "days": days,
        "strikes": strikes,
        "call_oi": c_oi.values,
        "put_oi": p_oi.values,
        "gex": gex_by_strike.values,
        "max_pain": max_pain,
        "pc_oi": float(p_oi.sum() / c_oi.sum()) if c_oi.sum() else float("nan"),
        "pc_vol": float(p_vol / c_vol) if c_vol else float("nan"),
        "total_gex": float(gex_by_strike.sum()),
        "call_wall": float(strikes[int(np.argmax(c_oi.values))]),
        "put_wall": float(strikes[int(np.argmax(p_oi.values))]),
    }


def _pick(exps: list[str], lo: int, hi: int, targets, today: date | None = None) -> list[str]:
    """Vencimientos dentro de [lo, hi] días, el más cercano a cada día objetivo."""
    today = today or date.today()
    cand = [(e, (date.fromisoformat(e) - today).days) for e in exps]
    cand = [(e, d) for e, d in cand if lo <= d <= hi]
    chosen = []
    for tgt in targets:
        if cand:
            e = min(cand, key=lambda x: abs(x[1] - tgt))[0]
            if e not in chosen:
                chosen.append(e)
    return chosen


def _iv_near(side: pd.DataFrame, target: float) -> float:
    """Volatilidad implícita del strike más cercano a `target` (NaN si no hay datos)."""
    d = side.dropna(subset=["strike", "impliedVolatility"])
    if d.empty:
        return float("nan")
    return float(d.loc[(d["strike"] - target).abs().idxmin(), "impliedVolatility"])


def classify_bias(put_call: float, skew: float) -> str:
    """Optimista / Neutral / Defensivo según put/call y skew; 'Sin datos' si falta
    el put/call. Valores bajos suman optimismo y altos suman cobertura."""
    if np.isnan(put_call):
        return "Sin datos"
    score = -1 if put_call < config.PC_OPTIMISTA else 1 if put_call > config.PC_DEFENSIVO else 0
    if not np.isnan(skew):
        score += -1 if skew < config.SKEW_OPTIMISTA else 1 if skew > config.SKEW_DEFENSIVO else 0
    return "Optimista" if score <= -1 else "Defensivo" if score >= 1 else "Neutral"


def term_positioning(data: OptionsData) -> pd.DataFrame:
    """Sesgo del mercado por horizonte usando put/call de interés abierto y
    asimetría de volatilidad (skew: puts 5% OTM vs calls 5% OTM)."""
    exps = data.expirations()
    if not exps:
        return pd.DataFrame()
    spot = data.spot
    plan = [(name, _pick(exps, lo, hi, targets)) for name, lo, hi, targets in config.HORIZONS]
    rows = []
    for name, picks in plan:
        if not picks:
            continue
        c_oi = p_oi = 0.0
        skews, atm = [], []
        for e in picks:
            c, p = data.side(e, "C"), data.side(e, "P")
            c_oi += c["openInterest"].fillna(0).sum()
            p_oi += p["openInterest"].fillna(0).sum()
            iv_p, iv_c, iv_atm = _iv_near(p, spot * 0.95), _iv_near(c, spot * 1.05), _iv_near(c, spot)
            if np.isfinite(iv_p) and np.isfinite(iv_c) and iv_p > 0.01 and iv_c > 0.01:
                skews.append(iv_p - iv_c)
            if np.isfinite(iv_atm) and iv_atm > 0.01:
                atm.append(iv_atm)
        pc = p_oi / c_oi if c_oi else np.nan
        skew = float(np.mean(skews)) if skews else np.nan
        rows.append(
            {
                "Horizonte": name,
                "Vencimientos": ", ".join(picks),
                "Put/Call": float(pc),
                "Skew (pts IV)": skew * 100 if not np.isnan(skew) else np.nan,
                "Volatilidad ATM": float(np.mean(atm)) if atm else np.nan,
                "Sesgo": classify_bias(pc, skew),
            }
        )
    return pd.DataFrame(rows)
