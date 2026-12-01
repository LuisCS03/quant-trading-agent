import html
import logging
import re

import pandas as pd
import streamlit as st

from quant import config
from quant.errors import DataUnavailableError, NoStatementsError
from quant.fundamentals import (
    ADJUSTMENTS,
    PERIOD_YEARS,
    PRICE_RANGES,
    adjust_net_income,
    build_metrics,
    estimates_table,
    fetch_statements,
    limit_periods,
    market_cap,
    price_history,
    smooth,
    valuation_history,
)
from quant.resolve import suggest_stocks
from ui.constants import DISCLAIMER
from ui.format import money
from ui.htmltable import show
from ui.prefetch import prefetch
from ui.theme import inject_fundamentals_css
from ui.widgets import pills, ticker_input
from views.fundamentals_charts import GROWTH_MODES, business_specs, kpi_specs, price_chart, valuation_specs
from views.fundamentals_detail import growth_box, render_detail, valuation_box

log = logging.getLogger(__name__)
FREQ = {"Trimestral": "Q", "Anual": "A"}
CHART_TYPES = ["Negocio", "Valuación", "KPI"]
SMOOTH = {"Apagado": 1, "2": 2, "3": 3, "4": 4}
CONTROL_KEYS = [
    "fund_type",
    "fund_freq",
    "fund_period",
    "fund_est",
    "fund_adj",
    "fund_sbc",
    "fund_growth",
    "fund_smooth",
    "fund_range",
]


@st.cache_data(ttl=6 * 3600, show_spinner="Descargando estados financieros…")
def statements_for(ticker: str):
    return fetch_statements(ticker)


@st.cache_data(ttl=1800)
def prices_for(ticker: str, rng: str):
    return price_history(ticker, rng)


@st.cache_data(ttl=3600, show_spinner=False)
def stock_matches(query: str, etf_name: str):
    """Acciones que corresponden a lo escrito (cacheado: la búsqueda en Yahoo tarda)."""
    return suggest_stocks(query, {"longName": etf_name} if etf_name else None)


def load_stock(ticker: str):
    """Estados de la ACCIÓN. Si se escribe un ETF o un nombre, busca la acción y avisa cuál se está mostrando.
    Devuelve (datos, símbolo mostrado, aviso o None); lanza DataUnavailableError si no hay acción."""
    try:
        return statements_for(ticker), ticker, None
    except NoStatementsError as ex:
        etf_name = str(ex.info.get("longName") or ex.info.get("shortName") or "")
        is_known_instrument = bool(ex.info.get("quoteType"))
        for match in stock_matches(ticker, etf_name):
            if is_known_instrument and match.reason != "etf":
                continue  # un ETF/índice conocido solo se cambia por la acción que realmente sigue
            try:
                data = statements_for(match.symbol)
            except DataUnavailableError:
                continue
            if match.reason == "etf":
                note = f"{ticker} es un ETF ({etf_name}). Estás viendo la acción {match.symbol} ({match.name})."
            else:
                note = f"«{ticker}» no es el símbolo de una acción. Estás viendo {match.symbol} ({match.name})."
            return data, match.symbol, note
        raise


@st.dialog("Detalle de la empresa", width="large")
def detail_dialog(data) -> None:
    render_detail(data)


def _usd(v: float, decimals: int = 2) -> str:
    """Monto en HTML: el signo $ va como entidad para que Markdown no lo lea como fórmula."""
    return f"&#36;{v:,.{decimals}f}"


def _header(ticker: str, info: dict, cap: float | None = None) -> None:
    name = html.escape(str(info.get("longName") or ticker))
    sector = html.escape(str(info.get("sector") or "—"))
    price = info.get("currentPrice") or info.get("regularMarketPrice")
    prev = info.get("previousClose") or info.get("regularMarketPreviousClose")
    cap = cap if cap is not None and cap == cap else info.get("marketCap")
    cap_html = money(cap, 2).replace("$", "&#36;") if cap else "—"
    price_html = ""
    if price:
        change = f"{price / prev - 1:+.2%}" if prev else ""
        arrow, cls = ("▲", "chg-up") if prev and price >= prev else ("▼", "chg-down")
        badge = f'<span class="chg {cls}">{arrow} {change} hoy</span>' if change else ""
        price_html = f'<div style="text-align:right"><div class="fund-price">{_usd(price)}</div>{badge}</div>'
    with st.container(key="fund_header"):
        show(
            f'<div style="display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap">'
            f'<div style="display:flex;gap:14px;align-items:center">'
            f'<div class="fund-logo">{html.escape(ticker[:2])}</div>'
            f'<div><div class="fund-name">{name}</div>'
            f'<div class="fund-sub">{html.escape(ticker)} · {sector}</div></div></div>'
            f'<div class="fund-subcard"><div class="fund-cap"><small>Capitalización</small>'
            f"{cap_html}</div>{price_html}</div></div>"
        )


