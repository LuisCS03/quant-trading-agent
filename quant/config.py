"""Constantes y umbrales del proyecto (un solo lugar para ajustarlos)."""
from datetime import date

# ── Datos de precios ──
MIN_HISTORY_ROWS = 60           # filas mínimas para calcular los indicadores técnicos
TICKER_PATTERN = r"^[A-Z0-9.\-^=]{1,12}$"

# ── Opciones: sesgo por horizonte ──
PC_OPTIMISTA = 0.7              # put/call por debajo = optimismo
PC_DEFENSIVO = 1.0              # put/call por encima = cobertura
SKEW_OPTIMISTA = 0.02           # skew (diferencia de IV) por debajo = poca prima de protección
SKEW_DEFENSIVO = 0.08           # skew por encima = protección cara
# (nombre, días mínimos, días máximos, días objetivo de las muestras)
HORIZONS = [("Corto plazo (≤30 días)", 1, 30, (7, 21)),
            ("Mediano plazo (31-90 días)", 31, 90, (45, 75)),
            ("Largo plazo (>90 días)", 91, 800, (150, 300))]

# ── Tasas de la Fed ──
FED_STEP = 0.25                 # tamaño típico de un movimiento (puntos porcentuales)
FED_ALERT = 0.50                # probabilidad ≥ → 🔴
FED_WATCH = 0.20                # probabilidad ≥ → 🟡
FED_CURVE_SLOPE = 0.50          # diferencia de tasa a futuro (pp) que marca tendencia
FED_MONTHS_AHEAD = 8
# Día de decisión (segundo día) de las reuniones FOMC. Añade aquí las de años siguientes
# tomándolas del calendario oficial: https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm
FOMC_DATES = [date(2026, 1, 28), date(2026, 3, 18), date(2026, 4, 29), date(2026, 6, 17),
              date(2026, 7, 29), date(2026, 9, 16), date(2026, 10, 28), date(2026, 12, 9),
              date(2027, 1, 27), date(2027, 3, 17), date(2027, 4, 28), date(2027, 6, 9),
              date(2027, 7, 28), date(2027, 9, 15), date(2027, 10, 27), date(2027, 11, 17),
              date(2028, 1, 26)]

# ── Red ──
HTTP_TIMEOUT = 30
USER_AGENT = "quant-trading-agent/1.0 (personal research tool)"

# ── Valuación (P/E = precio ÷ utilidad por acción) ──
PE_CHEAP = 15.0                 # P/E por debajo = barata (el S&P 500 suele rondar 16-22)
PE_EXPENSIVE = 25.0             # P/E por encima = cara; entre ambos = neutral

# Sectores GICS en español
SECTORS_ES = {
    "Communication Services": "Servicios de comunicación",
    "Consumer Discretionary": "Consumo discrecional",
    "Consumer Staples": "Consumo básico",
    "Energy": "Energía",
    "Financials": "Financieras",
    "Health Care": "Salud",
    "Industrials": "Industriales",
    "Information Technology": "Tecnología",
    "Materials": "Materiales",
    "Real Estate": "Bienes raíces",
    "Utilities": "Servicios públicos",
    # Clasificación ICB (lista del Nasdaq-100)
    "Technology": "Tecnología",
    "Telecommunications": "Telecomunicaciones",
    "Basic Materials": "Materiales",
    # Clasificación de Yahoo (lista del NYSE)
    "Consumer Cyclical": "Consumo discrecional",
    "Consumer Defensive": "Consumo básico",
    "Financial Services": "Financieras",
    "Healthcare": "Salud",
}
