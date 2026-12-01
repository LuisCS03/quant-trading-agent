import logging

import plotly.graph_objects as go
import streamlit as st

from quant import config
from quant.errors import DataUnavailableError
from ui.constants import C_PRICE, DISCLAIMER

log = logging.getLogger(__name__)


# 1 hora en memoria sobre cachés en disco que sobreviven a un reinicio (23 h la tabla y 5 h la valuación):
# en total, la misma antigüedad máxima que antes (24 h y 6 h).
@st.cache_data(ttl=3600, show_spinner="Descargando historial de las empresas del índice (1-2 min la primera vez)…")
def full_drawdown_table(index: str = "sp500", min_cap: float = 0.0):
    """Tabla de todas las acciones (sin filtrar): el slider filtra en memoria sin volver a descargar."""
    from quant.screener import full_drawdown_table as table

    if index == "sp500":
        return table()  # sin argumentos: reutiliza la caché ya guardada
    return table(index, min_cap) if min_cap else table(index)


@st.cache_data(ttl=3600)
def valuation_for(tickers: tuple[str, ...]):
    """P/E y compañía solo de las acciones que pasan el filtro (decenas, no 500)."""
    from quant.valuation import fetch_valuation_saved

    return fetch_valuation_saved(tickers)


def sp500_view():
    _drawdown_view("sp500", "S&P 500", "📉", "min_drop", "scr_drop", "las 500")


def nasdaq_view():
    _drawdown_view("nasdaq100", "Nasdaq-100", "💻", "nq_min_drop", "nq_scr_drop", "las 100")


# Tamaño mínimo para el Nasdaq Composite (más de 3.000 acciones, muchas muy pequeñas).
CAP_OPTIONS = {
    "Más de $10 mil millones (~320)": 10e9,
    "Más de $2 mil millones (~830)": 2e9,
    "Más de $300 millones (~1.700)": 3e8,
    "Todas (~3.300)": 0.0,
}


def nasdaq_composite_view():
    _drawdown_view(
        "nasdaq", "Nasdaq Composite", "🌐", "nqc_min_drop", "nqc_scr_drop", "las empresas elegidas", cap_key="nqc_cap"
    )


