"""¿A dónde se mueve el dinero? Acciones, bonos, materias primas, cripto y efectivo."""

import html
import logging

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from quant import flows
from quant.errors import DataUnavailableError
from ui.constants import DISCLAIMER
from ui.htmltable import show, table_html
from ui.theme import inject_flow_css
from ui.widgets import pills

log = logging.getLogger(__name__)
HORIZON_LABELS = ["1D", "1S", "1M", "3M", "6M", "YTD", "1A"]
CLASS_COLORS = {
    "Acciones": "#60A5FA",
    "Bonos": "#A78BFA",
    "Materias primas": "#FBBF24",
    "Cripto": "#FB923C",
    "Efectivo y dólar": "#34D399",
    "Sectores": "#22D3EE",
}
CLASS_ICONS = {"Acciones": "📈", "Bonos": "🏛️", "Materias primas": "🥇", "Cripto": "₿", "Efectivo y dólar": "💵"}
VERDICT_BADGE = {
    "Entra": ("b-g1", "▲ Entra"),
    "Sale": ("b-r", "▼ Sale"),
    "Mixto": ("b-y", "◆ Mixto"),
    "Sin datos": ("b-na", "Sin datos"),
}
HORIZON_WORDS = {
    "1D": "hoy",
    "1S": "en la última semana",
    "1M": "en el último mes",
    "3M": "en los últimos 3 meses",
    "6M": "en los últimos 6 meses",
    "YTD": "en lo que va del año",
    "1A": "en el último año",
}


# 10 minutos en memoria + 20 en disco: como máximo 30 minutos de antigüedad, igual que antes.
@st.cache_data(ttl=600, show_spinner="Descargando precios de acciones, bonos, materias primas y cripto…")
def market_data():
    prices = flows.fetch_prices_saved()
    return prices, flows.flow_table(prices), flows.class_index(prices, days=365), flows.class_index(prices, days=None)


def _pct(v: float, decimals: int = 1) -> str:
    return "—" if v != v else f"{v * 100:+.{decimals}f}%"


def _ret_class(v: float) -> str:
    """Color de la celda según el rendimiento: ≥5% verde, ≥1% lima, ≥0% amarillo, ≥-2% naranja, peor rojo."""
    if v != v:
        return "b-na"
    return "b-g1" if v >= 0.05 else "b-g2" if v >= 0.01 else "b-y" if v >= 0 else "b-o" if v >= -0.02 else "b-r"


def _ret_cell(v: float) -> str:
    if v != v:
        return '<span class="b-na">—</span>'
    return f'<span class="badge {_ret_class(v)}">{_pct(v)}</span>'


def _cmf_label(v: float) -> str:
    if v != v:
        return "sin datos"
    return "compra" if v >= flows.CMF_BUY else "venta" if v <= flows.CMF_SELL else "neutral"


# ───────────────────────── bloques ─────────────────────────
def _class_cards(summary: pd.DataFrame, horizon: str) -> None:
    cols = st.columns(len(summary))
    for col, (cls, row) in zip(cols, summary.iterrows(), strict=True):
        css, text = VERDICT_BADGE[row["Veredicto"]]
        with col:
            show(
                f'<div class="flow-card" style="border-top:3px solid {CLASS_COLORS[cls]}">'
                f'<div class="flow-name">{CLASS_ICONS[cls]} {html.escape(cls)}</div>'
                f'<div class="flow-ret">{_pct(row["Rendimiento"])}</div>'
                f'<div class="flow-sub">presión de {_cmf_label(row["CMF"])} ({row["CMF"]:+.2f})</div>'
                f'<span class="badge {css}">{text}</span>'
                f'<div class="flow-leader">Líder: {html.escape(str(row["Líder"]))}</div></div>'
            )


