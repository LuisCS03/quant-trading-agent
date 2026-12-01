import io
import logging

import pandas as pd
import requests
import yfinance as yf

from . import config
from .cache import disk_cache
from .data import http_get_text
from .errors import DataUnavailableError

log = logging.getLogger(__name__)
PRICE_COLUMNS = ["Ticker", "Precio", "Máximo histórico", "Caída desde máximo"]
# Índice -> (nombre, página de Wikipedia con la lista, columna de símbolo, de empresa y de sector).
# Las columnas se buscan por prefijo porque Wikipedia les agrega notas al pie ("ICB Industry[2]").
INDEXES = {
    "sp500": (
        "S&P 500",
        "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
        "Symbol",
        "Security",
        "GICS Sector",
    ),
    "nasdaq100": (
        "Nasdaq-100",
        "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies",
        "Ticker",
        "Company",
        "ICB Industry",
    ),
}


def constituents(index: str = "sp500") -> pd.DataFrame:
    """Símbolo, nombre y sector de las empresas del índice (Wikipedia)."""
    name, url, sym, comp, sector = INDEXES[index]
    for df in pd.read_html(io.StringIO(http_get_text(url))):
        cols = {c: next((k for k in df.columns if str(k).startswith(c)), None) for c in (sym, comp, sector)}
        if all(cols.values()) and len(df) >= 50:
            break
    else:
        raise DataUnavailableError(f"La lista del {name} cambió de formato")
    df = df.rename(columns={cols[sym]: "Ticker", cols[comp]: "Empresa", cols[sector]: "Sector"})
    df["Ticker"] = df["Ticker"].astype(str).str.replace(".", "-", regex=False)  # BRK.B -> BRK-B
    df["Sector"] = df["Sector"].map(config.SECTORS_ES).fillna(df["Sector"])
    return df[["Ticker", "Empresa", "Sector"]]


COMPOSITE_URL = "https://api.nasdaq.com/api/screener/stocks"
# Warrants, derechos y unidades cotizan en el Nasdaq pero no son acciones comunes.
NOT_STOCK = r"\b(?:Warrants?|Rights?|Units?)\b"
# "Apple Inc. Common Stock" -> "Apple Inc."
SHARE_SUFFIX = (
    r"\s+(?:Class [A-Z] )?(?:Common Stock|Common Shares|Ordinary Shares|Subordinate Voting Shares|"
    r"American Depositary Shares|Depositary Shares|ADS)\b.*$"
)


def composite_constituents() -> pd.DataFrame:
    """Todas las acciones listadas en el Nasdaq (Nasdaq Composite): símbolo, nombre, sector y capitalización.
    Se excluyen warrants, derechos, unidades y las que no reportan capitalización (p. ej. SPAC sin operar)."""
    try:
        r = requests.get(
            COMPOSITE_URL,
            params={"tableonly": "true", "limit": "10000", "exchange": "nasdaq", "download": "true"},
            headers={"User-Agent": config.USER_AGENT, "Accept": "application/json"},
            timeout=config.HTTP_TIMEOUT,
        )
        r.raise_for_status()
        rows = r.json()["data"]["rows"]
    except (requests.RequestException, ValueError, KeyError, TypeError) as ex:
        log.warning("Fallo descargando la lista del Nasdaq: %s", ex)
        raise DataUnavailableError("No se pudo descargar la lista del Nasdaq") from ex
    df = pd.DataFrame(rows)
    if not {"symbol", "name", "sector", "marketCap"}.issubset(df.columns):
        raise DataUnavailableError("La lista del Nasdaq cambió de formato")
    df = df.rename(columns={"symbol": "Ticker", "name": "Empresa", "sector": "Sector"})
    df["Capitalización"] = pd.to_numeric(df["marketCap"], errors="coerce")
    df = df[(df["Capitalización"] > 0) & ~df["Empresa"].str.contains(NOT_STOCK, case=False, regex=True)]
    df["Ticker"] = df["Ticker"].str.strip().str.replace(".", "-", regex=False)
    df["Empresa"] = df["Empresa"].str.replace(SHARE_SUFFIX, "", case=False, regex=True).str.strip()
    df["Sector"] = df["Sector"].fillna("").map(config.SECTORS_ES).fillna(df["Sector"])
    return df[["Ticker", "Empresa", "Sector", "Capitalización"]].reset_index(drop=True)


def sp500_constituents() -> pd.DataFrame:
    return constituents("sp500")


def drawdown_table(min_drop: float = 0.5, batch: int = 100, index: str = "sp500", min_cap: float = 0.0) -> pd.DataFrame:
    """Acciones del índice cuyo precio actual está al menos `min_drop` por
    debajo de su máximo histórico (máximos semanales de toda la historia; el
    precio es el cierre de la última barra semanal, que puede estar en curso).
    Los lotes que fallan se omiten, se registran en el log y se cuentan en
    `result.attrs["failed_batches"]`."""
    if index == "sp500":
        cons = sp500_constituents()
    elif index == "nasdaq":
        cons = composite_constituents()
        cons = cons[cons["Capitalización"] >= min_cap]  # filtra antes de descargar: miles de acciones pesan
    else:
        cons = constituents(index)
    tickers = cons["Ticker"].tolist()
    rows, failed = [], 0
    for i in range(0, len(tickers), batch):
        chunk = tickers[i : i + batch]
        try:
            data = yf.download(
                chunk, period="max", interval="1wk", auto_adjust=True, progress=False, group_by="ticker", threads=True
            )
        except Exception as ex:  # yfinance lanza tipos variados según el fallo
            log.warning("Lote %d-%d falló: %s", i, i + len(chunk), ex)
            failed += 1
            continue
        for t in chunk:
            try:
                d = data[t][["High", "Close"]].dropna()
            except KeyError:
                continue
            if d.empty:
                continue
            ath, price = d["High"].max(), d["Close"].iloc[-1]
            rows.append({"Ticker": t, "Precio": price, "Máximo histórico": ath, "Caída desde máximo": 1 - price / ath})
    if failed and not rows:
        raise DataUnavailableError("No se pudo descargar ningún lote de precios")
    out = pd.DataFrame(rows, columns=PRICE_COLUMNS).merge(cons, on="Ticker")
    out = out[out["Caída desde máximo"] >= min_drop]
    out = out.sort_values(["Sector", "Caída desde máximo"], ascending=[True, False]).reset_index(drop=True)
    out.attrs["failed_batches"] = failed
    return out


@disk_cache("sp500_drawdown", max_age=23 * 3600, keep=lambda df: not df.attrs.get("failed_batches"))
def full_drawdown_table(index: str = "sp500", min_cap: float = 0.0) -> pd.DataFrame:
    """Tabla de todas las acciones sin filtrar, guardada 23 horas en disco (tarda 1-2 min en descargarse):
    después de reiniciar el servidor se lee del disco. Una lista incompleta (lotes fallidos) no se guarda."""
    if index == "sp500":
        return drawdown_table(0.0)
    return drawdown_table(0.0, index=index, min_cap=min_cap)
