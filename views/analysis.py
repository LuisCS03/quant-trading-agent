import logging
import re

import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from quant import config
from quant.data import all_time_high, load_prices
from quant.errors import DataUnavailableError
from quant.technicals import compute_technicals, snapshot
from ui.constants import C_ALT, C_NEG, C_POS, C_PRICE, C_VIOLET, DISCLAIMER
from ui.prefetch import prefetch
from ui.widgets import ticker_input
from views.options import options_for, options_section

log = logging.getLogger(__name__)
TREND_ICON = {"Alcista": "🟢", "Mixta": "🟡", "Bajista": "🔴", "Sin datos": "⚪"}
MOMENTUM_ICON = {"Sobrecompra": "🔴", "Neutral": "🟡", "Sobreventa": "🟢", "Sin datos": "⚪"}
VALUATION_ICON = {"Barata": "🟢", "Neutral": "🟡", "Cara": "🔴", "Sin ganancias": "⚪", "Sin dato": "⚪"}


@st.cache_data(ttl=6 * 3600, show_spinner="Descargando precios…")
def prices_for(ticker: str, period: str):
    return load_prices(ticker, period)


@st.cache_data(ttl=24 * 3600)
def ath_for(ticker: str) -> float:
    """Máximo histórico (toda la historia); NaN si no se pudo obtener."""
    try:
        return all_time_high(ticker)
    except DataUnavailableError:
        return float("nan")


@st.cache_data(ttl=6 * 3600)
def valuation_one(ticker: str):
    from quant.valuation import fetch_valuation

    return fetch_valuation([ticker]).iloc[0]


def _sidebar() -> tuple[str, str]:
    with st.sidebar:
        st.header("Parámetros")
        ticker = ticker_input()
        st.session_state.setdefault("period", "5y")  # inicial vía session_state
        period = st.selectbox("Periodo", ["2y", "5y", "10y"], key="period", help="Años de historial a analizar.")
    return ticker, period


def _fmt(value: float, fmt: str) -> str:
    return "—" if value != value else format(value, fmt)


def _chart(df):
    t = compute_technicals(df)
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.72, 0.28],
        vertical_spacing=0.06,
        subplot_titles=("Precio y medias móviles", "RSI (14)"),
    )
    fig.add_trace(go.Scatter(x=t.index, y=t["Close"], name="Precio", line=dict(color=C_PRICE)), 1, 1)
    fig.add_trace(go.Scatter(x=t.index, y=t["sma50"], name="Media 50d", line=dict(color=C_ALT, width=1.5)), 1, 1)
    fig.add_trace(go.Scatter(x=t.index, y=t["sma200"], name="Media 200d", line=dict(color=C_VIOLET, width=1.5)), 1, 1)
    fig.add_trace(go.Scatter(x=t.index, y=t["rsi"], name="RSI", line=dict(color=C_POS), showlegend=False), 2, 1)
    fig.add_hline(y=70, line_dash="dot", line_color=C_NEG, row=2, col=1)
    fig.add_hline(y=30, line_dash="dot", line_color=C_POS, row=2, col=1)
    fig.update_layout(
        height=560,
        margin=dict(t=50, b=10, l=10, r=10),
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.06, x=0),
    )
    fig.update_yaxes(tickprefix="$", row=1, col=1)
    fig.update_yaxes(range=[0, 100], row=2, col=1)
    return fig


def _quick_read(s, val) -> None:
    st.subheader("Lectura rápida")
    c1, c2, c3 = st.columns(3)
    with c1.container(border=True):
        st.markdown(f"**Tendencia**  \n### {TREND_ICON[s.trend]} {s.trend}")
        st.caption(
            "Precio y media de 50 días frente a la media de 200 días. "
            "Alcista = ambos por encima; bajista = ambos por debajo."
        )
    with c2.container(border=True):
        st.markdown(f"**Momentum (RSI)**  \n### {MOMENTUM_ICON[s.momentum]} {s.momentum}")
        st.caption(
            f"RSI {_fmt(s.rsi, '.0f')}. Sobrecompra (≥70): subió muy rápido y puede corregir. "
            "Sobreventa (≤30): bajó muy rápido y puede rebotar."
        )
    with c3.container(border=True):
        label = val["Valoración"]
        st.markdown(f"**Valoración (P/E)**  \n### {VALUATION_ICON[label]} {label}")
        st.caption(
            f"P/E {_fmt(val['PER'], '.1f')} · P/E futuro {_fmt(val['PER futuro'], '.1f')} · "
            f"P/B {_fmt(val['P/B'], '.2f')}. Barata < {config.PE_CHEAP:g}, cara > {config.PE_EXPENSIVE:g}. "
            "Sin dato si la empresa no reporta ganancias o es muy reciente."
        )