def _reading(summary: pd.DataFrame, signals: pd.DataFrame, horizon: str) -> None:
    """Resumen en una frase de hacia dónde se mueve el dinero."""
    ranked = summary.sort_values("Rendimiento", ascending=False)
    inflow = [c for c, r in ranked.iterrows() if r["Veredicto"] == "Entra"]
    outflow = [c for c, r in ranked.iterrows() if r["Veredicto"] == "Sale"]
    top, bottom = ranked.index[0], ranked.index[-1]
    when = HORIZON_WORDS[horizon]
    best_ret, worst_ret = _pct(ranked.iloc[0]["Rendimiento"]), _pct(ranked.iloc[-1]["Rendimiento"])
    text = f"**{when.capitalize()}**, la clase que más subió es **{top}** ({best_ret}) y la que "
    text += f"peor lo hizo es **{bottom}** ({worst_ret})."
    if inflow:
        text += f" Con presión de compra: **{', '.join(inflow)}**."
    if outflow:
        text += f" Con presión de venta: **{', '.join(outflow)}**."
    if not signals.empty:
        risk = signals[signals["Señal"] == "Apetito de riesgo"]
        if not risk.empty:
            on = risk.iloc[0]["Diferencia"] > 0
            text += (
                " El mercado muestra **apetito de riesgo** (las acciones superan a los bonos)."
                if on
                else " El mercado muestra **cautela** (los bonos superan a las acciones)."
            )
    st.info(text, icon=":material/swap_horiz:")


def _ranking_tab(table: pd.DataFrame, horizon: str) -> None:
    data = table[table["Clase"] != "Sectores"].sort_values(horizon)
    fig = go.Figure(
        go.Bar(
            x=data[horizon] * 100,
            y=data["Activo"],
            orientation="h",
            marker=dict(color=[CLASS_COLORS[c] for c in data["Clase"]]),
            text=[_pct(v) for v in data[horizon]],
            textposition="outside",
            customdata=data["Clase"],
            hovertemplate="%{y}<br>%{x:+.1f}%<br>%{customdata}<extra></extra>",
        )
    )
    fig.update_layout(
        height=max(420, 22 * len(data) + 60),
        margin=dict(t=10, b=10, l=10, r=40),
        showlegend=False,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#999", size=12),
        xaxis=dict(ticksuffix="%", gridcolor="#333", zeroline=True, zerolinecolor="#555"),
        yaxis=dict(automargin=True),
    )
    st.plotly_chart(fig, width="stretch")
    legend = " · ".join(f'<span style="color:{c}">■</span> {k}' for k, c in CLASS_COLORS.items() if k != "Sectores")
    show(f'<div class="fund-note">{legend}</div>')


def _heatmap_tab(table: pd.DataFrame) -> None:
    cols = flows.HORIZONS.keys()
    headers = [*cols, "YTD"]
    for cls in flows.CLASSES:
        part = table[table["Clase"] == cls]
        if part.empty:
            continue
        st.markdown(f"**{CLASS_ICONS[cls]} {cls}**")
        rows = [(r["Activo"], [_ret_cell(r[h]) for h in headers]) for _, r in part.iterrows()]
        show(table_html(headers, rows, "label-bold"))
    st.caption("Verde = sube, rojo = baja. Cada columna es el rendimiento en ese plazo.")


