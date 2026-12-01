"""Historial anual de ingresos y EPS desde la SEC (EDGAR, datos XBRL públicos).

Yahoo entrega ~4 años; la SEC publica los reportes anuales (10-K) de cada empresa de EE. UU. desde ~2009,
lo que permite calcular crecimientos a 5 y 10 años. La SEC exige identificarse con un correo de contacto:
se lee de la variable de entorno SEC_CONTACT o del archivo local data/sec_contact.txt (no se versiona).

Ajuste por divisiones de acciones: cada dato del EPS se toma de la presentación MÁS RECIENTE del año y se
divide entre las divisiones de acciones ocurridas después de la fecha en que se publicó, para dejarlo en la
base de acciones actual (p. ej. Netflix dividió 10 a 1 en 2025: el EPS de 2022 publicado como 9.95 vale 0.995).
"""

import json
import logging
import os
import time
from pathlib import Path

import pandas as pd
import requests
import yfinance as yf

from .cache import disk_cache, memo
from .errors import DataUnavailableError

log = logging.getLogger(__name__)
DATA = Path(__file__).resolve().parents[1] / "data"
CONTACT_FILE = DATA / "sec_contact.txt"
CACHE_DIR = DATA / "sec_cache"
CACHE_DAYS = 7
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
TIMEOUT = 60
YEARS = 12
REVENUE_CONCEPTS = [
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet",
    "SalesRevenueGoodsNet",
]
EPS_CONCEPTS = ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"]


def contact() -> str | None:
    """Correo de contacto que pide la SEC (variable de entorno o archivo local)."""
    env = os.environ.get("SEC_CONTACT", "").strip()
    if env:
        return env
    try:
        return CONTACT_FILE.read_text(encoding="utf8").strip() or None
    except OSError:
        return None


def _headers() -> dict:
    who = contact()
    if not who:
        raise DataUnavailableError("Falta el correo de contacto de la SEC (data/sec_contact.txt o SEC_CONTACT).")
    return {"User-Agent": f"quant-trading-agent personal-research-tool {who}"}


