"""¿A dónde se mueve el dinero? Compara clases de activos (acciones, bonos, materias primas, cripto, efectivo).

Los flujos reales de dinero no son públicos gratis; aquí se miden dos señales calculables con precios y volumen:
  1) rendimiento reciente de cada activo (hacia dónde sube el precio),
  2) presión de compra o venta: Chaikin Money Flow de 20 días (CMF) y volumen reciente frente al normal.
Cada clase se representa con fondos cotizados (ETF) o criptomonedas representativas.
"""

import logging
from dataclasses import dataclass

import numpy as np
import pandas as pd
import yfinance as yf

from .cache import disk_cache
from .errors import DataUnavailableError

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Asset:
    ticker: str
    name: str
    group: str  # clase de activo o "Sectores"


CLASSES = ["Acciones", "Bonos", "Materias primas", "Cripto", "Efectivo y dólar"]
CATALOG: list[Asset] = [
    Asset("SPY", "S&P 500 (EE. UU.)", "Acciones"),
    Asset("QQQ", "Nasdaq 100 (tecnología)", "Acciones"),
    Asset("IWM", "Empresas pequeñas (EE. UU.)", "Acciones"),
    Asset("EFA", "Mercados desarrollados", "Acciones"),
    Asset("EEM", "Mercados emergentes", "Acciones"),
    Asset("SHY", "Bonos del Tesoro 1-3 años", "Bonos"),
    Asset("IEF", "Bonos del Tesoro 7-10 años", "Bonos"),
    Asset("TLT", "Bonos del Tesoro 20+ años", "Bonos"),
    Asset("TIP", "Bonos ligados a la inflación", "Bonos"),
    Asset("LQD", "Bonos corporativos seguros", "Bonos"),
    Asset("HYG", "Bonos corporativos de alto riesgo", "Bonos"),
    Asset("GLD", "Oro", "Materias primas"),
    Asset("SLV", "Plata", "Materias primas"),
    Asset("CPER", "Cobre", "Materias primas"),
    Asset("PPLT", "Platino", "Materias primas"),
    Asset("USO", "Petróleo", "Materias primas"),
    Asset("UNG", "Gas natural", "Materias primas"),
    Asset("DBA", "Agrícolas", "Materias primas"),
    Asset("BTC-USD", "Bitcoin", "Cripto"),
    Asset("ETH-USD", "Ethereum", "Cripto"),
    Asset("SOL-USD", "Solana", "Cripto"),
    Asset("XRP-USD", "XRP", "Cripto"),
    Asset("BIL", "Letras del Tesoro (efectivo)", "Efectivo y dólar"),
    Asset("UUP", "Dólar estadounidense", "Efectivo y dólar"),
    Asset("XLK", "Tecnología", "Sectores"),
    Asset("XLF", "Financiero", "Sectores"),
    Asset("XLE", "Energía", "Sectores"),
    Asset("XLV", "Salud", "Sectores"),
    Asset("XLY", "Consumo discrecional", "Sectores"),
    Asset("XLP", "Consumo básico", "Sectores"),
    Asset("XLI", "Industriales", "Sectores"),
    Asset("XLU", "Servicios públicos", "Sectores"),
    Asset("XLB", "Materiales", "Sectores"),
    Asset("XLRE", "Bienes raíces", "Sectores"),
    Asset("XLC", "Comunicaciones", "Sectores"),
]
NAMES = {a.ticker: a.name for a in CATALOG}
GROUPS = {a.ticker: a.group for a in CATALOG}
# Días calendario de cada horizonte
HORIZONS = {"1D": 1, "1S": 7, "1M": 30, "3M": 91, "6M": 182, "1A": 365}
CMF_BUY, CMF_SELL = 0.05, -0.05
MIN_BARS = 60


