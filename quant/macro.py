"""Indicadores macroeconómicos de EE. UU. desde FRED (Reserva Federal de St. Louis, sin clave).

Los semáforos son reglas prácticas con umbrales fijos, no un diagnóstico oficial.
"""
import io
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import pandas as pd

from .cache import disk_cache
from .data import http_get_text
from .errors import DataUnavailableError

log = logging.getLogger(__name__)
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={id}&cosd={start}"

SERIES = {
    "cpi": "CPIAUCSL", "core_cpi": "CPILFESL", "unrate": "UNRATE", "payems": "PAYEMS",
    "curve": "T10Y2Y", "y10": "DGS10", "fed": "DFF", "vix": "VIXCLS",
    "gdp": "A191RL1Q225SBEA", "sentiment": "UMCSENT", "dollar": "DTWEXBGS", "oil": "DCOILWTICO",
}


@dataclass(frozen=True)
class Spec:
    key: str
    title: str
    unit: str                  # sufijo para mostrar ("%", " pp", " mil", "")
    help: str                  # umbrales de los colores (tooltip)
    kind: str | None = None    # "lower_better", "higher_better" o None (solo informativo)
    green: float = 0.0
    red: float = 0.0
    decimals: int = 1
    group: str = ""
    why: str = ""              # explicación en lenguaje llano: qué es y por qué importa


GROUPS = {
    "Precios y costo de vida": "Qué tan rápido suben los precios. Si suben demasiado, el dinero rinde menos y "
                               "la Fed responde subiendo las tasas.",
    "Empleo": "Si la gente tiene trabajo e ingresos. Es la base del consumo y una de las primeras señales "
              "cuando la economía se enfría.",
    "Crecimiento y ánimo": "Cuánto crece la economía y qué tan optimistas están los hogares, que son los que "
                           "más gastan.",
    "Dinero y tasas": "Cuánto cuesta el dinero. Tasas altas encarecen los créditos y suelen presionar a las acciones.",
    "Mercado": "Cómo se siente el mercado hoy: miedo, fuerza del dólar y costo de la energía.",
}

SPECS = [
    Spec("inflation", "Inflación (IPC, anual)", "%",
         "La meta de la Fed es 2%. 🟢 < 2.5% · 🟡 2.5-4% · 🔴 > 4%.", "lower_better", 2.5, 4.0,
         group="Precios y costo de vida",
         why="Cuánto más caro está todo que hace un año. Si es alta, tu dinero compra menos y la Fed sube las "
             "tasas para frenarla."),
    Spec("core", "Inflación subyacente", "%", "Sin alimentos ni energía. 🟢 < 2.5% · 🟡 2.5-4% · 🔴 > 4%.",
         "lower_better", 2.5, 4.0, group="Precios y costo de vida",
         why="La inflación sin los precios más cambiantes (comida y combustible). Muestra si el aumento de "
             "precios es de fondo o pasajero."),
    Spec("unrate", "Desempleo", "%", "🟢 < 4.5% · 🟡 4.5-5.5% · 🔴 > 5.5%.", "lower_better", 4.5, 5.5,
         group="Empleo",
         why="Porcentaje de personas que buscan trabajo y no lo tienen. Si sube rápido, la economía se está "
             "debilitando."),
    Spec("sahm", "Regla de Sahm", " pp", "Desde 0.5 señala recesión en marcha. 🟢 < 0.3 · 🟡 0.3-0.5 · 🔴 ≥ 0.5.",
         "lower_better", 0.3, 0.5, 2, group="Empleo",
         why="Alarma de recesión: compara el desempleo reciente con su mínimo del último año. Si sube 0.5 puntos "
             "o más, históricamente ya había una recesión."),
    Spec("payrolls", "Empleos creados (mes)", " mil", "🟢 > 150 mil · 🟡 0-150 mil · 🔴 negativo.",
         "higher_better", 150, 0, 0, group="Empleo",
         why="Cuántos puestos de trabajo se sumaron el último mes. Una economía sana suele crear más de 150 mil."),
    Spec("gdp", "PIB (trimestral anualizado)", "%", "🟢 > 2% · 🟡 0-2% · 🔴 negativo.", "higher_better", 2.0, 0.0,
         group="Crecimiento y ánimo",
         why="Cuánto crece la economía del país. Si es negativo varios trimestres seguidos, hay recesión."),
    Spec("sentiment", "Confianza del consumidor", "", "Su promedio histórico ronda 85. "
         "🟢 > 80 · 🟡 60-80 · 🔴 < 60.", "higher_better", 80, 60, group="Crecimiento y ánimo",
         why="Qué tan optimistas están los hogares sobre su economía. Si cae, la gente gasta menos, y el consumo "
             "es cerca del 70% de la economía de EE. UU."),
    Spec("fed", "Tasa de la Fed", "%", "Informativo: importa su dirección.", None, decimals=2,
         group="Dinero y tasas",
         why="El precio del dinero en EE. UU. Si sube, los créditos se encarecen y las acciones suelen sufrir; "
             "si baja, suelen ayudarse."),
    Spec("y10", "Bono a 10 años", "%", "Informativo: importa su dirección.", None, decimals=2,
         group="Dinero y tasas",
         why="Lo que paga el gobierno por prestarle a 10 años. Es la referencia de las hipotecas. Si sube mucho, "
             "las acciones pierden atractivo frente a este bono, que es más seguro."),
    Spec("curve", "Curva 10 años − 2 años", " pp", "🟢 > 0.25 · 🟡 0-0.25 · 🔴 invertida (negativa).",
         "higher_better", 0.25, 0.0, 2, group="Dinero y tasas",
         why="Diferencia entre lo que pagan los bonos largos y los cortos. Normalmente es positiva. Cuando se "
             "invierte (bajo cero) ha precedido a casi todas las recesiones."),
    Spec("vix", "VIX (miedo en bolsa)", "", "🟢 < 16 · 🟡 16-25 · 🔴 > 25.", "lower_better", 16, 25,
         group="Mercado",
         why="El 'índice del miedo': cuánta volatilidad espera el mercado. Calmo si está bajo, y se dispara "
             "cuando hay caídas fuertes."),
    Spec("dollar", "Índice del dólar", "", "Informativo: importa su dirección.", None, group="Mercado",
         why="La fuerza del dólar frente a otras monedas. Un dólar fuerte le resta ganancias a las empresas que "
             "venden en el exterior."),
    Spec("oil", "Petróleo WTI", " USD", "Informativo: importa su dirección.", None, group="Mercado",
         why="Precio del barril. Un petróleo caro encarece el transporte y casi todo lo demás, y empuja la "
             "inflación."),
]


