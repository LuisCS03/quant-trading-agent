"""Estados financieros, múltiplos, estimados y resultados de una empresa (Yahoo Finance).

Yahoo entrega ~5 trimestres y 4 años de estados financieros, 16 trimestres de EPS real
vs. estimado y estimados de analistas para 2 trimestres y 2 años. Las razones de retorno
(ROE, ROA, ROIC) se anualizan a partir del trimestre.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import yfinance as yf

from .cache import disk_cache
from .data import ticker_info, validate_ticker
from .errors import DataUnavailableError, NoStatementsError
from .sec import annual_history, ttm_history

log = logging.getLogger(__name__)
DEFAULT_TAX_RATE = 0.21
# Etiqueta -> (periodo de Yahoo, recorte en días o None)
PRICE_RANGES = {
    "1S": ("5d", None),
    "1M": ("1mo", None),
    "6M": ("6mo", None),
    "1A": ("1y", None),
    "2A": ("2y", None),
    "3A": ("5y", 3 * 365),
    "5A": ("5y", None),
    "10A": ("10y", None),
}
GROWTH_ROWS = [
    ("Ingresos", "revenue"),
    ("Utilidad por acción", "eps"),
    ("Flujo de caja libre", "fcf"),
    ("Ingreso operativo", "operating_income"),
    ("EBITDA", "ebitda"),
    ("EBIT", "ebit"),
    ("Utilidad bruta", "gross_profit"),
    ("Flujo de caja operativo", "ocf"),
]
GROWTH_YEARS = (1, 2, 3, 5, 10)
FLOW_COLS = [
    "revenue",
    "gross_profit",
    "ebitda",
    "ebit",
    "operating_income",
    "net_income",
    "fcf",
    "ocf",
    "sbc",
    "buybacks",
    "dividends",
    "capex",
]
STOCK_COLS = ["cash", "total_debt", "equity", "assets", "shares", "current_assets", "current_liab", "inventory"]


@dataclass
class Statements:
    info: dict
    income_q: pd.DataFrame
    balance_q: pd.DataFrame
    cashflow_q: pd.DataFrame
    income_a: pd.DataFrame
    balance_a: pd.DataFrame
    cashflow_a: pd.DataFrame
    eps_est: pd.DataFrame = field(default_factory=pd.DataFrame)
    rev_est: pd.DataFrame = field(default_factory=pd.DataFrame)
    eps_hist: pd.DataFrame = field(default_factory=pd.DataFrame)
    sec_history: pd.DataFrame = field(default_factory=pd.DataFrame)  # ingresos y EPS anuales (SEC)
    sec_ttm: pd.DataFrame = field(default_factory=pd.DataFrame)  # ingresos y EPS de los últimos 12 meses (SEC)


def _tidy(df: pd.DataFrame | None) -> pd.DataFrame:
    """Filas = periodos (ascendente), columnas = partidas. Vacío si no hay datos."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return pd.DataFrame()
    out = df.T.apply(pd.to_numeric, errors="coerce")
    out.index = pd.to_datetime(out.index)
    return out.sort_index()


