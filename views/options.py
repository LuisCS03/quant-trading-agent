import logging

import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from quant import config
from ui.constants import C_ALT, C_NEG, C_POS, C_PRICE, C_VIOLET

log = logging.getLogger(__name__)
RANGES = {"±5%": 0.05, "±8%": 0.08, "±15%": 0.15}
BIAS_ICON = {"Optimista": "🟢", "Neutral": "🟡", "Defensivo": "🔴", "Sin datos": "⚪"}


@st.cache_data(ttl=900, show_spinner="Descargando opciones…")
def options_for(ticker: str):
    """Cadena completa. Si las fuentes fallan se lanza una excepción, que Streamlit no guarda en caché:
    así un fallo pasajero no se queda 15 minutos como "no tiene opciones"."""
    from quant.options import load_options

    return load_options(ticker)


def _sentiment(pc_oi: float) -> str:
    if pc_oi > config.PC_DEFENSIVO:
        return "Bajista"
    return "Alcista" if pc_oi < config.PC_OPTIMISTA else "Neutral"


def _kpis(d: dict) -> None:
    k1, k2, k3, k4 = st.columns(4)
    k1.metric(
        "Put/Call (interés abierto)",
        f"{d['pc_oi']:.2f}",
        help=f"Puts divididas entre calls. Más de {config.PC_DEFENSIVO:g} = más cobertura/pesimismo; "
        f"menos de {config.PC_OPTIMISTA:g} = optimismo.",
    )
    k2.metric("Put/Call (volumen hoy)", f"{d['pc_vol']:.2f}", help="Igual, pero con las operaciones de hoy.")
    k3.metric(
        "Max pain",
        f"${d['max_pain']:,.0f}",
        help="Precio donde los compradores de opciones pierden más al vencimiento. "
        "Algunos creen que el precio tiende a acercarse a él.",
    )
    k4.metric(
        "Gamma neta (est.)",
        f"{d['total_gex'] / 1e6:,.0f} M$",
        help="Estimación de la exposición gamma de los creadores de mercado, asumiendo que están largos en "
        "calls y cortos en puts. Positiva = tienden a frenar los movimientos; negativa = los amplifican.",
    )
    r1, r2, r3 = st.columns(3)
    r1.metric("🧭 Sentimiento", _sentiment(d["pc_oi"]), delta_color="off")
    r2.metric(
        "🔼 Muro de calls (resistencia)",
        f"${d['call_wall']:,.0f}",
        help="Strike con más calls abiertas: suele actuar como techo probable.",
    )
    r3.metric(
        "🔽 Muro de puts (soporte)",
        f"${d['put_wall']:,.0f}",
        help="Strike con más puts abiertas: suele actuar como piso probable.",
    )


def _strike_chart(d: dict, pct: float):
    spot = d["spot"]
    lo, hi = spot * (1 - pct), spot * (1 + pct)
    mask = (d["strikes"] >= lo) & (d["strikes"] <= hi)
    s = d["strikes"][mask]
    if len(s) == 0:
        return None
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.65, 0.35],
        vertical_spacing=0.12,
        subplot_titles=("Interés abierto por strike", "Gamma estimada por strike"),
    )
    fig.add_trace(
        go.Bar(
            x=s, y=d["call_oi"][mask], name="Calls", marker_color=C_POS, hovertemplate="%{y:,.0f}<extra>Calls</extra>"
        ),
        1,
        1,
    )
    fig.add_trace(
        go.Bar(
            x=s,
            y=-d["put_oi"][mask],
            name="Puts",
            marker_color=C_NEG,
            customdata=d["put_oi"][mask],
            hovertemplate="%{customdata:,.0f}<extra>Puts</extra>",
        ),
        1,
        1,
    )
    fig.add_trace(
        go.Bar(
            x=s,
            y=d["gex"][mask],
            name="Gamma",
            marker_color=C_VIOLET,
            showlegend=False,
            hovertemplate="%{y:,.0f}<extra>Gamma</extra>",
        ),
        2,
        1,
    )
    # Líneas verticales sin texto; la identificación va en la leyenda (no se pisan ni tapan los títulos).
    for x, label, color, dash in [
        (spot, f"Precio ${spot:,.2f}", C_PRICE, "dash"),
        (d["max_pain"], f"Max pain ${d['max_pain']:,.0f}", C_ALT, "dot"),
    ]:
        fig.add_vline(x=x, line_dash=dash, line_color=color, line_width=2)
        fig.add_trace(
            go.Scatter(
                x=[None],
                y=[None],
                mode="lines",
                name=label,
                line=dict(color=color, dash=dash, width=2),
                hoverinfo="skip",
            ),
            1,
            1,
        )
    fig.update_layout(
        height=600,
        barmode="relative",
        margin=dict(t=80, b=40, l=10, r=10),
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.08, x=0),
        yaxis_title="Contratos abiertos (puts hacia abajo)",
        yaxis2_title="Gamma (est.)",
    )
    fig.update_xaxes(range=[lo, hi], tickprefix="$", tickformat=",.0f")
    fig.update_xaxes(title_text="Strike (precio de ejercicio)", row=2, col=1)
    fig.update_yaxes(tickformat=",.0f", zeroline=True)
    return fig