def analysis_view():
    st.title("📈 Análisis de activo")
    st.caption(f"Ficha con indicadores técnicos, valuación y opciones. {DISCLAIMER}")
    ticker, period = _sidebar()

    if not ticker:
        st.info("Escribe un ticker en la barra lateral para comenzar.", icon=":material/search:")
        return
    if not re.match(config.TICKER_PATTERN, ticker):
        st.warning("Símbolo inválido. Usa letras y números, por ejemplo AAPL, MSFT o NKE.", icon=":material/error:")
        return

    # Precios, valuación, máximo histórico y opciones se descargan a la vez (antes, una tras otra).
    prefetch((prices_for, ticker, period), (valuation_one, ticker), (ath_for, ticker), (options_for, ticker))
    try:
        df = prices_for(ticker, period)
        val = valuation_one(ticker)
    except (DataUnavailableError, ValueError) as ex:
        st.error(f"No se pudo analizar **{ticker}**: {ex}", icon=":material/error:")
        return
    except Exception:
        log.exception("Fallo inesperado analizando %s", ticker)
        st.error(f"Ocurrió un error inesperado al analizar **{ticker}**. Inténtalo de nuevo.", icon=":material/error:")
        return

    s = snapshot(df)
    ath = ath_for(ticker)
    from_ath = 1 - s.price / max(ath, s.price) if ath == ath else float("nan")
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric(ticker, f"\\${s.price:,.2f}", f"{s.change_1d:+.2%} hoy")
    # Los "$" se escapan: dos signos de dólar en un texto de Streamlit se leen como fórmula matemática.
    m2.metric(
        "Rango 52 semanas",
        f"\\${s.low_52w:,.0f} – \\${s.high_52w:,.0f}",
        help="Mínimo y máximo de los últimos 12 meses.",
    )
    m3.metric(
        "Lejos del máx. 52 semanas",
        f"-{s.from_high_52w:.1%}",
        help="Caída desde el máximo del último año.",
        delta_color="off",
    )
    m4.metric(
        "Lejos del máx. histórico",
        "—" if from_ath != from_ath else f"-{from_ath:.1%}",
        help="Caída desde el precio más alto de toda su historia"
        + ("." if ath != ath else f" (máximo: \\${ath:,.2f})."),
        delta_color="off",
    )
    m5.metric(
        "Volatilidad (30 días)",
        _fmt(s.vol30, ".0%"),
        help="Cuánto se mueve el precio, anualizado. Más alto = más riesgo; el S&P 500 suele estar entre 12% y 20%.",
    )

    _quick_read(s, val)

    n1, n2, n3, n4 = st.columns(4)
    n1.metric("Media 50 días", f"${_fmt(s.sma50, ',.2f')}")
    n2.metric("Media 200 días", f"${_fmt(s.sma200, ',.2f')}")
    n3.metric(
        "Volumen vs. promedio",
        _fmt(s.volume_ratio, ".1f") + "×",
        help="Volumen de hoy dividido entre el promedio de 50 días. Mucho más de 1× = actividad inusual.",
    )
    target = val["Precio objetivo"]
    n4.metric(
        "Precio objetivo",
        "—" if target != target else f"\\${target:,.2f}",
        None if target != target else f"{target / s.price - 1:+.1%} vs. precio actual",
        help="Precio promedio que estiman los analistas a 12 meses. Es una opinión, no una garantía.",
    )

    st.plotly_chart(_chart(df), width="stretch")
    st.caption(
        "Las lecturas son reglas prácticas ampliamente usadas, no predicciones. "
        "Los datos pueden tener retraso. No es asesoría financiera."
    )

    options_section(ticker)
