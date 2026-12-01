import logging
from datetime import date, timedelta

import plotly.graph_objects as go
import streamlit as st

from quant.errors import DataUnavailableError
from quant.macro import GROUPS, build_indicators, derived_series, fetch_all_saved
from ui.constants import C_ALT, C_NEG, C_POS, C_PRICE, C_VIOLET, DISCLAIMER

log = logging.getLogger(__name__)
ICON = {"verde": "🟢", "amarillo": "🟡", "rojo": "🔴", "info": "⚪"}
YEARS = {"3 años": 3, "5 años": 5, "10 años": 10, "20 años": 20}


# 1 hora en memoria sobre una caché en disco de 5 horas (sobrevive a un reinicio): como máximo 6 horas, como antes.
@st.cache_data(ttl=3600, show_spinner="Consultando indicadores de la Reserva Federal…")
def macro_data(years: int):
    # Un año extra al inicio para poder calcular variaciones anuales
    start = (date.today() - timedelta(days=365 * (years + 1))).isoformat()
    return derived_series(fetch_all_saved(start))


def _line(
    series: dict,
    items: list[tuple[str, str, str]],
    years: int,
    title: str,
    ref: float | None = None,
    ref_label: str = "",
):
    cutoff = date.today() - timedelta(days=365 * years)
    fig = go.Figure()
    for key, name, color in items:
        if key in series:
            s = series[key][series[key].index >= str(cutoff)]
            fig.add_trace(go.Scatter(x=s.index, y=s.values, name=name, line=dict(color=color)))
    if ref is not None:
        fig.add_hline(y=ref, line_dash="dash", line_color="gray", annotation_text=ref_label)
    fig.update_layout(
        height=340,
        margin=dict(t=40, b=10, l=10, r=10),
        title=title,
        hovermode="x unified",
        meta=items[0][0],
        legend=dict(orientation="h", y=-0.15),
    )
    return fig


def _bars(series: dict, key: str, years: int, title: str, name: str):
    cutoff = date.today() - timedelta(days=365 * years)
    s = series[key][series[key].index >= str(cutoff)]
    colors = [C_POS if v >= 0 else C_NEG for v in s.values]
    fig = go.Figure(go.Bar(x=s.index, y=s.values, marker_color=colors, name=name))
    fig.update_layout(height=340, margin=dict(t=40, b=10, l=10, r=10), title=title, showlegend=False, meta=key)
    return fig


# Qué enseña cada gráfico y qué mirar. Texto fijo (no cita cifras que cambian con el tiempo).
CHART_GUIDE = {
    "inflation": (
        "Ver si los precios se calientan o se enfrían y qué tan lejos están de la meta de 2% (línea punteada).",
        "Si la línea sube y se aleja de la meta, la Fed tiene menos margen para bajar tasas, y eso suele "
        "presionar a las acciones. Si la subyacente (naranja) sube junto con la general, el problema es "
        "de fondo.",
    ),
    "unrate": (
        "Ver si el mercado laboral se debilita.",
        "Un desempleo estable es buena señal. Lo que preocupa es un aumento rápido en pocos meses.",
    ),
    "payrolls": (
        "Ver cuántos empleos se crean o se pierden cada mes (verde = se sumaron, rojo = se perdieron).",
        "Barras verdes y estables = economía sana. Varias rojas seguidas = alerta. Las barras muy grandes "
        "de 2020 (pandemia) achican las demás: usa el periodo de 3 o 5 años para verlas mejor.",
    ),
    "sahm": (
        "Alarma de recesión basada en el desempleo.",
        "Solo importa si la línea cruza el 0.5 (punteada): históricamente señala que la recesión ya empezó. "
        "Cerca de 0 = sin señal.",
    ),
    "fed": (
        "Ver cuánto cuesta el dinero: la tasa de la Fed (azul) y lo que rinde el bono a 10 años (violeta).",
        "El bono a 10 años marca el costo de hipotecas y créditos largos, aunque la Fed baje su tasa. "
        "Si el violeta sube, los créditos se encarecen y las acciones pierden atractivo frente al bono.",
    ),
    "curve": (
        "Anticipar recesiones comparando lo que pagan los bonos largos y los cortos.",
        "Bajo la línea del 0 está 'invertida' y suele avisar de recesión con meses de anticipación. "
        "No es infalible: a veces se invierte y no llega la recesión.",
    ),
    "gdp": (
        "Ver cuánto crece la economía cada trimestre.",
        "Barras verdes = crece; rojas = se contrae. Dos trimestres rojos seguidos suelen llamarse recesión. "
        "El pico y la caída de 2020 achican las demás barras.",
    ),
    "sentiment": (
        "Medir el ánimo de los hogares, que son quienes más gastan.",
        "Si baja y se queda baja, el consumo tiende a debilitarse. Compara con su historial: antes de "
        "2020 rondaba 90-100.",
    ),
    "vix": (
        "Medir el miedo en la bolsa.",
        "Los picos marcan momentos de pánico. Sobre la línea de 'estrés' (25) el mercado está asustado; "
        "por debajo, hay calma (y a veces exceso de confianza).",
    ),
    "dollar": (
        "Ver la fuerza del dólar frente a otras monedas.",
        "Un dólar que sube perjudica a las empresas que venden en el exterior y a los países emergentes; "
        "uno que baja las favorece.",
    ),
    "oil": (
        "Seguir el costo de la energía.",
        "Un petróleo que sube mucho encarece el transporte y casi todo lo demás, y empuja la inflación. "
        "La caída bajo cero de 2020 fue un caso excepcional de pandemia.",
    ),
}


