"""Calculadora de proyección de precio por EPS (fórmulas de DESIGN_GROWTH_CALCULATOR.md, sección 6).

EPS_y     = EPS_inicial x Π(1 + g_y/100) x (1 + (recompras% - dilución%)/100)^y
precio_y  = EPS_y x P/E futuro
precio MoS = precio x (1 - margen de seguridad/100)
retorno total = precio MoS / precio actual - 1
retorno anual = (precio MoS / precio actual)^(1/años) - 1
dividendos = Σ dividendo x (1 + crec. dividendo)^y, y = 1..años
ponderado = Σ probabilidad x precio de cada escenario
"""

import json
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from .fundamentals import BASIS_FY, BASIS_TTM, Statements, adjust_net_income, build_metrics, growth_previous

STORE = Path(__file__).resolve().parents[1] / "data" / "projections.json"
SCENARIOS = ("Bear", "Base", "Bull")


@dataclass(frozen=True)
class Params:
    """Entradas de un escenario. `growth` es una lista con el crecimiento (%) de cada año."""

    start_eps: float
    current_price: float
    growth: list[float]
    future_pe: float
    mos: float = 0.0
    dilution: float = 0.0
    buybacks: float = 0.0
    dividend: float = 0.0
    dividend_growth: float = 0.0

    @property
    def years(self) -> int:
        return len(self.growth)


@dataclass(frozen=True)
class Result:
    eps: list[float]  # índice 0 = EPS inicial, 1..N = EPS proyectado
    price_pre_mos: list[float]  # índice 0 = precio actual
    price: list[float]  # con margen de seguridad; índice 0 = precio actual
    projected_eps: float
    projected_price: float
    projected_price_pre_mos: float
    total_return: float
    annual_return: float
    pre_mos_annual_return: float
    pre_mos_total_return: float
    dividends: float
    return_incl_dividends: float


def eps_path(start: float, growth: list[float], dilution: float = 0.0, buybacks: float = 0.0) -> list[float]:
    """EPS año por año (el índice 0 es el EPS inicial): EPS_y = inicial x Π(1+g) x (1+(recompras-dilución)/100)^y."""
    net_shares = 1 + (buybacks - dilution) / 100
    return [start] + [
        start * float(np.prod([1 + g / 100 for g in growth[:y]])) * net_shares**y for y in range(1, len(growth) + 1)
    ]


def project(p: Params) -> Result:
    eps = eps_path(p.start_eps, p.growth, p.dilution, p.buybacks)
    pre = [p.current_price] + [e * p.future_pe for e in eps[1:]]
    keep = 1 - p.mos / 100
    net = [p.current_price] + [x * keep for x in pre[1:]]
    ratio = net[-1] / p.current_price if p.current_price else float("nan")
    pre_ratio = pre[-1] / p.current_price if p.current_price else float("nan")
    years = p.years
    annual = ratio ** (1 / years) - 1 if ratio > 0 and years else float("nan")
    pre_annual = pre_ratio ** (1 / years) - 1 if pre_ratio > 0 and years else float("nan")
    dividends = sum(p.dividend * (1 + p.dividend_growth / 100) ** y for y in range(1, years + 1))
    incl = (net[-1] + dividends) / p.current_price - 1 if p.current_price else float("nan")
    return Result(
        eps, pre, net, eps[-1], net[-1], pre[-1], ratio - 1, annual, pre_annual, pre_ratio - 1, dividends, incl
    )