def _gauge(s: pd.Series, rng: str) -> str:
    """Medidor vertical del rango del precio: máximo arriba, mínimo abajo y un punto en el precio actual."""
    lo, hi, last = float(s.min()), float(s.max()), float(s.iloc[-1])
    pos = 0 if hi == lo else (last - lo) / (hi - lo) * 100
    return (
        f'<div class="gauge-wrap"><div>{html.escape(rng)}<br>{_usd(hi, 1)}</div>'
        f'<div class="gauge"><div class="gauge-fill" style="height:{pos:.0f}%"></div>'
        f'<div class="gauge-dot" style="bottom:{pos:.0f}%"></div></div>'
        f"<div>{_usd(lo, 1)}</div></div>"
    )


@st.fragment
def _price_panel(ticker: str) -> None:
    """Fragmento: cambiar el rango del precio solo re-ejecuta este panel (no los 25 gráficos de abajo)."""
    with st.container(key="fund_price"):
        rng = pills("Rango del precio", list(PRICE_RANGES), "fund_range", "1A", hide_label=True)
        try:
            s = prices_for(ticker, rng)
        except DataUnavailableError:
            st.info("No se pudo cargar el gráfico de precio.")
            return
        chart, gauge = st.columns([14, 1.2])
        chart.plotly_chart(price_chart(s), width="stretch")
        with gauge:
            show(_gauge(s, rng))


def _reset_controls() -> None:
    for key in CONTROL_KEYS:
        st.session_state.pop(key, None)


def _controls() -> dict:
    """Panel de controles de los gráficos (dos filas, como en la referencia)."""
    st.session_state.setdefault("fund_est", True)
    st.session_state.setdefault("fund_sbc", False)
    with st.container(key="fund_controls"):
        r1a, r1b = st.columns([1.1, 2], vertical_alignment="bottom")
        with r1a:
            ctype = pills(
                "Tipo de gráfico",
                CHART_TYPES,
                "fund_type",
                "Negocio",
                "Negocio: resultados y balance. Valuación: múltiplos en el tiempo. KPI: indicadores clave.",
            )
        with r1b, st.container(key="fund_freq_card"):
            f1, f2 = st.columns([1, 1.4])
            with f1:
                freq = pills("Frecuencia", list(FREQ), "fund_freq", "Trimestral", "Trimestral o anual.")
            with f2:
                period = pills("Periodo", list(PERIOD_YEARS), "fund_period", "Máx", "Cuántos años de historia mostrar.")
        r2a, r2b, r2c = st.columns([0.8, 2.4, 0.25], vertical_alignment="bottom")
        with r2a:
            show_est = st.toggle("Estimados", key="fund_est", help="Barras claras con lo que esperan los analistas.")
        with r2b, st.container(key="fund_adj_card"):
            a1, a2 = st.columns([2.4, 1], vertical_alignment="bottom")
            with a1:
                adj = pills(
                    "Ajustado",
                    ADJUSTMENTS,
                    "fund_adj",
                    "Ninguno",
                    "Sin no-op.: quita otros ingresos no operativos de la utilidad. "
                    "Normalizado: usa la utilidad sin partidas inusuales.",
                )
            with a2:
                sbc = st.toggle(
                    "SBC",
                    key="fund_sbc",
                    help="Resta la compensación en acciones del flujo libre, EBITDA, EBIT e ingreso operativo.",
                )
        r2c.button("↺", key="fund_reset", on_click=_reset_controls, help="Restablecer los controles")
        with st.expander("Más ajustes"):
            m1, m2 = st.columns(2)
            with m1:
                growth = pills(
                    "Crecimiento",
                    list(GROWTH_MODES),
                    "fund_growth",
                    "Apagado",
                    "Muestra la variación % en lugar del monto en los gráficos de barras.",
                )
            with m2:
                smooth_n = pills(
                    "Suavizado (media móvil)",
                    list(SMOOTH),
                    "fund_smooth",
                    "Apagado",
                    "Promedia los últimos N periodos para quitar picos.",
                )
    return {
        "type": ctype,
        "freq": FREQ[freq],
        "period": period,
        "est": show_est,
        "adj": adj,
        "sbc": sbc,
        "growth": GROWTH_MODES[growth],
        "smooth": SMOOTH[smooth_n],
    }


def _adjust_for_sbc(m: pd.DataFrame) -> pd.DataFrame:
    out = m.copy()
    for col in ("fcf", "ebitda", "ebit", "operating_income"):
        out[col] = out[col] - out["sbc"]
    return out


def _render_grid(items: list) -> None:
    """Cuadrícula plana de 3 columnas. Cada tarjeta lleva un ícono "?" con la definición de la métrica."""
    available = [(fig, why) for fig, why in items if fig is not None]
    if not available:
        st.info("Esta empresa no reporta estos datos.")
        return
    for row in range(0, len(available), 3):
        for col_idx, (col, (fig, why)) in enumerate(zip(st.columns(3), available[row : row + 3], strict=False)):
            with col.container(key=f"fund_mini_{row}_{col_idx}"):
                show(f'<div class="chart-info-icon" title="{html.escape(why, quote=True)}">?</div>')
                st.plotly_chart(fig, width="stretch")


