import logging
import re

import pandas as pd
import requests
import yfinance as yf

from . import config
from .cache import memo
from .errors import DataUnavailableError

log = logging.getLogger(__name__)


def validate_ticker(ticker: str) -> str:
    """Normaliza y valida un símbolo antes de enviarlo a un servicio externo."""
    t = (ticker or "").upper().strip()
    if not re.match(config.TICKER_PATTERN, t):
        raise ValueError(f"Símbolo inválido: {ticker!r}")
    return t


def http_get_text(url: str) -> str:
    """GET con timeout, User-Agent identificable y comprobación de estado."""
    try:
        r = requests.get(url, headers={"User-Agent": config.USER_AGENT}, timeout=config.HTTP_TIMEOUT)
        r.raise_for_status()
    except requests.RequestException as ex:
        log.warning("Fallo HTTP en %s: %s", url, ex)
        raise DataUnavailableError(f"No se pudo consultar {url.split('/')[2]}") from ex
    return r.text


@memo(ttl=900)
def ticker_info(ticker: str) -> dict:
    """Ficha de Yahoo (`.info`, la consulta más lenta: 1-3 s). Se comparte 15 minutos entre páginas
    (análisis, fundamentales, S&P 500) para no descargarla varias veces."""
    return yf.Ticker(ticker).info


def last_close(ticker: str) -> float:
    """Último precio de cierre disponible."""
    hist = yf.Ticker(ticker).history(period="5d")
    if hist.empty:
        raise DataUnavailableError(f"Sin precio para {ticker}")
    return float(hist["Close"].iloc[-1])


def all_time_high(ticker: str) -> float:
    """Precio máximo de toda la historia disponible (máximos semanales ajustados)."""
    ticker = validate_ticker(ticker)
    try:
        df = yf.download(ticker, period="max", interval="1wk", auto_adjust=True, progress=False)
    except Exception as ex:  # yfinance lanza tipos variados según el fallo
        log.warning("yfinance falló para %s: %s", ticker, ex)
        raise DataUnavailableError(f"No se pudo obtener el historial de {ticker}") from ex
    if df.empty:
        raise DataUnavailableError(f"Sin datos para {ticker}")
    high = df["High"].iloc[:, 0] if df["High"].ndim > 1 else df["High"]
    return float(high.max())


def load_prices(ticker: str, period: str = "5y", interval: str = "1d") -> pd.DataFrame:
    """Descarga OHLCV ajustado. Devuelve columnas Open/High/Low/Close/Volume."""
    ticker = validate_ticker(ticker)
    try:
        df = yf.download(ticker, period=period, interval=interval, auto_adjust=True, progress=False)
    except Exception as ex:  # yfinance lanza tipos variados según el fallo
        log.warning("yfinance falló para %s: %s", ticker, ex)
        raise DataUnavailableError(f"No se pudieron descargar datos de {ticker}") from ex
    if df.empty:
        raise DataUnavailableError(f"Sin datos para {ticker}")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
    if len(df) < config.MIN_HISTORY_ROWS:
        raise DataUnavailableError(
            f"{ticker} tiene solo {len(df)} días de historial; se necesitan al menos {config.MIN_HISTORY_ROWS}.")
    return df