def _tidy_eps_history(df: pd.DataFrame | None) -> pd.DataFrame:
    """Resultados reportados y por reportar: fecha, EPS estimado, EPS real, sorpresa (%)."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return pd.DataFrame(columns=["estimate", "actual", "surprise"])
    out = df.rename(columns={"EPS Estimate": "estimate", "Reported EPS": "actual", "Surprise(%)": "surprise"})
    out = out[["estimate", "actual", "surprise"]].apply(pd.to_numeric, errors="coerce")
    out.index = pd.to_datetime(out.index).tz_localize(None)
    return out.sort_index()


INSTRUMENT_TYPES = {
    "ETF": "un ETF",
    "MUTUALFUND": "un fondo mutuo",
    "INDEX": "un índice",
    "CRYPTOCURRENCY": "una criptomoneda",
    "CURRENCY": "una divisa",
    "FUTURE": "un futuro",
}


def _no_statements_message(ticker: str, info: dict) -> str:
    """Explica por qué no hay estados financieros: instrumento sin balance o símbolo no encontrado."""
    kind = INSTRUMENT_TYPES.get(str(info.get("quoteType", "")).upper())
    name = info.get("longName") or info.get("shortName")
    if kind:
        detail = f" ({name})" if name else ""
        return (
            f"{ticker} es {kind}{detail}. Esta página es para acciones de empresas, que sí publican estados "
            "financieros. Prueba con el símbolo de una acción, por ejemplo AAPL."
        )
    return f"No encontré estados financieros de {ticker}. Revisa que el símbolo esté bien escrito."


@disk_cache("earnings_dates", max_age=3 * 3600, keep=lambda df: isinstance(df, pd.DataFrame) and not df.empty)
def _earnings_dates(ticker: str) -> pd.DataFrame | None:
    """Resultados reportados y por reportar: es la consulta más lenta de la ficha (~3 s), así que se guarda
    3 horas en disco para que un reinicio del servidor no la repita."""
    return yf.Ticker(ticker).get_earnings_dates(limit=16)


def fetch_statements(ticker: str) -> Statements:
    """Descarga en paralelo todos los datos de la empresa."""
    ticker = validate_ticker(ticker)
    t = yf.Ticker(ticker)
    getters = {
        "info": lambda: ticker_info(ticker),
        "income_q": lambda: t.quarterly_income_stmt,
        "balance_q": lambda: t.quarterly_balance_sheet,
        "cashflow_q": lambda: t.quarterly_cashflow,
        "income_a": lambda: t.income_stmt,
        "balance_a": lambda: t.balance_sheet,
        "cashflow_a": lambda: t.cashflow,
        "eps_est": lambda: t.earnings_estimate,
        "rev_est": lambda: t.revenue_estimate,
        "eps_hist": lambda: _earnings_dates(ticker),
        "sec": lambda: annual_history(ticker),
        "sec_ttm": lambda: ttm_history(ticker),
    }

    def run(item):
        name, fn = item
        try:
            return name, fn()
        except Exception as ex:  # yfinance lanza tipos variados según el fallo
            log.info("Sin %s de %s: %s", name, ticker, ex)
            return name, None

    # Un hilo por consulta: todas arrancan a la vez y el total es el de la más lenta (antes 4 esperaban turno).
    with ThreadPoolExecutor(max_workers=len(getters)) as pool:
        res = dict(pool.map(run, getters.items()))
    frames = {k: _tidy(res[k]) for k in ("income_q", "balance_q", "cashflow_q", "income_a", "balance_a", "cashflow_a")}
    if frames["income_q"].empty and frames["income_a"].empty:
        info = res.get("info") or {}
        raise NoStatementsError(_no_statements_message(ticker, info), info)
    est = {k: res[k] if isinstance(res[k], pd.DataFrame) else pd.DataFrame() for k in ("eps_est", "rev_est")}
    sec = res["sec"] if isinstance(res["sec"], pd.DataFrame) else pd.DataFrame()
    sec_ttm = res["sec_ttm"] if isinstance(res["sec_ttm"], pd.DataFrame) else pd.DataFrame()
    return Statements(
        info=res["info"] or {},
        eps_hist=_tidy_eps_history(res["eps_hist"]),
        sec_history=sec,
        sec_ttm=sec_ttm,
        **frames,
        **est,
    )


def _col(df: pd.DataFrame, *names: str) -> pd.Series:
    """Primera partida disponible entre `names`; NaN si ninguna existe."""
    for n in names:
        if n in df.columns:
            return df[n]
    return pd.Series(np.nan, index=df.index, dtype=float)


def build_metrics(st: Statements, freq: str = "Q") -> pd.DataFrame:
    """Tabla de métricas por periodo. `freq`: 'Q' trimestral o 'A' anual."""
    inc, bal, cf = (
        (st.income_q, st.balance_q, st.cashflow_q) if freq == "Q" else (st.income_a, st.balance_a, st.cashflow_a)
    )
    idx = inc.index.union(bal.index).union(cf.index).sort_values()
    inc, bal, cf = inc.reindex(idx), bal.reindex(idx), cf.reindex(idx)
    k = 4 if freq == "Q" else 1  # factor de anualización
    lag = 4 if freq == "Q" else 1  # periodos para comparar contra el mismo periodo del año anterior

    m = pd.DataFrame(index=idx)
    m["revenue"] = _col(inc, "Total Revenue", "Operating Revenue")
    m["eps"] = _col(inc, "Diluted EPS", "Basic EPS")
    m["gross_profit"] = _col(inc, "Gross Profit")
    m["ebit"] = _col(inc, "EBIT")
    m["ebitda"] = _col(inc, "EBITDA", "Normalized EBITDA")
    m["operating_income"] = _col(inc, "Operating Income")
    m["net_income"] = _col(inc, "Net Income", "Net Income Common Stockholders")
    m["normalized_income"] = _col(inc, "Normalized Income")
    m["other_income"] = _col(inc, "Other Non Operating Income Expenses", "Other Income Expense")
    m["opex"] = _col(inc, "Operating Expense", "Total Expenses")
    m["sga"] = _col(inc, "Selling General And Administration")
    m["rnd"] = _col(inc, "Research And Development")
    m["interest_expense"] = _col(inc, "Interest Expense").abs()
    m["da"] = _col(inc, "Reconciled Depreciation").fillna(_col(cf, "Depreciation And Amortization"))
    m["fcf"] = _col(cf, "Free Cash Flow")
    m["ocf"] = _col(cf, "Operating Cash Flow")
    m["capex"] = _col(cf, "Capital Expenditure").abs()
    m["buybacks"] = _col(cf, "Repurchase Of Capital Stock").abs()
    m["sbc"] = _col(cf, "Stock Based Compensation")
    m["dividends"] = _col(cf, "Cash Dividends Paid", "Common Stock Dividend Paid").abs()
    m["cash"] = _col(bal, "Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments")
    m["lt_debt"] = _col(bal, "Long Term Debt")
    m["st_debt"] = _col(bal, "Current Debt", "Current Debt And Capital Lease Obligation")
    m["total_debt"] = _col(bal, "Total Debt").fillna(m["lt_debt"].fillna(0) + m["st_debt"].fillna(0))
    m["shares"] = _col(bal, "Ordinary Shares Number", "Share Issued")
    m["equity"] = _col(bal, "Stockholders Equity", "Common Stock Equity")
    m["liabilities"] = _col(bal, "Total Liabilities Net Minority Interest")
    m["assets"] = _col(bal, "Total Assets")
    m["inventory"] = _col(bal, "Inventory")
    m["deferred_revenue"] = _col(bal, "Current Deferred Revenue")
    m["current_assets"] = _col(bal, "Current Assets")
    m["current_liab"] = _col(bal, "Current Liabilities")
    invested = _col(bal, "Invested Capital")
    tax = _col(inc, "Tax Rate For Calcs").fillna(DEFAULT_TAX_RATE).clip(0, 0.5)
    m["tax_rate"] = tax

    rev = m["revenue"].replace(0, np.nan)
    m["gross_margin"] = m["gross_profit"] / rev * 100
    m["op_margin"] = m["operating_income"] / rev * 100
    m["net_margin"] = m["net_income"] / rev * 100
    m["fcf_margin"] = m["fcf"] / rev * 100
    m["roe"] = m["net_income"] * k / m["equity"].replace(0, np.nan) * 100
    m["roa"] = m["net_income"] * k / m["assets"].replace(0, np.nan) * 100
    m["roic"] = m["ebit"] * (1 - tax) * k / invested.replace(0, np.nan) * 100
    m["debt_equity"] = m["total_debt"] / m["equity"].replace(0, np.nan)
    m["debt_assets"] = m["total_debt"] / m["assets"].replace(0, np.nan) * 100
    m["current_ratio"] = m["current_assets"] / m["current_liab"].replace(0, np.nan)
    m["quick_ratio"] = (m["current_assets"] - m["inventory"].fillna(0)) / m["current_liab"].replace(0, np.nan)
    # KPIs de eficiencia y capital
    m["fcf_conversion"] = m["fcf"] / m["net_income"].replace(0, np.nan) * 100
    m["sbc_pct_rev"] = m["sbc"] / rev * 100
    m["sbc_pct_ni"] = m["sbc"] / m["net_income"].replace(0, np.nan) * 100
    m["buyback_vs_sbc"] = m["buybacks"] / m["sbc"].replace(0, np.nan)
    m["net_debt_ebitda"] = (m["total_debt"] - m["cash"]) / (m["ebitda"] * k).replace(0, np.nan)
    m["interest_coverage"] = m["ebit"] / m["interest_expense"].replace(0, np.nan)
    m["rev_growth"] = m["revenue"].pct_change(lag, fill_method=None) * 100
    m["rule_of_40"] = m["rev_growth"] + m["fcf_margin"]
    if freq == "Q":
        m["fcf_ps"] = m["fcf"].rolling(4).sum() / m["shares"].replace(0, np.nan)
    return m


def ttm(st: Statements) -> dict[str, float]:
    """Valores de los últimos 12 meses (flujos) y del último balance (saldos).
    Si no hay 4 trimestres, usa el último año fiscal."""
    mq, ma = build_metrics(st, "Q"), build_metrics(st, "A")
    out: dict[str, float] = {}
    for col in FLOW_COLS:
        s = mq[col].dropna()
        a = ma[col].dropna()
        out[col] = float(s.tail(4).sum()) if len(s) >= 4 else float(a.iloc[-1]) if len(a) else float("nan")
    for col in STOCK_COLS:
        s = mq[col].dropna()
        a = ma[col].dropna()
        out[col] = float(s.iloc[-1]) if len(s) else float(a.iloc[-1]) if len(a) else float("nan")
    return out


def _annual_series(st: Statements, col: str, yahoo: pd.DataFrame) -> pd.Series:
    """Serie anual más larga disponible: SEC (hasta 12 años) completada con los años más nuevos de Yahoo.
    Solo ingresos (revenue) y EPS (eps) existen en la SEC; el resto usa Yahoo (~4 años)."""
    y = yahoo[col].dropna()
    if col not in ("revenue", "eps") or st.sec_history.empty or col not in st.sec_history:
        return y
    s = st.sec_history[col].dropna()
    if s.empty:
        return y
    newer = y[y.index > s.index.max() + pd.Timedelta(days=30)]
    return pd.concat([s, newer])


BASIS_FY, BASIS_TTM = "Año fiscal", "12 meses"
SEC_ROWS = ("revenue", "eps")


def _ttm_growth(st: Statements, col: str) -> list[float]:
    """Crecimiento anual compuesto de los últimos 12 meses contra los 12 meses de hace N años."""
    s = st.sec_ttm[col].dropna() if col in st.sec_ttm else pd.Series(dtype=float)
    if s.empty:
        return [np.nan] * len(GROWTH_YEARS)
    now_date, now = s.index[-1], float(s.iloc[-1])
    out = []
    for years in GROWTH_YEARS:
        target = now_date - pd.DateOffset(years=years)
        gap = (s.index.to_series() - target).abs()
        best = gap.idxmin()
        past = float(s[best])
        ok = gap[best] <= pd.Timedelta(days=20) and past > 0 and now > 0
        out.append((now / past) ** (1 / years) - 1 if ok else np.nan)
    return out


def growth_previous(st: Statements, basis: str = BASIS_FY) -> pd.DataFrame:
    """Crecimiento histórico (promedio anual compuesto) a 1, 2, 3, 5 y 10 años.
    Base "Año fiscal": años fiscales cerrados. Base "12 meses": últimos 12 meses contra los 12 meses de hace N años
    (solo ingresos y utilidad por acción, que salen de la SEC; las demás filas quedan vacías)."""
    m = build_metrics(st, "A")
    rows = {}
    for label, col in GROWTH_ROWS:
        if basis == BASIS_TTM and col in SEC_ROWS and not st.sec_ttm.empty:
            rows[label] = _ttm_growth(st, col)
            continue
        if basis == BASIS_TTM:
            rows[label] = [np.nan] * len(GROWTH_YEARS)
            continue
        s = _annual_series(st, col, m)
        vals = []
        for years in GROWTH_YEARS:
            ok = len(s) > years and s.iloc[-1 - years] > 0 and s.iloc[-1] > 0
            vals.append((s.iloc[-1] / s.iloc[-1 - years]) ** (1 / years) - 1 if ok else np.nan)
        rows[label] = vals
    return pd.DataFrame(rows, index=[f"{y}A" for y in GROWTH_YEARS]).T


def _estimate_keys(freq: str) -> list[tuple[str, str]]:
    return (
        [("0q", "Próx. trimestre"), ("+1q", "Trim. siguiente")]
        if freq == "Q"
        else [("0y", "Año actual"), ("+1y", "Año siguiente")]
    )


def growth_forward(st: Statements) -> pd.DataFrame:
    """Crecimiento esperado por los analistas para los próximos periodos."""
    keys = _estimate_keys("Q") + _estimate_keys("A")
    rows = {"Ingresos": [], "Utilidad por acción": []}
    for key, _ in keys:
        for name, df in (("Ingresos", st.rev_est), ("Utilidad por acción", st.eps_est)):
            rows[name].append(float(df["growth"].get(key, np.nan)) if "growth" in df.columns else np.nan)
    return pd.DataFrame(rows, index=[label for _, label in keys]).T


def multiples(info: dict) -> dict[str, float]:
    """Múltiplos de valuación con los nombres que usa Yahoo."""

    def num(key: str) -> float:
        v = info.get(key)
        return float(v) if isinstance(v, int | float) else float("nan")

    return {
        "P/E (12 meses)": num("trailingPE"),
        "P/E futuro": num("forwardPE"),
        "P/S (ventas)": num("priceToSalesTrailing12Months"),
        "P/B (libros)": num("priceToBook"),
        "EV/EBITDA": num("enterpriseToEbitda"),
        "PEG": num("trailingPegRatio"),
    }


def _num(info: dict, key: str) -> float:
    v = info.get(key)
    return float(v) if isinstance(v, int | float) else float("nan")


def market_cap(st: Statements) -> float:
    """Capitalización = precio x acciones diluidas promedio del último trimestre (como otras fuentes);
    si no hay datos, la de Yahoo."""
    price = _num(st.info, "currentPrice")
    shares = st.income_q["Diluted Average Shares"].dropna() if "Diluted Average Shares" in st.income_q else []
    if price == price and len(shares):
        return price * float(shares.iloc[-1])
    return _num(st.info, "marketCap")


def ntm_estimates(st: Statements) -> tuple[float, float]:
    """EPS e ingresos de los PRÓXIMOS 4 trimestres (aproximado). Yahoo solo estima 2 trimestres: se suman y los
    otros 2 se toman de los mismos trimestres del año anterior (ya reportados) crecidos con la tasa que esperan
    los analistas para el año siguiente. Devuelve (nan, nan) si faltan datos."""
    nan = float("nan")
    try:
        eps_prev = st.income_q["Diluted EPS"].dropna().tail(2)
        rev_prev = st.income_q["Total Revenue"].dropna().tail(2)
        e0, e1 = (float(st.eps_est["avg"][k]) for k in ("0q", "+1q"))
        r0, r1 = (float(st.rev_est["avg"][k]) for k in ("0q", "+1q"))
        g_eps, g_rev = float(st.eps_est["growth"]["+1y"]), float(st.rev_est["growth"]["+1y"])
    except (KeyError, TypeError, ValueError):
        return nan, nan
    if len(eps_prev) < 2 or len(rev_prev) < 2:
        return nan, nan
    return e0 + e1 + float(eps_prev.sum()) * (1 + g_eps), r0 + r1 + float(rev_prev.sum()) * (1 + g_rev)


def valuation_table(st: Statements) -> pd.DataFrame:
    """P/E, P/S y EV/EBITDA: últimos 12 meses, siguiente 12 meses y años estimados."""
    info = st.info
    price, mcap = _num(info, "currentPrice"), market_cap(st)
    rev_ttm = ttm(st)["revenue"]
    ntm_eps, ntm_rev = ntm_estimates(st)

    def est(df: pd.DataFrame, key: str) -> float:
        return float(df["avg"].get(key, np.nan)) if "avg" in df.columns else float("nan")

    years = estimates_table(st, "A")["Periodo"].tolist()
    cols = ["12M", "Próx. 12M", f"{years[0]} (est.)", f"{years[1]} (est.)"]
    pe = [
        _num(info, "trailingPE"),
        price / ntm_eps if ntm_eps == ntm_eps and ntm_eps > 0 else _num(info, "forwardPE"),
        price / est(st.eps_est, "0y"),
        price / est(st.eps_est, "+1y"),
    ]
    ps = [
        mcap / rev_ttm if rev_ttm == rev_ttm and rev_ttm > 0 else _num(info, "priceToSalesTrailing12Months"),
        mcap / ntm_rev if ntm_rev == ntm_rev and ntm_rev > 0 else np.nan,
        mcap / est(st.rev_est, "0y"),
        mcap / est(st.rev_est, "+1y"),
    ]
    ev = [_num(info, "enterpriseToEbitda"), np.nan, np.nan, np.nan]
    return pd.DataFrame({"P/E": pe, "P/S": ps, "EV/EBITDA": ev}, index=cols).T


def estimates_table(st: Statements, freq: str = "Q") -> pd.DataFrame:
    """Estimados de analistas por periodo: EPS e ingresos (promedio, rango y crecimiento) y número de analistas."""
    base = (st.income_q if freq == "Q" else st.income_a).index
    rows = []
    for n, (key, _) in enumerate(_estimate_keys(freq), start=1):
        if len(base):
            end = base[-1] + (pd.DateOffset(months=3 * n) if freq == "Q" else pd.DateOffset(years=n))
            label = f"T{(end.month - 1) // 3 + 1} {end.year}" if freq == "Q" else f"{end.year}"
        else:
            label = key

        def pick(df: pd.DataFrame, col: str, _key: str = key) -> float:
            return float(df[col].get(_key, np.nan)) if col in df.columns else float("nan")

        rows.append(
            {
                "Periodo": label,
                "EPS": pick(st.eps_est, "avg"),
                "EPS mín": pick(st.eps_est, "low"),
                "EPS máx": pick(st.eps_est, "high"),
                "EPS crec.": pick(st.eps_est, "growth"),
                "Ingresos": pick(st.rev_est, "avg"),
                "Ing. mín": pick(st.rev_est, "low"),
                "Ing. máx": pick(st.rev_est, "high"),
                "Ing. crec.": pick(st.rev_est, "growth"),
                "Analistas": pick(st.eps_est, "numberOfAnalysts"),
            }
        )
    return pd.DataFrame(rows)


def valuation_history(m: pd.DataFrame, freq: str, prices: pd.Series) -> pd.DataFrame:
    """Múltiplos al cierre de cada periodo: precio de ese día contra los últimos 12 meses reportados."""
    px = prices.copy()
    px.index = pd.to_datetime(px.index).tz_localize(None)
    close = pd.Series([px[:d].iloc[-1] if len(px[:d]) else np.nan for d in m.index], index=m.index)
    n = 4 if freq == "Q" else 1

    def t(col: str) -> pd.Series:
        return m[col].rolling(n).sum() if n > 1 else m[col]

    mcap = close * m["shares"]
    ev = mcap + m["total_debt"].fillna(0) - m["cash"].fillna(0)
    out = pd.DataFrame(index=m.index)
    out["pe"] = close / t("eps").replace(0, np.nan)
    out["ps"] = mcap / t("revenue").replace(0, np.nan)
    out["p_fcf"] = mcap / t("fcf").replace(0, np.nan)
    out["ev_ebitda"] = ev / t("ebitda").replace(0, np.nan)
    out["fcf_yield"] = t("fcf") / mcap * 100
    out["div_yield"] = t("dividends") / mcap * 100
    return out


def price_history(ticker: str, rng: str) -> pd.Series:
    """Cierres para el gráfico de precio. `rng` es una clave de PRICE_RANGES."""
    ticker = validate_ticker(ticker)
    period, days = PRICE_RANGES[rng]
    hist = yf.Ticker(ticker).history(period=period, auto_adjust=False)
    if hist.empty:
        raise DataUnavailableError(f"Sin precios de {ticker}")
    close = hist["Close"]
    if days:
        close = close[close.index >= close.index[-1] - pd.Timedelta(days=days)]
    return close


ADJUSTMENTS = ["Ninguno", "Sin no-op.", "Normalizado"]
PERIOD_YEARS = {"1A": 1, "2A": 2, "3A": 3, "5A": 5, "Máx": None}


def adjust_net_income(m: pd.DataFrame, mode: str) -> pd.DataFrame:
    """Ajusta utilidad neta, EPS y margen neto.
    'Sin no-op.': quita los otros ingresos no operativos (después de impuestos).
    'Normalizado': usa la utilidad normalizada de Yahoo (sin partidas inusuales)."""
    if mode == "Ninguno":
        return m
    out = m.copy()
    if mode == "Sin no-op.":
        adjusted = out["net_income"] - out["other_income"].fillna(0) * (1 - out["tax_rate"])
    else:
        adjusted = out["normalized_income"].fillna(out["net_income"])
    ratio = (adjusted / out["net_income"].replace(0, np.nan)).fillna(1.0)
    out["eps"] = out["eps"] * ratio
    out["net_income"] = adjusted
    out["net_margin"] = adjusted / out["revenue"].replace(0, np.nan) * 100
    return out


def limit_periods(m: pd.DataFrame, freq: str, label: str) -> pd.DataFrame:
    """Recorta a los últimos N años (4 trimestres o 1 periodo anual por año)."""
    years = PERIOD_YEARS.get(label)
    return m if years is None else m.tail(years * (4 if freq == "Q" else 1))


def smooth(m: pd.DataFrame, window: int) -> pd.DataFrame:
    """Media móvil de `window` periodos sobre todas las series (1 = sin suavizar)."""
    return m if window <= 1 else m.rolling(window, min_periods=1).mean()