def _term_positioning(data) -> None:
    st.markdown("#### 🧭 ¿Hacia dónde se posiciona el mercado?")
    from quant.options import term_positioning

    try:
        hz = term_positioning(data)
    except Exception:
        log.exception("Fallo calculando el posicionamiento por horizonte")
        st.warning("No se pudo calcular el posicionamiento por horizonte. Inténtalo más tarde.")
        return
    if hz.empty:
        st.info("No hay suficientes vencimientos para comparar horizontes.")
        return
    for col, (_, r) in zip(st.columns(len(hz)), hz.iterrows(), strict=True):
        with col.container(border=True):
            st.markdown(f"**{r['Horizonte']}**")
            st.markdown(f"### {BIAS_ICON[r['Sesgo']]} {r['Sesgo']}")
            st.caption(
                f"Put/Call {r['Put/Call']:.2f} · Skew {r['Skew (pts IV)']:+.1f} pts · "
                f"Volatilidad ATM {r['Volatilidad ATM']:.0%}"
            )
            st.caption(f"Vencimientos: {r['Vencimientos']}")
    with st.expander("¿Cómo se lee?"):
        st.markdown(
            "- 🟢 **Optimista**: pocas puts frente a calls y poca prima por protegerse.\n"
            "- 🟡 **Neutral**: sin sesgo claro.\n"
            "- 🔴 **Defensivo**: muchas puts (cobertura) y/o las puts más caras que las calls. "
            "No significa que vaya a caer, solo que los inversores se protegen más.\n\n"
            "**Put/Call**: puts abiertas ÷ calls abiertas. **Skew**: cuánto más cara (en volatilidad) está la "
            "protección 5% por debajo del precio que la apuesta alcista 5% por encima.\n\n"
            "Ojo: en acciones muy grandes el Put/Call suele ser alto porque las puts se usan para cubrir "
            "carteras. Compara los horizontes entre sí y con lo que suele marcar ese activo, no con un valor absoluto."
        )


@st.fragment
def options_section(ticker: str) -> None:
    """Fragmento: cambiar vencimiento o rango solo re-ejecuta esta sección."""
    st.divider()
    st.subheader(f"🎯 Posicionamiento en opciones de {ticker}")
    try:
        data = options_for(ticker)
    except Exception:
        log.exception("Fallo consultando opciones de %s", ticker)
        st.warning("No se pudieron consultar las opciones ahora mismo.", icon=":material/sync_problem:")
        if st.button("Reintentar", icon=":material/refresh:", key="opt_retry"):
            st.rerun(scope="fragment")
        return
    if data is None:
        st.info(f"{ticker} no tiene opciones disponibles.")
        return
    exps = data.expirations()
    expiry = st.selectbox(
        "Vencimiento",
        exps,
        index=min(2, len(exps) - 1),
        help="Fecha en que vencen las opciones. Los vencimientos cercanos mueven más al precio.",
    )
    from quant.options import load_chain

    try:
        d = load_chain(data, expiry)
    except Exception:
        log.exception("Fallo cargando la cadena %s %s", ticker, expiry)
        st.error("No se pudo cargar la cadena de opciones de ese vencimiento.")
        return

    _kpis(d)
    rango = st.radio(
        "Rango alrededor del precio",
        list(RANGES),
        index=1,
        horizontal=True,
        help="Acerca o aleja el gráfico para ver mejor las barras cercanas al precio.",
    )
    fig = _strike_chart(d, RANGES[rango])
    if fig is None:
        st.info("No hay strikes en ese rango; amplía el rango.")
    else:
        st.plotly_chart(fig, width="stretch")
        st.caption(
            "Verde = calls, rojo = puts (se dibujan hacia abajo para comparar). La gamma neta es aproximada: "
            "supone que los creadores de mercado venden las calls y compran las puts. Los datos tienen retraso. "
            "No es asesoría financiera."
        )
    _term_positioning(data)