def _pressure_tab(table: pd.DataFrame) -> None:
    data = table[table["Clase"] != "Sectores"].sort_values("CMF")
    fig = go.Figure(
        go.Bar(
            x=data["CMF"],
            y=data["Activo"],
            orientation="h",
            marker=dict(
                color=[
                    "#4ADE80" if v >= flows.CMF_BUY else "#F87171" if v <= flows.CMF_SELL else "#666"
                    for v in data["CMF"]
                ]
            ),
            text=[f"{v:+.2f}" for v in data["CMF"]],
            textposition="outside",
            hovertemplate="%{y}<br>CMF %{x:+.2f}<extra></extra>",
        )
    )
    fig.update_layout(
        height=max(420, 22 * len(data) + 60),
        margin=dict(t=10, b=10, l=10, r=40),
        showlegend=False,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#999", size=12),
        xaxis=dict(range=[-1, 1], gridcolor="#333", zeroline=True, zerolinecolor="#555"),
        yaxis=dict(automargin=True),
    )
    st.plotly_chart(fig, width="stretch")
    with st.expander("¿Qué es la presión de compra (CMF) y el volumen relativo?"):
        st.markdown(
            "- **CMF (Chaikin Money Flow, 20 días)**: va de −1 a +1. Mira dónde cierra el precio dentro del rango del "
            "día y lo pondera por el volumen. **Verde (≥ +0.05)** = los cierres están cerca del máximo con volumen, "
            "es decir, hay compradores. **Rojo (≤ −0.05)** = cierran cerca del mínimo, hay vendedores.\n"
            "- **Volumen relativo**: el volumen de los últimos 5 días entre el normal de los 50 días anteriores. "
            "Sobre 1.5 = actividad inusual; bajo 0.7 = poco interés.\n"
            "- Son **señales de precio y volumen**, no flujos reales de fondos: esos no se publican gratis."
        )
    vol = table[table["Clase"] != "Sectores"][["Activo", "Vol. relativo"]].sort_values("Vol. relativo", ascending=False)
    unusual = vol[vol["Vol. relativo"] >= 1.3]
    if len(unusual):
        names = ", ".join(f"{r.Activo} ({r._2:.1f}×)" for r in unusual.itertuples())
        st.info(f"**Actividad inusual** (volumen ≥ 1.3× lo normal): {names}.", icon=":material/bolt:")


@st.fragment
def _rotation_tab(prices: dict, index: pd.DataFrame) -> None:
    """Fragmento: cambiar el periodo o los activos solo re-ejecuta esta pestaña."""
    span = pills("Periodo", ["3M", "6M", "1A"], "flow_span", "6M", hide_label=True)
    days = {"3M": 91, "6M": 182, "1A": 365}[span]
    cut = index.index[-1] - pd.Timedelta(days=days)
    idx = index[index.index >= cut]
    extra = st.multiselect(
        "Agregar activos al gráfico",
        [a.ticker for a in flows.CATALOG if a.group != "Sectores"],
        key="flow_extra",
        format_func=lambda t: f"{flows.NAMES[t]} ({t})",
    )
    fig = go.Figure()
    for cls in idx.columns:
        s = idx[cls].dropna()
        fig.add_trace(
            go.Scatter(
                x=s.index, y=s / s.iloc[0] * 100, name=cls, mode="lines", line=dict(color=CLASS_COLORS[cls], width=3)
            )
        )
    for t in extra:
        c = prices[t]["Close"].dropna()
        c = c[c.index >= cut]
        fig.add_trace(
            go.Scatter(
                x=c.index, y=c / c.iloc[0] * 100, name=flows.NAMES[t], mode="lines", line=dict(width=1.5, dash="dot")
            )
        )
    fig.add_hline(y=100, line_dash="dash", line_color="#555")
    fig.update_layout(
        height=430,
        margin=dict(t=10, b=10, l=10, r=10),
        hovermode="x unified",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#999", size=12),
        legend=dict(orientation="h", y=-0.15),
        yaxis=dict(gridcolor="#333", side="right"),
        xaxis=dict(gridcolor="#222"),
    )
    st.plotly_chart(fig, width="stretch")
    st.caption(
        "Todas las líneas empiezan en 100 al inicio del periodo. Cada clase es el promedio simple de sus "
        "activos; la línea que sube más rápido es hacia donde ha ido el dinero."
    )


def _sectors_tab(table: pd.DataFrame, horizon: str) -> None:
    data = table[table["Clase"] == "Sectores"].sort_values(horizon)
    fig = go.Figure(
        go.Bar(
            x=data[horizon] * 100,
            y=data["Activo"],
            orientation="h",
            marker=dict(color=["#4ADE80" if v >= 0 else "#F87171" for v in data[horizon]]),
            text=[_pct(v) for v in data[horizon]],
            textposition="outside",
            hovertemplate="%{y}<br>%{x:+.1f}%<extra></extra>",
        )
    )
    fig.update_layout(
        height=420,
        margin=dict(t=10, b=10, l=10, r=40),
        showlegend=False,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#999", size=12),
        xaxis=dict(ticksuffix="%", gridcolor="#333", zeroline=True, zerolinecolor="#555"),
        yaxis=dict(automargin=True),
    )
    st.plotly_chart(fig, width="stretch")
    best, worst = data.iloc[-1], data.iloc[0]
    st.caption(
        f"Dentro de las acciones de EE. UU., el sector con más impulso es **{best['Activo']}** "
        f"({_pct(best[horizon])}) y el más débil **{worst['Activo']}** ({_pct(worst[horizon])}). "
        "Que el dinero rote entre sectores (de tecnología a energía, por ejemplo) suele cambiar el ánimo del mercado."
    )