def _get_json(url: str):
    try:
        r = requests.get(url, headers=_headers(), timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()
    except (requests.RequestException, ValueError) as ex:
        log.warning("SEC no disponible (%s): %s", url, ex)
        raise DataUnavailableError("No se pudo consultar la SEC") from ex


def _cached_json(path: Path, url: str):
    """JSON de la SEC con caché en disco de 7 días."""
    if path.exists() and time.time() - path.stat().st_mtime < CACHE_DAYS * 86400:
        try:
            return json.loads(path.read_text(encoding="utf8"))
        except (OSError, ValueError):
            pass
    data = _get_json(url)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf8")
    except OSError:
        log.info("No se pudo guardar la caché de la SEC")
    return data


@memo(ttl=CACHE_DAYS * 86400)
def _ticker_map() -> dict[str, int]:
    """Símbolo -> CIK. En disco 7 días: así un reinicio del servidor no vuelve a descargar la lista."""
    data = _cached_json(CACHE_DIR / "company_tickers.json", TICKERS_URL)
    return {v["ticker"].upper(): int(v["cik_str"]) for v in data.values()}


def cik_for(ticker: str) -> int:
    cik = _ticker_map().get(ticker.upper())
    if cik is None:
        raise DataUnavailableError(f"{ticker} no figura en la SEC (¿empresa extranjera?)")
    return cik


@memo(ttl=120, maxsize=2)
def company_facts(cik: int) -> dict:
    """Datos XBRL de la empresa, con caché en disco de 7 días (el archivo pesa varios MB).
    En memoria solo 2 minutos y 2 empresas (ocupa mucho): el historial anual y el de 12 meses se piden a la vez
    y así comparten una sola descarga o lectura."""
    return _cached_json(CACHE_DIR / f"{cik}.json", FACTS_URL.format(cik=cik))


@memo(ttl=600)
@disk_cache("splits", max_age=86400, keep=lambda s: s is not None and len(s) > 0)
def _splits(ticker: str) -> pd.Series:
    return yf.Ticker(ticker).splits


def ticker_splits(ticker: str) -> pd.Series | None:
    """Divisiones de acciones (descargar el historial completo tarda 1-3 s; se guardan 1 día en disco).
    None si Yahoo falla."""
    try:
        return _splits(ticker)
    except Exception as ex:  # yfinance lanza tipos variados según el fallo
        log.info("Sin divisiones de %s: %s", ticker, ex)
        return None


def annual_entries(facts: dict, concepts: list[str], unit: str) -> pd.DataFrame:
    """Valores anuales (10-K, ~12 meses) por fecha de cierre, con la presentación más reciente de cada año.
    Si varios conceptos cubren años distintos, se completan en orden de prioridad."""
    gaap = facts.get("facts", {}).get("us-gaap", {})
    out: pd.DataFrame | None = None
    for concept in concepts:
        rows = gaap.get(concept, {}).get("units", {}).get(unit, [])
        df = pd.DataFrame(rows)
        if df.empty or not {"start", "end", "val", "filed", "form"}.issubset(df.columns):
            continue
        df = df[df["form"].astype(str).str.startswith("10-K")].copy()
        df["start"], df["end"], df["filed"] = (pd.to_datetime(df[c]) for c in ("start", "end", "filed"))
        days = (df["end"] - df["start"]).dt.days
        df = df[(days >= 350) & (days <= 380)]
        if df.empty:
            continue
        df = df.sort_values("filed").groupby("end").last()[["val", "filed"]]
        out = df if out is None else out.combine_first(df)
    return out if out is not None else pd.DataFrame(columns=["val", "filed"])


def split_factor(splits: pd.Series, filed: pd.Timestamp) -> float:
    """Producto de las divisiones de acciones posteriores a `filed` (2 = una división 2 a 1)."""
    if splits is None or len(splits) == 0:
        return 1.0
    idx = (
        pd.to_datetime(splits.index).tz_localize(None) if splits.index.tz is not None else pd.to_datetime(splits.index)
    )
    later = splits[idx > filed]
    return float(later.prod()) if len(later) else 1.0


def build_history(facts: dict, splits: pd.Series | None) -> pd.DataFrame:
    """Ingresos y EPS anuales (columnas revenue y eps; índice = cierre del ejercicio), EPS ajustado por divisiones."""
    revenue = annual_entries(facts, REVENUE_CONCEPTS, "USD")["val"].astype(float)
    eps_rows = annual_entries(facts, EPS_CONCEPTS, "USD/shares")
    eps = pd.Series(
        [float(v) / split_factor(splits, filed) for v, filed in zip(eps_rows["val"], eps_rows["filed"], strict=True)],
        index=eps_rows.index,
        dtype=float,
    )
    hist = pd.DataFrame({"revenue": revenue, "eps": eps}).sort_index()
    return hist.tail(YEARS)


def annual_history(ticker: str) -> pd.DataFrame:
    """Historial anual de la SEC para una acción; lanza DataUnavailableError si no hay datos."""
    facts = company_facts(cik_for(ticker))
    splits = ticker_splits(ticker)
    hist = build_history(facts, splits)
    if hist.dropna(how="all").empty:
        raise DataUnavailableError(f"La SEC no tiene historial anual de {ticker}")
    return hist


# ───────── últimos 12 meses (TTM) con los reportes trimestrales ─────────
def _kind(days: int) -> str | None:
    """Tipo de periodo según su duración: acumulado de 3, 6 o 9 meses, o año completo."""
    for kind, lo, hi in (("Q1", 80, 100), ("Q2", 170, 195), ("Q3", 260, 285), ("FY", 350, 380)):
        if lo <= days <= hi:
            return kind
    return None


def duration_entries(
    facts: dict, concepts: list[str], unit: str, splits: pd.Series | None = None, adjust_splits: bool = False
) -> pd.DataFrame:
    """Periodos acumulados (3, 6, 9 y 12 meses) de los 10-K y 10-Q, con la presentación más reciente de cada uno.
    Columnas: start, end, val, kind. Si `adjust_splits`, `val` queda en la base de acciones actual."""
    gaap = facts.get("facts", {}).get("us-gaap", {})
    frames = []
    for rank, concept in enumerate(concepts):
        df = pd.DataFrame(gaap.get(concept, {}).get("units", {}).get(unit, []))
        if df.empty or not {"start", "end", "val", "filed", "form"}.issubset(df.columns):
            continue
        df = df[df["form"].astype(str).str.startswith(("10-K", "10-Q"))].copy()
        df["start"], df["end"], df["filed"] = (pd.to_datetime(df[c]) for c in ("start", "end", "filed"))
        df["kind"] = (df["end"] - df["start"]).dt.days.map(_kind)
        df = df.dropna(subset=["kind"]).sort_values("filed").groupby(["start", "end"], as_index=False).last()
        if adjust_splits:
            df["val"] = [float(v) / split_factor(splits, f) for v, f in zip(df["val"], df["filed"], strict=True)]
        df["rank"] = rank
        frames.append(df[["start", "end", "val", "kind", "rank"]])
    if not frames:
        return pd.DataFrame(columns=["start", "end", "val", "kind"])
    allrows = pd.concat(frames).sort_values("rank").drop_duplicates(["start", "end"], keep="first")
    return allrows.drop(columns="rank").reset_index(drop=True)


def _near(by_end: pd.Series, date: pd.Timestamp, tol_days: int = 10) -> float | None:
    """Valor cuyo cierre está a menos de `tol_days` de `date` (los años de 52/53 semanas varían unos días)."""
    if by_end.empty:
        return None
    gap = (by_end.index.to_series() - date).abs()
    best = gap.idxmin()
    return float(by_end[best]) if gap[best] <= pd.Timedelta(days=tol_days) else None


def ttm_series(entries: pd.DataFrame) -> pd.Series:
    """Últimos 12 meses a cada cierre trimestral:
    año fiscal anterior + acumulado del año actual - acumulado del año pasado a la misma fecha."""
    if entries.empty:
        return pd.Series(dtype=float)
    fy = entries[entries["kind"] == "FY"].set_index("end")["val"].astype(float)
    out: dict[pd.Timestamp, float] = {end: float(v) for end, v in fy.items()}
    ytd = entries[entries["kind"] != "FY"]
    for r in ytd.itertuples():
        prev_fy = _near(fy, r.start - pd.Timedelta(days=1))
        same = ytd[ytd["kind"] == r.kind].set_index("end")["val"].astype(float)
        prev_ytd = _near(same, r.end - pd.DateOffset(years=1))
        if prev_fy is not None and prev_ytd is not None:
            out[r.end] = prev_fy + float(r.val) - prev_ytd
    return pd.Series(out).sort_index()


def build_ttm(facts: dict, splits: pd.Series | None) -> pd.DataFrame:
    """Ingresos y EPS de los últimos 12 meses a cada cierre trimestral (columnas revenue y eps)."""
    revenue = ttm_series(duration_entries(facts, REVENUE_CONCEPTS, "USD"))
    eps = ttm_series(duration_entries(facts, EPS_CONCEPTS, "USD/shares", splits, adjust_splits=True))
    return pd.DataFrame({"revenue": revenue, "eps": eps}).sort_index().tail(48)


def ttm_history(ticker: str) -> pd.DataFrame:
    """Historial de últimos 12 meses de la SEC; lanza DataUnavailableError si no hay datos."""
    facts = company_facts(cik_for(ticker))
    splits = ticker_splits(ticker)
    hist = build_ttm(facts, splits)
    if hist.dropna(how="all").empty:
        raise DataUnavailableError(f"La SEC no tiene historial trimestral de {ticker}")
    return hist