@st.fragment
def _box(title: str, key: str, options: list[str], state_key: str, default: str, render) -> None:
    """Cuadro con título a la izquierda, interruptor a la derecha y su tabla debajo.
    Fragmento: cambiar el interruptor solo re-ejecuta este cuadro."""
    with st.container(key=key):
        left, right = st.columns([1.2, 1.6], vertical_alignment="center")
        left.markdown(f'<div class="fund-title">{title}</div>', unsafe_allow_html=True)
        with right:
            mode = pills(title, options, state_key, default, hide_label=True)
        render(mode)


def fundamentals_view():
    inject_fundamentals_css()
    st.title("🏢 Fundamentales de la empresa")
    st.caption(f"Estados financieros, márgenes, deuda, valuación y estimados de una acción. {DISCLAIMER}")

    with st.sidebar:
        st.header("Empresa")
        ticker = ticker_input("Símbolo de la acción, p. ej. AAPL, MSFT, NKE.")

    if not ticker or not re.match(config.TICKER_PATTERN, ticker):
        st.info("Escribe el símbolo de una acción en la barra lateral, por ejemplo AAPL.", icon=":material/search:")
        return
    # El gráfico de precio se descarga mientras llegan los estados financieros.
    rng = st.session_state.get("fund_range")
    prefetch((prices_for, ticker, rng if rng in PRICE_RANGES else "1A"))
    try:
        data, ticker, note = load_stock(ticker)
    except DataUnavailableError as ex:
        st.warning(str(ex), icon=":material/info:")
        return
    except Exception:
        log.exception("Fallo inesperado cargando fundamentales de %s", ticker)
        st.error("Ocurrió un error inesperado al descargar los datos. Inténtalo de nuevo.", icon=":material/error:")
        return

    if note:
        st.info(note, icon=":material/swap_horiz:")
    left, right = st.columns([1, 1.1])
    with left:
        _header(ticker, data.info, market_cap(data))
        _box(
            "Fundamentales",
            "fund_box_growth",
            ["Anterior", "Futuro"],
            "fund_growth_view",
            "Anterior",
            lambda mode: growth_box(data, mode, compact=True),
        )
        _box(
            "Valuación",
            "fund_box_val",
            ["Múltiplos", "Expectativas"],
            "fund_val_view",
            "Múltiplos",
            lambda mode: valuation_box(data, mode),
        )
        if st.button("🔍 Ver detalle completo (métricas, estimados, resultados)", width="stretch"):
            detail_dialog(data)
    with right:
        _price_panel(ticker)

    ctl = _controls()
    freq = ctl["freq"]
    m = build_metrics(data, freq)
    if freq == "Q":
        m = m.tail(6)
    m = adjust_net_income(m, ctl["adj"])
    if ctl["sbc"]:
        m = _adjust_for_sbc(m)
    m = smooth(limit_periods(m, freq, ctl["period"]), ctl["smooth"])

    if ctl["type"] == "Negocio":
        est_rev = est_eps = est_ni = None
        if ctl["est"]:
            est = estimates_table(data, freq)
            labels = est["Periodo"] + " (est.)"
            est_rev = pd.DataFrame({"label": labels, "value": est["Ingresos"]})
            if ctl["adj"] == "Ninguno":  # con la utilidad ajustada, el estimado de analistas ya no es comparable
                est_eps = pd.DataFrame({"label": labels, "value": est["EPS"]})
                shares = m["shares"].dropna()
                if len(shares):  # utilidad neta proyectada = EPS estimado x acciones más recientes
                    est_ni = pd.DataFrame({"label": labels, "value": est["EPS"] * float(shares.iloc[-1])})
        note = "Las barras claras después de la línea punteada son proyecciones de analistas."
        if ctl["est"] and ctl["adj"] != "Ninguno":
            note += " Con un ajuste activo no se proyectan EPS ni utilidad neta."
        st.caption(
            "Los trimestres son los del calendario (T1 = ene-mar). "
            + note
            + " La utilidad neta proyectada es el EPS estimado por las acciones actuales."
        )
        _render_grid(business_specs(m, freq, est_rev, est_eps, est_ni, ctl["growth"]))
    elif ctl["type"] == "Valuación":
        try:
            vh = valuation_history(m, freq, prices_for(ticker, "10A"))
        except DataUnavailableError:
            st.info("No se pudo cargar el precio histórico para calcular los múltiplos.")
        else:
            st.caption(
                "Cada punto usa el precio de cierre del periodo y las cifras de los 12 meses reportados hasta "
                "entonces. Con trimestres solo hay 2-3 puntos; usa Anual para ver más historia."
            )
            _render_grid(valuation_specs(vh, freq))
    else:
        st.caption(
            "No hay KPIs propios de cada empresa (por ejemplo, ventas por producto): estos son "
            "indicadores financieros comunes calculados con sus estados."
        )
        _render_grid(kpi_specs(m, freq))

    st.caption(
        "Los datos pueden tener retraso o diferir de los reportes oficiales. "
        "ROE, ROA y ROIC se anualizan a partir del periodo. No es asesoría financiera."
    )
