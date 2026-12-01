"""Probabilidad implícita de cambio de tasas en la próxima reunión de la Fed.

Se deduce de los futuros de fondos federales a 30 días (ZQ, precio = 100 - tasa
promedio del mes), como la herramienta CME FedWatch pero simplificada: solo asume
tres resultados posibles (-25, 0, +25 pb).
"""
import calendar
import io
import logging
from dataclasses import dataclass
from datetime import date

import pandas as pd
import yfinance as yf

from . import config
from .data import http_get_text
from .errors import DataUnavailableError

log = logging.getLogger(__name__)
MONTH_CODES = "FGHJKMNQUVXZ"
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFF"


@dataclass(frozen=True)
class FedOutlook:
    reunion: date
    dias: int
    tasa_actual: float
    tasa_implicita: float
    cambio_pb: float
    p_sube: float
    p_baja: float
    p_mantiene: float


def _contract(year: int, month: int) -> str:
    return f"ZQ{MONTH_CODES[month - 1]}{str(year)[2:]}.CBT"


def fetch_future_rates(pairs: list[tuple[int, int]]) -> dict[tuple[int, int], float]:
    """Tasa implícita (100 - precio) de varios contratos en UNA sola descarga.
    Los contratos sin datos se omiten del resultado."""
    contracts = [_contract(y, m) for y, m in pairs]
    d = yf.download(contracts, period="7d", progress=False, auto_adjust=True)
    if d.empty:
        return {}
    close = d["Close"]
    if isinstance(close, pd.Series):
        close = close.to_frame(contracts[0])
    last = close.ffill().iloc[-1]
    return {pair: 100 - float(last[c])
            for pair, c in zip(pairs, contracts, strict=True) if c in last and pd.notna(last[c])}


def current_rate() -> float:
    """Tasa efectiva de fondos federales (FRED, serie DFF)."""
    df = pd.read_csv(io.StringIO(http_get_text(FRED_URL)))
    if df.shape[1] < 2 or df.dropna().empty:
        raise DataUnavailableError("Respuesta inesperada de FRED")
    return float(df.dropna().iloc[-1, 1])


def _next_month(y: int, m: int) -> tuple[int, int]:
    return (y + 1, 1) if m == 12 else (y, m + 1)


def next_meeting(today: date | None = None) -> date | None:
    today = today or date.today()
    return next((d for d in config.FOMC_DATES if d >= today), None)


def implied_post_meeting_rate(r0: float, meeting: date, rate_for_month) -> float:
    """Tasa vigente tras la reunión. Si el mes siguiente no tiene reunión, es
    directamente la de su contrato; si la tiene, se despeja del promedio del mes
    de la reunión ponderando por días. `rate_for_month(year, month)` entrega la
    tasa implícita de un contrato."""
    ny, nm = _next_month(meeting.year, meeting.month)
    if not any(d.year == ny and d.month == nm for d in config.FOMC_DATES):
        return rate_for_month(ny, nm)
    n = calendar.monthrange(meeting.year, meeting.month)[1]
    w = meeting.day / n
    return (rate_for_month(meeting.year, meeting.month) - w * r0) / (1 - w)


def probabilities_from_rates(r0: float, r1: float, meeting: date, today: date) -> FedOutlook:
    delta = r1 - r0                      # cambio esperado (puntos porcentuales)
    k = min(abs(delta) / config.FED_STEP, 1.0)
    return FedOutlook(meeting, (meeting - today).days, r0, r1, delta * 100,
                      k if delta > 0 else 0.0, k if delta < 0 else 0.0, 1 - k)


def _months_from(start_year: int, start_month: int, n: int) -> list[tuple[int, int]]:
    out, y, m = [], start_year, start_month
    for _ in range(n):
        out.append((y, m))
        y, m = _next_month(y, m)
    return out


def fed_probabilities(today: date | None = None, futures: dict | None = None, r0: float | None = None) -> FedOutlook:
    """`futures` y `r0` (tasa actual) permiten reutilizar descargas ya hechas (ver `fetch_future_rates`)."""
    today = today or date.today()
    meeting = next_meeting(today)
    if meeting is None:
        raise DataUnavailableError(
            "No hay más reuniones de la Fed cargadas. Añade las fechas nuevas en quant/config.py (FOMC_DATES).")
    futures = futures or fetch_future_rates(_months_from(meeting.year, meeting.month, 2))

    def rate_for(year: int, month: int) -> float:
        if (year, month) not in futures:
            raise DataUnavailableError(f"Sin datos del contrato {_contract(year, month)}")
        return futures[(year, month)]

    r0 = current_rate() if r0 is None else r0
    r1 = implied_post_meeting_rate(r0, meeting, rate_for)
    return probabilities_from_rates(r0, r1, meeting, today)


def meeting_path(today: date | None = None, months: int = config.FED_MONTHS_AHEAD,
                 futures: dict | None = None) -> tuple[pd.DataFrame, int]:
    """Tasa implícita promedio por mes. Devuelve (curva, meses sin datos)."""
    today = today or date.today()
    pairs = _months_from(today.year, today.month, months)
    futures = futures or fetch_future_rates(pairs)
    rows = [{"Mes": f"{y}-{m:02d}", "Tasa implícita (%)": futures[(y, m)]} for y, m in pairs if (y, m) in futures]
    missing = months - len(rows)
    if missing:
        log.info("%d contrato(s) sin datos en la curva", missing)
    return pd.DataFrame(rows, columns=["Mes", "Tasa implícita (%)"]), missing
