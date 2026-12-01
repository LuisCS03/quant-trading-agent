import logging

import streamlit as st

from views.analysis import analysis_view
from views.flows import flows_view
from views.fundamentals import fundamentals_view
from views.growth import growth_view
from views.macro import macro_view
from views.rates import rates_view
from views.sp500 import nasdaq_composite_view, nasdaq_view, sp500_view

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
st.set_page_config(page_title="Quant Trading Agent", page_icon="📈", layout="wide")

# Streamlit borra el valor de un widget cuando su página deja de dibujarlo. Reasignarlo en cada
# ejecución (app.py corre siempre) lo conserva al cambiar de pestaña.
# Los botones (p. ej. "fund_reset") son de solo lectura: no se pueden reasignar.
_BUTTON_KEYS = {"fund_reset", "gc_apply", "gc_save", "gc_clear"}
for _key in list(st.session_state):
    if _key in ("ticker", "period", "min_drop", "nq_min_drop", "nqc_min_drop", "nqc_cap", "macro_years") or (
        _key.startswith(("fund_", "gc_", "flow_")) and _key not in _BUTTON_KEYS
    ):
        st.session_state[_key] = st.session_state[_key]

pg = st.navigation([
    st.Page(analysis_view, title="Análisis de activo", icon=":material/query_stats:",
            url_path="analisis", default=True),
    st.Page(fundamentals_view, title="Fundamentales", icon=":material/account_balance:", url_path="fundamentales"),
    st.Page(growth_view, title="Calculadora de crecimiento", icon=":material/calculate:", url_path="calculadora"),
    st.Page(sp500_view, title="S&P 500 · caídas", icon=":material/trending_down:", url_path="sp500"),
    st.Page(nasdaq_view, title="Nasdaq-100 · caídas", icon=":material/memory:", url_path="nasdaq"),
    st.Page(nasdaq_composite_view, title="Nasdaq Composite · caídas", icon=":material/language:",
            url_path="nasdaq-composite"),
    st.Page(rates_view, title="Tasas de interés (Fed)", icon=":material/percent:", url_path="tasas"),
    st.Page(flows_view, title="Flujo de dinero", icon=":material/swap_horiz:", url_path="flujo"),
    st.Page(macro_view, title="Macroeconomía", icon=":material/public:", url_path="macro"),
])
pg.run()