def _signals_tab(signals: pd.DataFrame, horizon: str) -> None:
    st.caption(
        f"Cada señal compara dos activos {HORIZON_WORDS[horizon]}: un número positivo significa que el primero "
        "le ganó al segundo."
    )
    for _, r in signals.iterrows():
        with st.container(border=True):
            c1, c2 = st.columns([3, 1], vertical_alignment="center")
            c1.markdown(f"**{r['Señal']}** · {r['Comparación']}")
            c1.caption(r["Lectura"])
            c2.markdown(
                f"{_ret_cell(r['Diferencia'])}  \n<small>Gana: {html.escape(str(r['Gana']))}</small>",
                unsafe_allow_html=True,
            )


# ───────────────────────── proyección ─────────────────────────
@st.cache_data(ttl=3600, show_spinner="Midiendo qué tan confiable ha sido el rango…")
def _coverage(index_full: pd.DataFrame, horizon: int) -> dict[str, float]:
    return flows.range_coverage(index_full, horizon)


def _direction(proj: pd.DataFrame) -> pd.Series:
    """Hacia dónde apunta cada clase: promedio de los dos escenarios (tendencia histórica y ritmo de 3 meses)."""
    return ((proj["Tendencia histórica"] + proj["Ritmo reciente"]) / 2).sort_values()


def _direction_chart(direction: pd.Series) -> go.Figure:
    colors = ["#4ADE80" if v >= 0 else "#F87171" for v in direction]
    fig = go.Figure(
        go.Bar(
            y=[f"{CLASS_ICONS[c]} {c}" for c in direction.index],
            x=direction * 100,
            orientation="h",
            marker_color=colors,
            text=[f"{v * 100:+.1f}%" for v in direction],
            textposition="outside",
            hovertemplate="%{y}: %{x:+.1f}%<extra></extra>",
        )
    )
    fig.add_vline(x=0, line_color="#666")
    fig.update_layout(
        height=320,
        margin=dict(t=10, b=10, l=10, r=40),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#999", size=13),
        xaxis=dict(ticksuffix="%", gridcolor="#333", zeroline=False),
        yaxis=dict(automargin=True),
    )
    return fig


def _cone_chart(index_full: pd.DataFrame, cls: str, horizon: int) -> go.Figure:
    series = index_full[cls].dropna()
    hist = series[series.index > series.index[-1] - pd.Timedelta(days=180)]
    steps = sorted({int(round(horizon * k / 6)) for k in range(1, 7)})
    cone = flows.projection_cone(series, tuple(steps))
    last_date, last = series.index[-1], float(series.iloc[-1])
    xs = [last_date] + [last_date + pd.Timedelta(days=int(d)) for d in cone.index]

    def band(col: str) -> list[float]:
        return [last] + list(cone[col])

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=hist.index,
            y=hist.values,
            name="Histórico (6 meses)",
            mode="lines",
            line=dict(color=CLASS_COLORS[cls], width=3),
        )
    )
    for lo, hi, alpha, name in (
        ("Bajo 2σ", "Alto 2σ", 0.10, "Rango 95% (±2σ)"),
        ("Bajo 1σ", "Alto 1σ", 0.22, "Rango 68% (±1σ)"),
    ):
        fig.add_trace(
            go.Scatter(x=xs, y=band(hi), mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip")
        )
        fig.add_trace(
            go.Scatter(
                x=xs,
                y=band(lo),
                mode="lines",
                line=dict(width=0),
                fill="tonexty",
                name=name,
                fillcolor=f"rgba(255,255,255,{alpha})",
                hovertemplate="%{y:,.1f}<extra></extra>",
            )
        )
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=band("Tendencia histórica"),
            name="Si crece a su ritmo histórico",
            mode="lines",
            line=dict(color="#FFFFFF", width=2, dash="dot"),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=band("Mismo ritmo"),
            name="Si sigue el ritmo de los últimos 3 meses",
            mode="lines",
            line=dict(color="#FBBF24", width=2, dash="dash"),
        )
    )
    fig.update_layout(
        height=400,
        margin=dict(t=10, b=10, l=10, r=10),
        hovermode="x unified",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#999", size=12),
        legend=dict(orientation="h", y=-0.2),
        yaxis=dict(gridcolor="#333", side="right"),
        xaxis=dict(gridcolor="#222"),
    )
    return fig


