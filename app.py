import logging

import streamlit as st

from views.analysis import analysis_view
from views.flows import flows_view
from views.macro import macro_view
from views.rates import rates_view
from views.sp500 import nasdaq_view, nyse_view, sp500_view

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
st.set_page_config(page_title="Quant Trading Agent", page_icon="📈", layout="wide")

# Streamlit borra el valor de un widget cuando su página deja de dibujarlo. Reasignarlo en cada
# ejecución (app.py corre siempre) lo conserva al cambiar de pestaña.
# Los botones (p. ej. "fund_reset") son de solo lectura: no se pueden reasignar.
_BUTTON_KEYS = {"fund_reset", "gc_apply", "gc_save", "gc_clear"}
for _key in list(st.session_state):
    if _key in ("ticker", "period", "min_drop", "nq_min_drop", "ny_min_drop", "macro_years") or (
        _key.startswith(("fund_", "gc_", "flow_")) and _key not in _BUTTON_KEYS
    ):
        st.session_state[_key] = st.session_state[_key]

# Fundamentales y Calculadora de crecimiento están ocultas: su código sigue en views/fundamentals.py y
# views/growth.py; para mostrarlas, vuelve a añadir su st.Page aquí.
pg = st.navigation([
    st.Page(analysis_view, title="Análisis de activo", icon=":material/query_stats:",
            url_path="analisis", default=True),
    st.Page(sp500_view, title="S&P 500 · caídas", icon=":material/trending_down:", url_path="sp500"),
    st.Page(nasdaq_view, title="Nasdaq-100 · caídas", icon=":material/memory:", url_path="nasdaq"),
    st.Page(nyse_view, title="NYSE · caídas", icon=":material/location_city:", url_path="nyse"),
    st.Page(rates_view, title="Tasas de interés (Fed)", icon=":material/percent:", url_path="tasas"),
    st.Page(flows_view, title="Flujo de dinero", icon=":material/swap_horiz:", url_path="flujo"),
    st.Page(macro_view, title="Macroeconomía", icon=":material/public:", url_path="macro"),
])
pg.run()