@dataclass(frozen=True)
class Indicator:
    spec: Spec
    value: float
    previous: float
    date: pd.Timestamp
    status: str                # verde / amarillo / rojo / info

    @property
    def change(self) -> float:
        return self.value - self.previous


def classify(spec: Spec, value: float) -> str:
    """Semáforo según los umbrales del indicador ('info' si no tiene)."""
    if spec.kind is None or pd.isna(value):
        return "info"
    if spec.kind == "lower_better":
        return "verde" if value < spec.green else "rojo" if value >= spec.red else "amarillo"
    return "verde" if value > spec.green else "rojo" if value < spec.red else "amarillo"


def fetch_series(series_id: str, start: str) -> pd.Series:
    """Serie de FRED como pd.Series indexada por fecha (sin vacíos)."""
    txt = http_get_text(FRED_CSV.format(id=series_id, start=start))
    df = pd.read_csv(io.StringIO(txt))
    if df.shape[1] < 2:
        raise DataUnavailableError(f"Respuesta inesperada de FRED para {series_id}")
    s = pd.Series(pd.to_numeric(df.iloc[:, 1], errors="coerce").to_numpy(),
                  index=pd.to_datetime(df.iloc[:, 0]), name=series_id).dropna()
    if s.empty:
        raise DataUnavailableError(f"FRED no devolvió datos de {series_id}")
    return s


def fetch_all(start: str) -> dict[str, pd.Series]:
    """Todas las series crudas en paralelo; las que fallan se omiten (se registran en el log)."""
    def one(item):
        key, sid = item
        try:
            return key, fetch_series(sid, start)
        except DataUnavailableError as ex:
            log.warning("Serie %s omitida: %s", sid, ex)
            return key, None

    with ThreadPoolExecutor(max_workers=len(SERIES)) as pool:
        return {k: s for k, s in pool.map(one, SERIES.items()) if s is not None}


@disk_cache("fred", max_age=5 * 3600, keep=lambda raw: len(raw) == len(SERIES))
def fetch_all_saved(start: str) -> dict[str, pd.Series]:
    """`fetch_all` guardada 5 horas en disco (solo si llegaron todas las series): sobrevive a un reinicio."""
    return fetch_all(start)


def sahm_rule(unrate: pd.Series) -> pd.Series:
    """Media de 3 meses del desempleo menos su mínimo de los últimos 12 meses."""
    ma3 = unrate.rolling(3).mean()
    return (ma3 - ma3.rolling(12).min()).dropna()


def derived_series(raw: dict[str, pd.Series]) -> dict[str, pd.Series]:
    """Series listas para mostrar (variaciones anuales, cambios mensuales, regla de Sahm)."""
    d: dict[str, pd.Series] = {}
    if "cpi" in raw:
        d["inflation"] = (raw["cpi"].pct_change(12) * 100).dropna()
    if "core_cpi" in raw:
        d["core"] = (raw["core_cpi"].pct_change(12) * 100).dropna()
    if "unrate" in raw:
        d["unrate"] = raw["unrate"]
        d["sahm"] = sahm_rule(raw["unrate"])
    if "payems" in raw:
        d["payrolls"] = raw["payems"].diff().dropna()
    for key in ("gdp", "curve", "vix", "sentiment", "fed", "y10", "dollar", "oil"):
        if key in raw:
            d[key] = raw[key]
    return d


def build_indicators(series: dict[str, pd.Series]) -> list[Indicator]:
    out = []
    for spec in SPECS:
        s = series.get(spec.key)
        if s is None or len(s) < 2:
            continue
        out.append(Indicator(spec, float(s.iloc[-1]), float(s.iloc[-2]), s.index[-1],
                             classify(spec, float(s.iloc[-1]))))
    return out