def _reliability(index_full: pd.DataFrame, horizon: int) -> None:
    cov = _coverage(index_full, horizon)
    st.markdown("#### ¿Qué tan confiable es esta proyección?")
    if cov["n"] < 30:
        st.caption("No hay historia suficiente para medirlo.")
        return
    c1, c2, c3 = st.columns(3)
    c1.metric(
        "Rango 68% (±1σ)",
        f"{cov['dentro_1'] * 100:.0f}% acertó",
        help="Con el rango proyectado cada mes durante ~10 años, el valor real cayó dentro de la banda interna "
        "esta proporción de las veces. Lo esperado es 68%.",
    )
    c2.metric(
        "Rango 95% (±2σ)",
        f"{cov['dentro_2'] * 100:.0f}% acertó",
        help="Lo mismo con la banda externa. Lo esperado es 95%.",
    )
    c3.metric(
        "Proyecciones probadas", f"{cov['n']:,}", help="Una por clase y por mes, con la información de ese momento."
    )


@st.fragment
def _projection_tab(index_full: pd.DataFrame) -> None:
    """Fragmento: cambiar el horizonte o la clase solo re-ejecuta esta pestaña."""
    horizon = int(pills("Horizonte (días)", ["30", "60", "90"], "flow_proj_h", "60", "Días hacia adelante."))
    proj = flows.projection_table(index_full, horizon)
    if proj.empty:
        st.info("No hay historia suficiente para proyectar.")
        return
    d = _direction(proj)
    ins = [c for c, v in d.items() if v > 0.01][::-1]
    outs = [c for c, v in d.items() if v < -0.01]
    text = (
        f"A {horizon} días, la proyección apunta a que el dinero se dirige hacia **{', '.join(ins)}**"
        if ins
        else (f"A {horizon} días, la proyección no ve ninguna clase con un avance claro")
    )
    text += f" y se aleja de **{', '.join(outs)}**." if outs else "."
    st.info(text, icon=":material/explore:")
    st.markdown(f"#### Hacia dónde apunta el dinero a {horizon} días")
    st.plotly_chart(_direction_chart(d), width="stretch")
    st.caption(
        "Cada barra es el cambio proyectado frente a hoy: el promedio de dos escenarios (que la clase crezca a "
        "su ritmo histórico de 10 años y que siga el ritmo de los últimos 3 meses). Verde = hacia donde "
        "apunta; rojo = de donde se aleja. Es una hipótesis, no una predicción."
    )

    st.markdown("#### Evolución proyectada de una clase")
    c1, c2 = st.columns([2, 3], vertical_alignment="bottom")
    cls = c1.selectbox("Clase", list(index_full.columns), key="flow_proj_class")
    st.plotly_chart(_cone_chart(index_full, cls, horizon), width="stretch")
    _reliability(index_full, horizon)

    with st.expander("¿Cómo se calcula la proyección?"):
        st.markdown(
            "- **Rango probable**: usa cuánto se ha movido la clase en los últimos 6 meses (volatilidad) para estimar "
            "hasta dónde podría llegar en N días. La banda de ±1σ cubre ~68% de los casos y la de ±2σ ~95%. Parte de "
            "hoy **sin suponer que suba ni que baje**.\n"
            "- **Tendencia histórica**: crecimiento anual compuesto de la clase en toda la historia (hasta 10 años), "
            "llevado al horizonte elegido. La cripto tuvo un crecimiento muy alto en ese periodo, por eso su cifra "
            "es grande.\n"
            "- **Ritmo de los últimos 3 meses**: lo que pasaría si el rendimiento reciente se mantuviera igual.\n"
            "- Cada clase es el **promedio simple** de sus activos representativos (ver el desplegable de la página)."
        )


