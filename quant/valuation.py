"""Valuación de acciones con el múltiplo más usado: P/E (PER) = Precio ÷ Utilidad por acción.

Es una regla práctica, no una verdad: un P/E bajo puede ser una "trampa de valor"
(la empresa gana poco o sus ganancias están cayendo) y uno alto puede ser justo
en una empresa que crece rápido. Por eso se muestran también el P/E futuro y el P/B.
"""

import logging
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import config
from .cache import disk_cache
from .data import ticker_info

log = logging.getLogger(__name__)
COLUMNS = ["Ticker", "PER", "PER futuro", "P/B", "Precio objetivo", "Valoración"]


def classify_pe(pe: float, eps: float = float("nan")) -> str:
    """Barata / Neutral / Cara según el P/E.
    'Sin ganancias': la empresa perdió dinero (utilidad por acción ≤ 0), así que no hay P/E con sentido.
    'Sin dato': Yahoo no trae P/E ni utilidad (empresas recién listadas o sin ganancias)."""
    if pe is None or not np.isfinite(pe):
        return "Sin ganancias" if eps is not None and np.isfinite(eps) and eps <= 0 else "Sin dato"
    if pe <= 0:
        return "Sin ganancias"
    if pe < config.PE_CHEAP:
        return "Barata"
    return "Neutral" if pe <= config.PE_EXPENSIVE else "Cara"


def _fetch_one(ticker: str) -> dict:
    try:
        info = ticker_info(ticker)
    except Exception as ex:  # yfinance lanza tipos variados según el fallo
        log.info("Sin fundamentales de %s: %s", ticker, ex)
        info = {}

    def num(key: str) -> float:
        v = info.get(key)
        return float(v) if isinstance(v, int | float) else float("nan")

    pe = num("trailingPE")
    return {
        "Ticker": ticker,
        "PER": pe,
        "PER futuro": num("forwardPE"),
        "P/B": num("priceToBook"),
        "Precio objetivo": num("targetMeanPrice"),
        "Valoración": classify_pe(pe, num("trailingEps")),
    }


def fetch_valuation(tickers: list[str]) -> pd.DataFrame:
    """P/E, P/E futuro, P/B, precio objetivo de analistas y valoración de cada ticker (descarga en paralelo)."""
    if not tickers:
        return pd.DataFrame(columns=COLUMNS)
    # 16 consultas a la vez: con muchas acciones (S&P 500) tarda la mitad que con 8
    with ThreadPoolExecutor(max_workers=16) as pool:
        rows = list(pool.map(_fetch_one, tickers))
    return pd.DataFrame(rows, columns=COLUMNS)


def _complete(df: pd.DataFrame) -> bool:
    """Todas las acciones trajeron algún dato (si Yahoo limitó consultas, no se guarda en disco)."""
    return bool(df[["PER", "PER futuro", "P/B", "Precio objetivo"]].notna().any(axis=1).all())


@disk_cache("valuation", max_age=5 * 3600, keep=_complete)
def fetch_valuation_saved(tickers: tuple[str, ...]) -> pd.DataFrame:
    """`fetch_valuation` guardada 5 horas en disco (para listas largas, como la del S&P 500)."""
    return fetch_valuation(list(tickers))