def fetch_prices(period: str = "10y") -> dict[str, pd.DataFrame]:
    """OHLCV diario ajustado de todo el catálogo. Los activos sin datos se omiten (se registran en el log)."""
    tickers = [a.ticker for a in CATALOG]
    try:
        raw = yf.download(
            tickers, period=period, interval="1d", auto_adjust=True, progress=False, group_by="ticker", threads=True
        )
    except Exception as ex:  # yfinance lanza tipos variados según el fallo
        log.warning("Descarga de flujos fallida: %s", ex)
        raise DataUnavailableError("No se pudieron descargar los precios del mercado") from ex
    out: dict[str, pd.DataFrame] = {}
    for t in tickers:
        try:
            df = raw[t][["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
        except KeyError:
            log.info("Sin datos de %s", t)
            continue
        if len(df) >= MIN_BARS:
            out[t] = df
    if not out:
        raise DataUnavailableError("No se pudieron obtener los precios del mercado")
    return out


@disk_cache("flows", max_age=20 * 60, keep=lambda prices: len(prices) == len(CATALOG))
def fetch_prices_saved() -> dict[str, pd.DataFrame]:
    """`fetch_prices` guardada 20 minutos en disco (solo si llegaron todos los activos): sobrevive a un reinicio."""
    return fetch_prices()


def period_return(close: pd.Series, days: int) -> float:
    """Rendimiento entre la última fecha y la del último cierre disponible `days` días antes."""
    close = close.dropna()
    if close.empty:
        return float("nan")
    ref = close.index[-1] - pd.Timedelta(days=days)
    past = close[close.index <= ref]
    if past.empty:
        return float("nan")
    return float(close.iloc[-1] / past.iloc[-1] - 1)


def ytd_return(close: pd.Series) -> float:
    """Rendimiento desde el último cierre del año anterior."""
    close = close.dropna()
    year_start = pd.Timestamp(year=close.index[-1].year, month=1, day=1)
    past = close[close.index < year_start]
    return float(close.iloc[-1] / past.iloc[-1] - 1) if len(past) else float("nan")


def chaikin_money_flow(df: pd.DataFrame, n: int = 20) -> float:
    """CMF de n días en [-1, 1]: positivo = cierres cerca del máximo con volumen (compra), negativo = venta."""
    d = df.tail(n)
    rng = (d["High"] - d["Low"]).replace(0, np.nan)
    mfm = ((d["Close"] - d["Low"]) - (d["High"] - d["Close"])) / rng
    vol = d["Volume"].sum()
    return float((mfm.fillna(0) * d["Volume"]).sum() / vol) if vol > 0 else float("nan")


def relative_volume(df: pd.DataFrame, recent: int = 5, base: int = 50) -> float:
    """Volumen promedio de los últimos `recent` días entre el de los `base` días anteriores (1.0 = normal)."""
    vol = df["Volume"]
    if len(vol) < recent + base or vol.tail(recent + base).iloc[:base].mean() <= 0:
        return float("nan")
    return float(vol.tail(recent).mean() / vol.tail(recent + base).iloc[:base].mean())


def flow_table(prices: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Una fila por activo: rendimientos, YTD, CMF y volumen relativo."""
    rows = []
    for a in CATALOG:
        df = prices.get(a.ticker)
        if df is None:
            continue
        close = df["Close"]
        row = {"Ticker": a.ticker, "Activo": a.name, "Clase": a.group}
        row.update({h: period_return(close, d) for h, d in HORIZONS.items()})
        row["YTD"] = ytd_return(close)
        row["CMF"] = chaikin_money_flow(df)
        row["Vol. relativo"] = relative_volume(df)
        rows.append(row)
    return pd.DataFrame(rows).set_index("Ticker")


FLAT_RETURN = 0.01  # dentro de ±1% el rendimiento se considera plano


def verdict(avg_return: float, avg_cmf: float) -> str:
    """Entra / Sale / Mixto según el rendimiento promedio del grupo y su presión de compra (CMF).
    Entra: sube ≥1% sin presión de venta, o no baja y hay presión de compra. Sale: lo inverso."""
    if avg_return != avg_return:
        return "Sin datos"
    cmf = 0.0 if avg_cmf != avg_cmf else avg_cmf
    if (avg_return >= FLAT_RETURN and cmf >= CMF_SELL) or (avg_return >= 0 and cmf >= CMF_BUY):
        return "Entra"
    if (avg_return <= -FLAT_RETURN and cmf <= CMF_BUY) or (avg_return <= 0 and cmf <= CMF_SELL):
        return "Sale"
    return "Mixto"


def class_summary(table: pd.DataFrame, horizon: str) -> pd.DataFrame:
    """Promedio por clase de activo: rendimiento del horizonte, CMF y veredicto."""
    rows = []
    for cls in CLASSES:
        part = table[table["Clase"] == cls]
        if part.empty:
            continue
        ret, cmf = float(part[horizon].mean()), float(part["CMF"].mean())
        best = part[horizon].idxmax() if part[horizon].notna().any() else None
        rows.append(
            {
                "Clase": cls,
                "Rendimiento": ret,
                "CMF": cmf,
                "Veredicto": verdict(ret, cmf),
                "Líder": NAMES.get(best, "—") if best else "—",
                "Activos": len(part),
            }
        )
    return pd.DataFrame(rows).set_index("Clase")


RISK_PAIRS = [
    (
        "Apetito de riesgo",
        "SPY",
        "TLT",
        "Acciones vs. bonos largos del Tesoro",
        "Si las acciones superan a los bonos, el mercado busca crecimiento; si no, busca seguridad.",
    ),
    (
        "Crédito",
        "HYG",
        "IEF",
        "Bonos de alto riesgo vs. Tesoro",
        "Si los bonos arriesgados superan al Tesoro, hay confianza en que las empresas pagarán.",
    ),
    ("Refugio", "GLD", "SPY", "Oro vs. acciones", "Si el oro supera a las acciones, el dinero busca protección."),
    (
        "Ciclo económico",
        "CPER",
        "GLD",
        "Cobre vs. oro",
        "El cobre depende de la industria y el oro es refugio: si el cobre gana, se espera crecimiento.",
    ),
    (
        "Cripto",
        "BTC-USD",
        "SPY",
        "Bitcoin vs. acciones",
        "Mide si el apetito por activos muy especulativos crece o se enfría.",
    ),
]


def risk_signals(table: pd.DataFrame, horizon: str) -> pd.DataFrame:
    """Diferencia de rendimiento entre pares de activos (a menos b, en puntos porcentuales)."""
    rows = []
    for name, a, b, label, meaning in RISK_PAIRS:
        if a in table.index and b in table.index:
            diff = float(table.loc[a, horizon] - table.loc[b, horizon])
            rows.append(
                {
                    "Señal": name,
                    "Comparación": label,
                    "Diferencia": diff,
                    "Lectura": meaning,
                    "Gana": NAMES[a] if diff > 0 else NAMES[b],
                }
            )
    return pd.DataFrame(rows)


def class_index(prices: dict[str, pd.DataFrame], days: int | None = 365) -> pd.DataFrame:
    """Índice base 100 de cada clase: promedio simple de los rendimientos diarios de sus activos.
    `days` limita la ventana (base 100 al inicio); None usa toda la historia descargada."""
    cols = {}
    for cls in CLASSES:
        rets = [
            prices[a.ticker]["Close"].dropna().pct_change() for a in CATALOG if a.group == cls and a.ticker in prices
        ]
        if not rets:
            continue
        daily = pd.concat(rets, axis=1).sort_index().mean(axis=1, skipna=True).fillna(0.0)
        if days is not None:
            daily = daily[daily.index > daily.index[-1] - pd.Timedelta(days=days)]
        cols[cls] = (1 + daily).cumprod() * 100
    return pd.DataFrame(cols).sort_index().ffill().dropna(how="all")


# ───────── proyección ─────────
def historical_growth(series: pd.Series) -> float:
    """Crecimiento anual compuesto (CAGR) de toda la historia disponible."""
    s = series.dropna()
    years = (s.index[-1] - s.index[0]).days / 365
    return float((s.iloc[-1] / s.iloc[0]) ** (1 / years) - 1) if years > 0 and s.iloc[0] > 0 else float("nan")


def _volatility(log_returns: pd.Series, lookback: int) -> tuple[float, float]:
    """Desviación diaria de los últimos `lookback` días y observaciones por año (para escalarla al horizonte)."""
    r = log_returns[log_returns.index > log_returns.index[-1] - pd.Timedelta(days=lookback)]
    span_years = max((r.index[-1] - r.index[0]).days / 365, 1e-9)
    return float(r.std()), len(r) / span_years


def projection_cone(series: pd.Series, horizons: tuple[int, ...] = (30, 60, 90), lookback: int = 180) -> pd.DataFrame:
    """Rango estadístico a futuro: último valor x exp(±z·σ·√h), con la volatilidad de los últimos `lookback` días y
    sin tendencia (deriva cero). Incluye dos escenarios de referencia: que siga el ritmo de los últimos 3 meses
    y que crezca a su ritmo histórico (CAGR de toda la historia)."""
    s = series.dropna()
    daily_sd, obs_per_year = _volatility(np.log(s / s.shift(1)).dropna(), lookback)
    pace, cagr = period_return(s, 91), historical_growth(s)
    last = float(s.iloc[-1])
    rows = []
    for h in horizons:
        sd = daily_sd * np.sqrt(obs_per_year * h / 365)
        rows.append(
            {
                "Días": h,
                "Central": last,
                "Bajo 1σ": last * np.exp(-sd),
                "Alto 1σ": last * np.exp(sd),
                "Bajo 2σ": last * np.exp(-2 * sd),
                "Alto 2σ": last * np.exp(2 * sd),
                "Mismo ritmo": last * (1 + pace) ** (h / 91) if pace == pace else float("nan"),
                "Tendencia histórica": last * (1 + cagr) ** (h / 365) if cagr == cagr else float("nan"),
            }
        )
    return pd.DataFrame(rows).set_index("Días")


def projection_table(index: pd.DataFrame, horizon: int) -> pd.DataFrame:
    """Proyección por clase a `horizon` días, como cambio porcentual frente a hoy: rangos ±1σ y ±2σ y los dos
    escenarios de referencia (ritmo de los últimos 3 meses y tendencia histórica)."""
    rows = []
    for cls in index.columns:
        s = index[cls].dropna()
        if len(s) < 60:
            continue
        c = projection_cone(s, (horizon,)).iloc[0]
        last = c["Central"]
        rows.append(
            {
                "Clase": cls,
                "Bajo 2σ": c["Bajo 2σ"] / last - 1,
                "Bajo 1σ": c["Bajo 1σ"] / last - 1,
                "Alto 1σ": c["Alto 1σ"] / last - 1,
                "Alto 2σ": c["Alto 2σ"] / last - 1,
                "Ritmo reciente": c["Mismo ritmo"] / last - 1,
                "Tendencia histórica": c["Tendencia histórica"] / last - 1,
            }
        )
    return pd.DataFrame(rows).set_index("Clase")


def range_coverage(index: pd.DataFrame, horizon: int, step: int = 21, warmup: int = 400) -> dict[str, float]:
    """¿Con qué frecuencia el valor real cayó dentro del rango proyectado? Se repite la proyección cada ~mes con la
    información disponible en ese momento. Devuelve el % dentro de ±1σ (esperado ~68%) y de ±2σ (~95%)."""
    inside1: list[bool] = []
    inside2: list[bool] = []
    for cls in index.columns:
        s = index[cls].dropna()
        # Mismos rangos que projection_cone(s[:t]), pero los rendimientos se calculan una sola vez
        # (el rendimiento de cada día no depende de dónde se corte la serie).
        log_ret = np.log(s / s.shift(1)).dropna()
        for t in s.index[warmup::step]:
            target = t + pd.Timedelta(days=horizon)
            if target > s.index[-1]:
                break
            real = float(s[s.index <= target].iloc[-1])
            last = float(s[:t].iloc[-1])
            daily_sd, obs_per_year = _volatility(log_ret[log_ret.index <= t], 180)
            sd = daily_sd * np.sqrt(obs_per_year * horizon / 365)
            inside1.append(last * np.exp(-sd) <= real <= last * np.exp(sd))
            inside2.append(last * np.exp(-2 * sd) <= real <= last * np.exp(2 * sd))
    n = len(inside1)
    return {
        "n": n,
        "dentro_1": float(np.mean(inside1)) if n else float("nan"),
        "dentro_2": float(np.mean(inside2)) if n else float("nan"),
    }