# ───────────────────────── página ─────────────────────────
def flows_view():
    inject_flow_css()
    st.title("💸 ¿A dónde se mueve el dinero?")
    st.caption(
        "Compara acciones, bonos, materias primas (oro, plata, cobre, petróleo…), cripto y efectivo para ver "
        f"hacia dónde va el capital. {DISCLAIMER}"
    )
    horizon = pills("Plazo", HORIZON_LABELS, "flow_horizon", "1M", "Plazo sobre el que se miden los rendimientos.")
    st.markdown(
        "- **Corto (1D, 1S):** para ver qué se mueve ahora mismo, por ejemplo noticias o un golpe del mercado. "
        "Cambian mucho de un día a otro.\n"
        "- **Medio (1M, 3M):** para ver quién tiene el impulso actual. Es lo más útil para ver "
        "“a dónde se ha movido el dinero”.\n"
        "- **Largo (6M, YTD, 1A):** para ver la tendencia de fondo, menos sensible a ruido."
    )

    try:
        prices, table, index, index_full = market_data()
    except DataUnavailableError as ex:
        st.warning(str(ex), icon=":material/info:")
        return
    except Exception:
        log.exception("Fallo inesperado cargando los flujos")
        st.error("Ocurrió un error inesperado al descargar el mercado. Inténtalo de nuevo.", icon=":material/error:")
        return

    summary = flows.class_summary(table, horizon)
    signals = flows.risk_signals(table, horizon)
    _class_cards(summary, horizon)
    _reading(summary, signals, horizon)

    t1, t2, t3, t4, t5, t6, t7 = st.tabs(
        [
            "🏆 Ranking",
            "🌡️ Mapa de calor",
            "🧲 Presión de compra",
            "🔄 Rotación",
            "🏭 Sectores",
            "⚖️ Señales de riesgo",
            "🔮 Proyección",
        ]
    )
    with t1:
        _ranking_tab(table, horizon)
    with t2:
        _heatmap_tab(table)
    with t3:
        _pressure_tab(table)
    with t4:
        _rotation_tab(prices, index)
    with t5:
        _sectors_tab(table, horizon)
    with t6:
        _signals_tab(signals, horizon)
    with t7:
        _projection_tab(index_full)

    with st.expander("¿Cómo se mide esto y qué limitaciones tiene?"):
        st.markdown(
            "- Cada clase se representa con fondos cotizados (ETF) o criptomonedas: acciones (S&P 500, Nasdaq, "
            "empresas pequeñas, mercados desarrollados y emergentes), bonos (Tesoro a distintos plazos, corporativos), "
            "materias primas (oro, plata, cobre, platino, petróleo, gas, agrícolas), cripto (Bitcoin, Ethereum, "
            "Solana, XRP) y efectivo (letras del Tesoro y dólar).\n"
            "- **No son flujos reales de dinero** (cuánto entra y sale de cada fondo): eso solo lo publican servicios "
            "de pago. Aquí se usa el **rendimiento** y la **presión de compra o venta** que dejan el precio "
            "y el volumen.\n"
            "- El veredicto **Entra / Mixto / Sale** combina ambos: sube con compradores = Entra; baja con "
            "vendedores = Sale.\n"
            "- Los datos pueden tener retraso, y la cripto opera los 7 días de la semana "
            "mientras que los demás mercados cierran los fines de semana."
        )