def weighted(results: dict[str, Result], probs: dict[str, float]) -> Result:
    """Resultado ponderado por probabilidad (las probabilidades son % y deben sumar 100)."""
    total = sum(probs.values()) or 1.0
    w = {k: probs[k] / total for k in results}

    def mix(attr: str) -> list[float]:
        return [
            sum(w[k] * getattr(results[k], attr)[i] for k in results)
            for i in range(len(next(iter(results.values())).eps))
        ]

    first = next(iter(results.values()))
    eps, pre, net = mix("eps"), mix("price_pre_mos"), mix("price")
    current = first.price[0]
    years = len(eps) - 1
    ratio = net[-1] / current if current else float("nan")
    pre_ratio = pre[-1] / current if current else float("nan")
    dividends = sum(w[k] * results[k].dividends for k in results)
    return Result(
        eps,
        pre,
        net,
        eps[-1],
        net[-1],
        pre[-1],
        ratio - 1,
        ratio ** (1 / years) - 1 if ratio > 0 and years else float("nan"),
        pre_ratio ** (1 / years) - 1 if pre_ratio > 0 and years else float("nan"),
        pre_ratio - 1,
        dividends,
        (net[-1] + dividends) / current - 1 if current else float("nan"),
    )


# ───────── valores iniciales a partir de los estados financieros ─────────
@dataclass(frozen=True)
class Defaults:
    price: float
    eps_ttm: float
    pe: float
    growth: float  # % anual sugerido
    cagr: pd.DataFrame  # filas Ingresos / Utilidad por acción; columnas 1A, 3A, 5A
    analyst_eps: dict[str, float] = field(default_factory=dict)  # {"0y": 8.82, "+1y": 9.58}
    analyst_growth: float = float("nan")  # % esperado (año +1)


def _num(info: dict, key: str) -> float:
    v = info.get(key)
    return float(v) if isinstance(v, int | float) else float("nan")


def eps_ttm(st: Statements, eps_type: tuple[str, ...] = ()) -> float:
    """EPS de los últimos 12 meses. 'Non-Op' quita lo no operativo; 'Tax' y 'All' usan la utilidad normalizada."""
    m = build_metrics(st, "Q")
    mode = "Ninguno"
    if "Non-Op" in eps_type and not ({"Tax", "All"} & set(eps_type)):
        mode = "Sin no-op."
    elif {"Tax", "All"} & set(eps_type):
        mode = "Normalizado"
    eps = adjust_net_income(m, mode)["eps"].dropna()
    if len(eps) >= 4:
        return float(eps.tail(4).sum())
    annual = build_metrics(st, "A")["eps"].dropna()
    return float(annual.iloc[-1]) if len(annual) else float("nan")


def defaults(st: Statements, eps_type: tuple[str, ...] = ()) -> Defaults:
    info = st.info
    g = growth_previous(st, BASIS_TTM if not st.sec_ttm.empty else BASIS_FY)
    cagr = g.loc[["Ingresos", "Utilidad por acción"], ["1A", "3A", "5A"]]
    eps_g = [float(v) * 100 for v in cagr.loc["Utilidad por acción"] if v == v]
    suggested = eps_g[1] if len(eps_g) > 1 else eps_g[0] if eps_g else 10.0
    analyst = {k: float(st.eps_est["avg"].get(k, np.nan)) for k in ("0y", "+1y")} if "avg" in st.eps_est.columns else {}
    ag = float(st.eps_est["growth"].get("+1y", np.nan)) * 100 if "growth" in st.eps_est.columns else float("nan")
    return Defaults(
        price=_num(info, "currentPrice"),
        eps_ttm=eps_ttm(st, eps_type),
        pe=_num(info, "trailingPE"),
        growth=round(min(max(suggested, 0.0), 40.0), 1),
        cagr=cagr,
        analyst_eps=analyst,
        analyst_growth=ag,
    )


# ───────── escenarios guardados ─────────
def load_saved(path: Path = STORE) -> list[dict]:
    try:
        return json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return []


def save_projection(record: dict, path: Path = STORE) -> None:
    """Agrega un escenario al archivo local (data/projections.json)."""
    items = load_saved(path)
    items.append({"fecha": date.today().isoformat(), **record})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf8")


def clear_saved(path: Path = STORE) -> None:
    path.unlink(missing_ok=True)


def params_record(p: Params) -> dict:
    return asdict(p)