def _drawdown_view(
    index: str, name: str, icon: str, slider_key: str, applied_key: str, size: str, cap_key: str | None = None
) -> None:
    """Página de caídas desde el máximo histórico de un índice (S&P 500, Nasdaq-100 o Nasdaq Composite).
    Con `cap_key` se agrega un filtro de tamaño mínimo que se aplica antes de descargar."""
    st.title(f"{icon} {name}: acciones lejos de su máximo histórico")
    st.caption(f"Lista de empresas del {name} que han caído al menos el umbral elegido. {DISCLAIMER}")

    with st.sidebar:
        st.header("Filtro")
        st.session_state.setdefault(slider_key, 0.5)
        min_drop = st.slider(
            "Caída mínima desde el máximo histórico",
            min_value=0.3,
            max_value=0.9,
            step=0.05,
            format="%.2f",
            key=slider_key,
            help="0.50 = solo acciones que valen la mitad o menos que su máximo histórico.",
        )
        cap_label = None
        if cap_key:
            st.session_state.setdefault(cap_key, "Más de $2 mil millones (~830)")
            cap_label = st.selectbox(
                "Tamaño mínimo de la empresa",
                list(CAP_OPTIONS),
                key=cap_key,
                help="Capitalización de mercado (precio × acciones). Incluir las pequeñas hace la primera carga "
                "mucho más lenta: con todas puede tardar 5-10 minutos.",
            )
        if st.button(f"Cargar lista del {name}", type="primary", width="stretch"):
            st.session_state[applied_key] = min_drop
            st.session_state[applied_key + "_cap"] = cap_label
        changed = applied_key in st.session_state and (
            st.session_state[applied_key] != min_drop or st.session_state.get(applied_key + "_cap") != cap_label
        )
        if changed:
            st.caption("Cambiaste el filtro. Pulsa el botón para aplicarlo.")

    if applied_key not in st.session_state:
        st.info(
            f"Elige la caída mínima en la barra lateral y pulsa **Cargar lista del {name}**. "
            f"La primera descarga de {size} empresas tarda hasta 1-2 minutos; después se guarda en caché 24 h.",
            icon=":material/arrow_back:",
        )
        return

    drop = st.session_state[applied_key]
    min_cap = CAP_OPTIONS.get(st.session_state.get(applied_key + "_cap"), 0.0) if cap_key else 0.0
    try:
        full = full_drawdown_table(index, min_cap)
    except DataUnavailableError as ex:
        st.error(f"No se pudo descargar la lista: {ex}", icon=":material/error:")
        return
    except Exception:
        log.exception("Fallo inesperado en el screener")
        st.error("Ocurrió un error inesperado al descargar la lista. Inténtalo de nuevo.", icon=":material/error:")
        return

    tbl = full[full["Caída desde máximo"] >= drop].copy()
    tbl["Sector"] = tbl["Sector"].map(config.SECTORS_ES).fillna(tbl["Sector"])  # idempotente
    failed = full.attrs.get("failed_batches", 0)
    if failed:
        st.warning(f"{failed} lote(s) de precios no se pudieron descargar; la lista puede estar incompleta.")
    if len(tbl) == 0:
        st.warning(
            f"Ninguna acción cae ≥ {drop:.0%} desde su máximo. Prueba con un umbral menor.",
            icon=":material/search_off:",
        )
        return

    with st.spinner("Consultando múltiplos de valuación (P/E)…"):
        tbl = tbl.merge(valuation_for(tuple(sorted(tbl["Ticker"]))), on="Ticker", how="left")
    counts = tbl.groupby("Sector").size().sort_values(ascending=False)
    c1, c2, c3 = st.columns(3)
    c1.metric("Acciones", len(tbl), help=f"Total de acciones del {name} que cumplen el filtro.")
    c2.metric("Sectores", len(counts))
    c3.metric("Sector con más caídas", counts.index[0], f"{counts.iloc[0]} acciones", delta_color="off")

    with st.container(border=True):
        st.markdown(f"**Acciones por sector** (caída ≥ {drop:.0%})")
        bar = go.Figure(
            go.Bar(
                x=counts.values[::-1],
                y=counts.index[::-1],
                orientation="h",
                marker_color=C_PRICE,
                text=counts.values[::-1],
                textposition="outside",
                hovertemplate="%{y}: %{x} acciones<extra></extra>",
            )
        )
        bar.update_layout(
            height=max(240, 30 * len(counts) + 60),
            margin=dict(t=10, b=10, l=10, r=30),
            xaxis_title="Número de acciones",
        )
        st.plotly_chart(bar, width="stretch")

    _valuation_summary(tbl)
    with st.expander("📐 ¿Cómo se sabe si una acción está barata o cara?"):
        st.markdown(
            "La fórmula más usada es el **P/E (PER, precio/ganancias)**:\n\n"
            "> **P/E = Precio de la acción ÷ Utilidad por acción (últimos 12 meses)**\n\n"
            "Dice cuántos años de ganancias actuales pagas por la acción. Con la regla práctica de este panel:\n"
            f"- 🟢 **Barata**: P/E menor a {config.PE_CHEAP:g}\n"
            f"- 🟡 **Neutral**: P/E entre {config.PE_CHEAP:g} y {config.PE_EXPENSIVE:g}\n"
            f"- 🔴 **Cara**: P/E mayor a {config.PE_EXPENSIVE:g}\n"
            "- ⚪ **Sin ganancias**: la empresa perdió dinero en los últimos 12 meses (utilidad por acción "
            "negativa), así que el P/E no tiene sentido. No es necesariamente mala señal: puede estar en "
            "recuperación; mira su P/E futuro.\n"
            "- ⚪ **Sin dato**: no hay P/E ni utilidad de esa acción.\n\n"
            "Otros dos datos de apoyo:\n"
            "- **P/E futuro**: igual, pero con las ganancias que esperan los analistas. Si es mucho menor que el "
            "actual, se espera que las ganancias suban.\n"
            "- **P/B**: precio ÷ valor en libros por acción. Menor a 1 significa que cotiza por debajo del valor "
            "contable de la empresa.\n\n"
            "⚠️ **Es una regla simple, no una verdad.** El S&P 500 suele cotizar entre 16 y 22 veces ganancias "
            "(el Nasdaq-100, con más tecnología, más alto); "
            "cada sector tiene su rango normal (tecnología suele ser más alto, bancos más bajo). "
            "Un P/E bajo en una acción que cayó mucho puede ser una *trampa de valor*: el mercado descuenta que "
            "las ganancias van a caer."
        )

    st.subheader("Detalle por sector")
    for sector in counts.index:
        g = tbl[tbl["Sector"] == sector]
        with st.expander(f"{sector} ({len(g)})", expanded=False):
            st.dataframe(
                g[
                    [
                        "Ticker",
                        "Empresa",
                        "Precio",
                        "Máximo histórico",
                        "Caída desde máximo",
                        "Precio objetivo",
                        "Valoración",
                    ]
                ],
                hide_index=True,
                width="stretch",
                column_config={
                    "Precio": st.column_config.NumberColumn(format="$%.2f"),
                    "Máximo histórico": st.column_config.NumberColumn(format="$%.2f"),
                    "Caída desde máximo": st.column_config.ProgressColumn(
                        format="percent",
                        min_value=0,
                        max_value=1,
                        help="Qué tanto ha caído el precio actual respecto a su máximo histórico.",
                    ),
                    "Precio objetivo": st.column_config.NumberColumn(
                        format="$%.2f", help="Precio promedio que estiman los analistas a 12 meses."
                    ),
                    "Valoración": st.column_config.TextColumn(
                        help=f"Barata: P/E < {config.PE_CHEAP:g} · Neutral: {config.PE_CHEAP:g}-"
                        f"{config.PE_EXPENSIVE:g} · Cara: > {config.PE_EXPENSIVE:g}"
                    ),
                },
            )
    st.caption(
        "Estar lejos del máximo no significa que esté barata: muchas siguen cayendo por razones reales. "
        "Los máximos usan datos semanales; los múltiplos pueden tener retraso. "
        "No es asesoría financiera."
    )


def _valuation_summary(tbl) -> None:
    """Conteo de acciones baratas / neutrales / caras entre las que cumplen el filtro."""
    n = tbl["Valoración"].value_counts()
    v1, v2, v3, v4, v5 = st.columns(5)
    v1.metric("🟢 Baratas", int(n.get("Barata", 0)), help=f"P/E menor a {config.PE_CHEAP:g}")
    v2.metric("🟡 Neutrales", int(n.get("Neutral", 0)), help=f"P/E entre {config.PE_CHEAP:g} y {config.PE_EXPENSIVE:g}")
    v3.metric("🔴 Caras", int(n.get("Cara", 0)), help=f"P/E mayor a {config.PE_EXPENSIVE:g}")
    v4.metric(
        "⚪ Sin ganancias",
        int(n.get("Sin ganancias", 0)),
        help="Empresas que perdieron dinero en los últimos 12 meses: no hay P/E con sentido.",
    )
    v5.metric("⚪ Sin dato", int(n.get("Sin dato", 0)), help="No hay P/E ni utilidad para estas.")
