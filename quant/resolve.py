"""Resuelve lo que escribe el usuario a la ACCIÓN de una empresa.

- Un ETF apalancado o temático suele llevar en su nombre el símbolo de la acción que sigue
  (p. ej. "Direxion Daily NFLX Bull 2X Shares" -> NFLX).
- Un nombre ("netflix", "apple") se busca en Yahoo y se queda solo con acciones (nunca ETFs ni fondos).
"""

import logging
import re
from dataclasses import dataclass

import yfinance as yf

log = logging.getLogger(__name__)
# Palabras en mayúsculas de los nombres de ETF que NO son símbolos de acciones
STOPWORDS = {
    "ETF",
    "ETN",
    "ETFS",
    "ULTRA",
    "BULL",
    "BEAR",
    "LONG",
    "SHORT",
    "DAILY",
    "INDEX",
    "FUND",
    "TRUST",
    "USD",
    "LLC",
    "INC",
    "CORP",
    "PLC",
    "THE",
    "AND",
    "SPDR",
    "NYSE",
    "ARCA",
    "FTSE",
    "MSCI",
    "ADR",
}


@dataclass(frozen=True)
class StockMatch:
    symbol: str
    name: str
    reason: str  # "etf" (acción que sigue el ETF) o "name" (encontrada por nombre)


def underlying_candidates(name: str) -> list[str]:
    """Posibles símbolos de acciones dentro del nombre de un ETF (palabras en mayúsculas de 2 a 5 letras)."""
    out: list[str] = []
    for tok in re.findall(r"\b[A-Z]{2,5}\b", name or ""):
        if tok not in STOPWORDS and tok not in out:
            out.append(tok)
    return out


def _equity_quotes(query: str, limit: int = 8) -> list[dict]:
    """Resultados de búsqueda de Yahoo que son acciones (EQUITY); vacío si la búsqueda falla."""
    try:
        quotes = yf.Search(query, max_results=limit).quotes
    except Exception as ex:  # yfinance lanza tipos variados según el fallo
        log.info("Búsqueda fallida de %s: %s", query, ex)
        return []
    return [q for q in quotes if q.get("quoteType") == "EQUITY" and q.get("symbol")]


def suggest_stocks(query: str, info: dict | None = None, limit: int = 3) -> list[StockMatch]:
    """Acciones que corresponden a `query` (un ETF, un símbolo mal escrito o un nombre de empresa)."""
    found: list[StockMatch] = []
    seen: set[str] = set()

    def add(symbol: str, name: str, reason: str) -> None:
        if symbol not in seen and len(found) < limit:
            seen.add(symbol)
            found.append(StockMatch(symbol, name, reason))

    info = info or {}
    etf_name = str(info.get("longName") or info.get("shortName") or "")
    for cand in underlying_candidates(etf_name):
        for q in _equity_quotes(cand):
            if q["symbol"] == cand:
                add(cand, q.get("longname") or q.get("shortname") or cand, "etf")
    for q in _equity_quotes(query):
        add(q["symbol"], q.get("longname") or q.get("shortname") or q["symbol"], "name")
    return found
