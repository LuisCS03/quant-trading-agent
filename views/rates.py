import logging

import plotly.graph_objects as go
import streamlit as st

from quant import config
from quant.errors import DataUnavailableError
from ui.constants import C_PRICE

log = logging.getLogger(__name__)


@st.cache_data(ttl=1800, show_spinner="Consultando futuros de fondos federales…")
def fed_data():
    """Una sola descarga de futuros alimenta el semáforo y la curva."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import date

    from quant.rates import (
        _months_from,
        current_rate,
        fed_probabilities,
        fetch_future_rates,
        meeting_path,
        next_meeting,
    )

    today = date.today()
    meeting = next_meeting(today)
    pairs = _months_from(today.year, today.month, config.FED_MONTHS_AHEAD)
    if meeting is not None:
        pairs += _months_from(meeting.year, meeting.month, 2)
    # Futuros (Yahoo) y tasa actual (FRED) son independientes: se descargan a la vez.
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_futures = pool.submit(fetch_future_rates, sorted(set(pairs)))
        f_rate = pool.submit(current_rate) if meeting is not None else None
        futures = f_futures.result()
        r0 = f_rate.result() if f_rate is not None else None
    outlook = fed_probabilities(today, futures, r0)
    path, missing = meeting_path(today, futures=futures)
    return outlook, path, missing


def _traffic_light(p) -> None:
    top = max(p.p_sube, p.p_baja)
    direccion = "alza" if p.p_sube >= p.p_baja else "recorte"
    if top >= config.FED_ALERT:
        st.error(
            f"🔴 **ALERTA** — el mercado ve probable un {direccion} ({top:.0%}). "
            "Espera volatilidad en acciones y bonos."
        )
    elif top >= config.FED_WATCH:
        st.warning(
            f"🟡 **ATENCIÓN** — hay una posibilidad real de {direccion} ({top:.0%}). "
            "Revisa los próximos datos de inflación y empleo."
        )
    else:
        st.success(
            f"🟢 **TRANQUILO** — se espera que las tasas se mantengan (solo {top:.0%} de probabilidad de {direccion})."
        )


def _background_trend(p, path) -> None:
    if path.empty:
        return
    pendiente = path["Tasa implícita (%)"].iloc[-1] - p.tasa_actual
    if abs(pendiente) >= config.FED_CURVE_SLOPE:
        st.warning(
            f"🟡 **Fondo:** el mercado espera tasas {pendiente:+.2f} puntos distintas dentro de "
            f"~{len(path)} meses ({'más altas' if pendiente > 0 else 'más bajas'}). "
            "No es para esta reunión, pero marca la tendencia."
        )
    else:
        st.info("🟢 **Fondo:** el mercado no espera cambios grandes de tasas en los próximos meses.")


def rates_view():
    st.title("Tasas de interés: próxima reunión de la Fed")
    st.caption(
        "Probabilidad implícita en los futuros de fondos federales (ZQ). "
        "Es lo que apuesta el mercado, no un pronóstico seguro."
    )
    try:
        p, path, missing = fed_data()
    except DataUnavailableError as ex:
        st.warning(str(ex), icon=":material/info:")
        return
    except Exception:
        log.exception("Fallo inesperado calculando tasas")
        st.error("Ocurrió un error inesperado al consultar las tasas. Inténtalo de nuevo.", icon=":material/error:")
        return

    st.subheader(f"Reunión del {p.reunion:%d/%m/%Y} (en {p.dias} días)")
    _traffic_light(p)
    _background_trend(p, path)
    if missing:
        st.caption(f"⚠️ {missing} de {config.FED_MONTHS_AHEAD} meses de la curva no tenían datos y se omitieron.")
    with st.expander("¿Qué significa cada color?"):
        st.markdown(
            "**Semáforo de la reunión** (según la probabilidad más alta de cambio):\n"
            f"- 🟢 **Menos de {config.FED_WATCH:.0%}**: lo normal. El mercado espera que no pase nada.\n"
            f"- 🟡 **{config.FED_WATCH:.0%} a {config.FED_ALERT:.0%}**: hay duda. Un dato económico fuerte o débil "
            "puede inclinar la decisión.\n"
            f"- 🔴 **{config.FED_ALERT:.0%} o más**: el mercado da por probable un cambio. Suelen venir movimientos "
            "bruscos en acciones y bonos; un recorte fuerte también puede indicar miedo a una recesión.\n\n"
            f"**Fondo (a ~{config.FED_MONTHS_AHEAD} meses):** 🟡 si la tasa esperada difiere "
            f"{config.FED_CURVE_SLOPE:g} puntos o más de la actual; 🟢 si no. "
            "Mide hacia dónde va la tendencia, aunque no cambie en esta reunión.\n\n"
            "Un salto repentino de 15-20 puntos en las probabilidades vale más que el nivel: "
            "el mercado cambió de opinión."
        )
    c1, c2, c3 = st.columns(3)
    c1.metric("⬆️ Suben las tasas", f"{p.p_sube:.0%}", help="Probabilidad de un alza de 0.25 puntos.")
    c2.metric("➡️ Se mantienen", f"{p.p_mantiene:.0%}")
    c3.metric("⬇️ Bajan las tasas", f"{p.p_baja:.0%}", help="Probabilidad de un recorte de 0.25 puntos.")
    d1, d2, d3 = st.columns(3)
    d1.metric("Tasa actual (efectiva)", f"{p.tasa_actual:.2f}%")
    d2.metric("Tasa implícita tras la reunión", f"{p.tasa_implicita:.3f}%")
    d3.metric("Cambio esperado", f"{p.cambio_pb:+.1f} pb", help="pb = puntos base; 25 pb = 0.25%.")
    if not path.empty:
        fig = go.Figure(
            go.Scatter(x=path["Mes"], y=path["Tasa implícita (%)"], mode="lines+markers", line=dict(color=C_PRICE))
        )
        fig.add_hline(y=p.tasa_actual, line_dash="dash", annotation_text="tasa actual")
        fig.update_layout(
            height=340, margin=dict(t=30, b=10), yaxis_title="%", title="Tasa promedio que descuenta el mercado por mes"
        )
        st.plotly_chart(fig, width="stretch")
    st.caption(
        "Método simplificado: asume tres resultados posibles (+0.25, 0, -0.25) y deduce la probabilidad del "
        "precio de los futuros. Las herramientas profesionales (CME FedWatch) pueden diferir unos puntos. "
        "No es asesoría financiera."
    )
