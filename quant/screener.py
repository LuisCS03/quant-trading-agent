import io
import logging

import pandas as pd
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


# Sectores de la clasificación de Yahoo. La lista del NYSE se pide sector por sector: así cada
# acción trae su sector y quedan fuera los fondos cerrados, que no tienen sector.
YAHOO_SECTORS = [
    "Basic Materials", "Communication Services", "Consumer Cyclical", "Consumer Defensive", "Energy",
    "Financial Services", "Healthcare", "Industrials", "Real Estate", "Technology", "Utilities",
]
SCREEN_PAGE = 250  # máximo de resultados por consulta


def nyse_constituents(min_cap: float = 0.0) -> pd.DataFrame:
    """Acciones que cotizan en la Bolsa de Nueva York (NYSE) con capitalización mayor que `min_cap`:
    símbolo, nombre, sector y capitalización."""
    from yfinance import EquityQuery as Q

    rows = []
    try:
        for sector in YAHOO_SECTORS:
            query = Q("and", [Q("eq", ["exchange", "NYQ"]), Q("gt", ["intradaymarketcap", max(min_cap, 1)]),
                              Q("eq", ["sector", sector])])
            offset = 0
            while True:
                page = yf.screen(query, size=SCREEN_PAGE, offset=offset, sortField="intradaymarketcap")
                quotes = page.get("quotes") or []
                rows += [{"Ticker": q.get("symbol"), "Empresa": q.get("longName") or q.get("shortName"),
                          "Sector": sector, "Capitalización": q.get("marketCap")} for q in quotes]
                offset += len(quotes)
                if not quotes or offset >= page.get("total", 0):
                    break
    except Exception as ex:  # yfinance lanza tipos variados según el fallo
        log.warning("Fallo descargando la lista del NYSE: %s", ex)
        raise DataUnavailableError("No se pudo descargar la lista del NYSE") from ex
    df = pd.DataFrame(rows, columns=["Ticker", "Empresa", "Sector", "Capitalización"]).dropna(subset=["Ticker"])
    if len(df) < 50:
        raise DataUnavailableError("La lista del NYSE llegó vacía o incompleta")
    df["Ticker"] = df["Ticker"].str.strip().str.replace(".", "-", regex=False)
    df["Empresa"] = df["Empresa"].fillna(df["Ticker"])
    df["Sector"] = df["Sector"].map(config.SECTORS_ES).fillna(df["Sector"])
    return df.drop_duplicates("Ticker").reset_index(drop=True)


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
    elif index == "nyse":
        cons = nyse_constituents(min_cap)  # filtra por tamaño antes de descargar: miles de acciones pesan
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