def _plot(fig, width: str = "stretch") -> None:
    """Muestra el gráfico precedido de su guía ('para qué sirve' y 'qué mirar')."""
    guide = CHART_GUIDE.get(fig.layout.meta)
    if guide:
        st.markdown(f"💡 **Para qué sirve:** {guide[0]}  \n👀 **Qué mirar:** {guide[1]}")
    st.plotly_chart(fig, width=width)


def _card(ind) -> None:
    spec = ind.spec
    fmt = f",.{spec.decimals}f"
    with st.container(border=True):
        st.markdown(f"**{ICON[ind.status]} {spec.title}**")
        st.metric(
            spec.title,
            f"{ind.value:{fmt}}{spec.unit}",
            f"{ind.change:+{fmt}}{spec.unit} vs. anterior",
            delta_color="off",
            label_visibility="collapsed",
            help=spec.help,
        )
        st.caption(spec.why)
        st.caption(f"Dato de {ind.date:%d/%m/%Y}")


def macro_view():
    st.title("🌎 Macroeconomía de EE. UU.")
    st.caption(f"Los datos que más mueven a los mercados. {DISCLAIMER}")

    with st.sidebar:
        st.header("Gráficos")
        st.session_state.setdefault("macro_years", "10 años")
        label = st.selectbox("Periodo", list(YEARS), key="macro_years", help="Años de historia en los gráficos.")
    years = YEARS[label]

    try:
        series = macro_data(years)
    except DataUnavailableError as ex:
        st.warning(str(ex), icon=":material/info:")
        return
    except Exception:
        log.exception("Fallo inesperado cargando macro")
        st.error("Ocurrió un error inesperado al consultar los datos. Inténtalo de nuevo.", icon=":material/error:")
        return

    indicators = build_indicators(series)
    if not indicators:
        st.warning("No se pudieron cargar indicadores ahora mismo. Inténtalo más tarde.")
        return

    scored = [i for i in indicators if i.status != "info"]
    n = {s: sum(1 for i in scored if i.status == s) for s in ("verde", "amarillo", "rojo")}
    c1, c2, c3 = st.columns(3)
    c1.metric("🟢 En zona sana", n["verde"], help="Indicadores dentro del rango que se considera cómodo.")
    c2.metric("🟡 A vigilar", n["amarillo"], help="Indicadores en zona intermedia.")
    c3.metric("🔴 En alerta", n["rojo"], help="Indicadores en zona de riesgo.")
    red = [i.spec.title for i in scored if i.status == "rojo"]
    if red:
        st.warning("**En alerta:** " + ", ".join(red) + ".")
    elif scored:
        st.success("Ningún indicador está en zona de alerta.")

    st.subheader("Panorama")
    st.info(
        "**¿Cómo leer esta página?** Cada tarjeta explica qué mide el dato y por qué importa. El color dice si "
        "está en zona sana (🟢), a vigilar (🟡) o en alerta (🔴). Un solo dato dice poco: fíjate en si varios "
        "apuntan en la misma dirección.",
        icon=":material/lightbulb:",
    )
    for group, intro in GROUPS.items():
        items = [i for i in indicators if i.spec.group == group]
        if not items:
            continue
        st.markdown(f"#### {group}")
        st.caption(intro)
        cols = st.columns(3)
        for k, ind in enumerate(items):
            with cols[k % 3]:
                _card(ind)
    with st.expander("¿Cómo se leen los colores?"):
        st.markdown(
            "- 🟢 **Zona sana**, 🟡 **a vigilar**, 🔴 **en alerta**, según umbrales fijos que se explican al pasar el "
            "cursor por el ícono ⓘ de cada indicador.\n"
            "- ⚪ **Informativo**: tasa de la Fed, bono a 10 años, dólar y petróleo no tienen un 'bueno' o 'malo' "
            "universal; importa su dirección.\n\n"
            "Son **reglas prácticas**, no un diagnóstico oficial. Un solo indicador rara vez dice mucho: "
            "importa si varios apuntan en la misma dirección."
        )

    st.subheader("Evolución")
    t1, t2, t3, t4, t5 = st.tabs(["📈 Inflación", "👷 Empleo", "🏦 Tasas y curva", "🏭 Actividad", "😨 Mercado"])
    with t1:
        _plot(
            _line(
                series,
                [("inflation", "IPC", C_PRICE), ("core", "Subyacente", C_ALT)],
                years,
                "Inflación anual (%)",
                2.0,
                "meta 2%",
            ),
            width="stretch",
        )
    with t2:
        if "unrate" in series:
            _plot(
                _line(series, [("unrate", "Desempleo (%)", C_PRICE)], years, "Tasa de desempleo (%)"), width="stretch"
            )
        if "payrolls" in series:
            _plot(_bars(series, "payrolls", years, "Empleos creados por mes (miles)", "Empleos"), width="stretch")
        if "sahm" in series:
            _plot(
                _line(
                    series,
                    [("sahm", "Regla de Sahm", C_NEG)],
                    years,
                    "Regla de Sahm (≥ 0.5 = señal de recesión)",
                    0.5,
                    "0.5",
                ),
                width="stretch",
            )
    with t3:
        _plot(
            _line(series, [("fed", "Tasa de la Fed", C_PRICE), ("y10", "Bono 10 años", C_VIOLET)], years, "Tasas (%)"),
            width="stretch",
        )
        _plot(
            _line(
                series,
                [("curve", "10 años − 2 años", C_ALT)],
                years,
                "Curva de rendimientos (bajo 0 = invertida)",
                0.0,
                "inversión",
            ),
            width="stretch",
        )
    with t4:
        if "gdp" in series:
            _plot(
                _bars(series, "gdp", years, "PIB real, crecimiento trimestral anualizado (%)", "PIB"), width="stretch"
            )
        _plot(
            _line(series, [("sentiment", "Confianza", C_POS)], years, "Confianza del consumidor (Univ. de Michigan)"),
            width="stretch",
        )
    with t5:
        _plot(_line(series, [("vix", "VIX", C_NEG)], years, "VIX", 25.0, "estrés"), width="stretch")
        _plot(_line(series, [("dollar", "Índice del dólar", C_PRICE)], years, "Índice del dólar"), width="stretch")
        _plot(_line(series, [("oil", "WTI (USD)", C_ALT)], years, "Petróleo WTI (USD por barril)"), width="stretch")

    st.caption(
        "Datos con rezago: el IPC, el desempleo y las nóminas son mensuales y el PIB trimestral. "
        "No es asesoría financiera."
    )
