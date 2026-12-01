"""Sistema de diseño del dashboard (oscuro, estilo terminal financiera).

Los tokens siguen DESIGN_SYSTEM_DASHBOARD.md. Los contenedores se enganchan por la `key` de Streamlit
(clase `st-key-<key>`). El HTML que se inyecta es estático o con números formateados por la propia app.
"""

import streamlit as st

CSS = """
<style>
:root {
  --bg-app: #101010; --bg-panel: rgba(36,36,36,0.86); --bg-card: #1F1F1F; --bg-elevated: #242424;
  --bg-hover: #333333; --bg-segment: #101010;
  --border: #333333; --border-soft: rgba(51,51,51,0.72); --border-accent: rgba(74,222,128,0.35);
  --text-primary: #FFFFFF; --text-secondary: #999999; --text-muted: #666666;
  --accent: #4ADE80; --accent-strong: #22C55E; --accent-tint: rgba(34,197,94,0.10);
  --accent-glow: rgba(74,222,128,0.06);
  --negative: #EF4444; --negative-soft: #F87171; --negative-tint: rgba(239,68,68,0.10);
  --warning: #FABF24; --lime: #B0CC4B; --orange: #FB923C;
  --r-xs: 4px; --r-sm: 6px; --r-md: 8px; --r-lg: 12px; --r-card: 14px; --r-panel: 20px;
}
.stApp, [data-testid="stApp"] { background: var(--bg-app); font-variant-numeric: tabular-nums; }
[data-testid="stSidebar"] { background: var(--bg-app); border-right: 1px solid var(--border); }
* { scrollbar-width: thin; scrollbar-color: #333 transparent; }

/* Nivel 1: panel (vidrio ligero) */
.st-key-fund_price, .st-key-fund_controls {
  background: var(--bg-panel); border: 1px solid var(--border-soft); border-radius: var(--r-panel);
  box-shadow: 0 10px 24px rgba(15,23,42,0.10), inset 0 1px 0 rgba(255,255,255,0.18);
  backdrop-filter: blur(12px); padding: 12px 14px; margin-bottom: 14px; min-width: 0; }
/* Tarjeta de gráfico (mini-chart) */
[class*="st-key-fund_mini"] {
  position: relative; background: var(--bg-elevated); border: 1px solid var(--border); border-radius: var(--r-card);
  padding: 16px; margin-bottom: 8px; min-width: 0; transition: border-color .15s; }
[class*="st-key-fund_mini"]:hover { border-color: #444; }
.chart-info-icon { position: absolute; top: 8px; left: 8px; z-index: 5; width: 18px; height: 18px;
  border-radius: 50%; background: var(--bg-elevated); border: 1px solid var(--border); color: var(--text-secondary);
  font-size: 11px; font-weight: 700; display: grid; place-items: center; cursor: help; }
/* Nivel 2: tarjeta interna */
.st-key-fund_header, .st-key-fund_box_growth, .st-key-fund_box_val {
  background: var(--bg-card); border: 1px solid var(--border); border-radius: var(--r-card);
  padding: 16px 14px; margin-bottom: 14px; min-width: 0; }
/* Grupos destacados de la barra de filtros */
.st-key-fund_freq_card, .st-key-fund_adj_card {
  background: var(--accent-glow); border: 1px solid var(--border-accent); border-radius: var(--r-lg);
  padding: 8px 12px; }

/* Controles segmentados: contenedor oscuro, opción activa en verde sólido */
[data-testid="stButtonGroup"] {
  display: inline-flex; gap: 2px; background: var(--bg-segment); border: 1px solid var(--border);
  border-radius: var(--r-md); padding: 3px; }
[data-testid="stButtonGroup"] button {
  background: transparent; border: 0; border-radius: var(--r-sm); color: var(--text-secondary);
  font-size: 12px; font-weight: 500; padding: 4px 10px; min-height: 0; transition: background .15s, color .15s; }
[data-testid="stButtonGroup"] button:hover { color: var(--text-primary); background: transparent; }
[data-testid="stButtonGroup"] button[data-testid="stBaseButton-segmented_controlActive"] {
  background: var(--accent); color: #052e16; font-weight: 700; }

/* Inputs y botones */
[data-testid="stTextInput"] input { background: var(--bg-elevated); border: 1px solid var(--border);
  border-radius: var(--r-md); }
.stButton button { background: var(--bg-elevated); border: 1px solid var(--border); border-radius: var(--r-md);
  color: var(--text-primary); transition: background .15s; }
.stButton button:hover { background: var(--bg-hover); border-color: var(--border); }
.st-key-fund_controls [data-testid="stExpander"] { background: var(--bg-elevated); border-radius: var(--r-lg);
  border: 1px solid var(--border); }

/* Tipografía */
.fund-title { font-size: 15px; font-weight: 600; letter-spacing: 1px; text-transform: uppercase;
  color: var(--text-secondary); white-space: nowrap; }
.fund-scroll { overflow-x: auto; max-width: 100%; }
.fund-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.fund-table th { color: var(--text-secondary); font-weight: 500; font-size: 12px; text-align: center;
  padding: 6px 4px; }
.fund-table td { padding: 9px 4px; text-align: center; border-bottom: 1px solid var(--border);
  color: var(--text-primary); }
.fund-table tr:last-child td { border-bottom: 0; }
.fund-table td.label { text-align: left; color: var(--text-secondary); font-weight: 600;
  text-transform: uppercase; font-size: 12px; }
.fund-table td.label-bold { text-align: left; font-weight: 700; color: var(--text-primary); }
.fund-table .num { font-size: 14px; font-weight: 700; }

/* Chips de valor: color por magnitud */
.badge { padding: 2px 8px; border-radius: var(--r-xs); font-size: 12px; font-weight: 700; display: inline-block; }
.b-g1 { background: rgba(74,222,128,0.15); color: #4ADE80; }
.b-g2 { background: rgba(176,204,75,0.15); color: #B0CC4B; }
.b-y  { background: rgba(250,191,36,0.15); color: #FABF24; }
.b-o  { background: rgba(251,146,60,0.15); color: #FB923C; }
.b-r  { background: rgba(239,68,68,0.15); color: #F87171; }
.b-na { color: var(--text-muted); }

/* Encabezado del ticker */
.fund-logo { width: 60px; height: 60px; border-radius: var(--r-lg); background: #fff; color: #111;
  display: flex; align-items: center; justify-content: center; font-weight: 800; font-size: 1.3rem; }
.fund-name { font-size: 22px; font-weight: 700; color: var(--text-primary); line-height: 1.15; }
.fund-sub { color: var(--text-secondary); font-size: 13px; }
.fund-subcard { display: flex; gap: 18px; align-items: center; border: 1px solid var(--border);
  border-radius: 16px; padding: 10px 14px; }
.fund-cap { text-align: right; color: #cccccc; font-weight: 600; font-size: 18px; }
.fund-cap small { display: block; color: var(--text-secondary); font-weight: 500; font-size: 11px; }
.fund-price { font-size: 28px; font-weight: 700; color: var(--text-primary); line-height: 1; }
.chg { padding: 2px 6px; border-radius: var(--r-xs); font-size: 11px; font-weight: 700; display: inline-block;
  margin-top: 6px; }
.chg-up { background: var(--accent-tint); color: var(--accent); }
.chg-down { background: var(--negative-tint); color: var(--negative-soft); }

/* Medidor vertical del rango de precio */
.gauge-wrap { height: 330px; display: flex; flex-direction: column; align-items: center;
  justify-content: space-between; color: var(--text-secondary); font-size: 11px; text-align: center; }
.gauge { position: relative; flex: 1; width: 4px; border-radius: 4px; margin: 6px 0; background: #242424; }
.gauge-fill { position: absolute; bottom: 0; left: 0; width: 100%; border-radius: 4px; background: var(--accent); }
.gauge-dot { position: absolute; left: 50%; width: 14px; height: 14px; border-radius: 50%;
  background: var(--accent); border: 2px solid var(--bg-app); transform: translate(-50%, 50%); }
</style>
"""


def inject_fundamentals_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


GROWTH_CSS = """
<style>
.st-key-gc_toolbar [data-testid="stHorizontalBlock"] { align-items: center; }
.st-key-gc_header { display: block; background: rgba(116,116,116,0.08); border: 1px solid #333;
  border-radius: 12px; padding: 20px; margin-bottom: 14px; }
.st-key-gc_slider, .st-key-gc_metrics, .st-key-gc_inputs, .st-key-gc_growth_year, .st-key-gc_chart,
.st-key-gc_saved { background: #242424; border: 1px solid #333; border-radius: 12px; padding: 16px;
  margin-bottom: 14px; min-width: 0; }
.st-key-gc_results { border: 2px solid rgba(255,255,255,0.6); border-radius: 12px; padding: 16px;
  margin-bottom: 14px; }
.st-key-gc_case_base { background: rgb(36,43,48); border: 1px solid rgb(47,71,89); }
.st-key-gc_case_bear { background: rgb(48,38,37); border: 1px solid rgb(90,54,52); }
.st-key-gc_case_bull { background: rgb(41,53,41); border: 1px solid rgb(57,82,58); }
.st-key-gc_case_base, .st-key-gc_case_bear, .st-key-gc_case_bull { border-radius: 12px; padding: 16px;
  margin-bottom: 14px; }

.gc-title { font-size: 13.6px; font-weight: 600; letter-spacing: .5px; text-transform: uppercase;
  color: #999; margin-bottom: 10px; }
.gc-hero { display: flex; align-items: center; gap: 16px; }
.gc-logo { width: 44px; height: 44px; border-radius: 8px; background: #fff; color: #111; display: flex;
  align-items: center; justify-content: center; font-weight: 800; }
.gc-divider { width: 1px; align-self: stretch; background: #333; }
.gc-h1 { font-size: 19px; font-weight: 700; color: #fff; }
.gc-h2 { font-size: 14.4px; font-weight: 600; color: #fff; }
.gc-h3 { font-size: 12px; color: #999; }
.gc-price { margin-left: auto; display: flex; gap: 10px; align-items: baseline; color: #999; font-size: 12.8px; }
.gc-price b { font-size: 22px; font-weight: 600; color: #4ADE80; }
.gc-slider-title { font-size: 17.6px; font-weight: 600; color: #fff; }
.gc-slider-title b { color: #4ADE80; font-weight: 700; }
.gc-row { display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid #333; }
.gc-row span { color: #999; font-size: 14px; }
.gc-row b { color: #fff; font-size: 15px; font-weight: 600; }
.gc-cagr { width: 100%; border-collapse: collapse; margin-top: 12px; }
.gc-cagr th { font-size: 12px; color: #999; font-weight: 500; padding: 4px; }
.gc-cagr th.first { color: #fff; font-weight: 700; letter-spacing: .24px; text-align: left; }
.gc-cagr td { text-align: center; padding: 6px 8px; border: 1px solid #2A2A2A; font-size: 13.6px;
  font-weight: 600; background: rgba(34,197,94,0.06); color: #4CAF50; }
.gc-cagr td.neg { background: rgba(239,68,68,0.06); color: #F87171; }
.gc-cagr td.lab { text-align: left; background: transparent; color: #BBB; font-size: 13px; font-weight: 400; }
.gc-q { display: inline-grid; place-items: center; width: 18px; height: 18px; border-radius: 50%;
  background: #242424; border: 1px solid #333; color: #999; font-size: 11px; font-weight: 700; cursor: help;
  margin-right: 8px; }
.gc-label { color: #999; font-size: 14px; line-height: 32px; }
.gc-tiles { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; }
.gc-tile { background: rgba(255,255,255,0.05); border-radius: 8px; padding: 10px 6px; text-align: center;
  min-height: 60px; }
.gc-tile .lab { font-size: 11.5px; color: #999; }
.gc-tile .val { font-size: 16px; font-weight: 600; color: #fff; }
.gc-tile .sub { font-size: 11.2px; color: #999; }
.gc-tile.price .val { color: #4ADE80; }
.gc-tile.annual .val { color: #4CAF50; }
.gc-tile.hl { background: #15803D; }
.gc-tile.hl .lab, .gc-tile.hl .sub { color: #fff; }
.gc-tile.hl .val { color: #BBF7D0; }
.gc-bar { margin-top: 10px; background: rgba(255,255,255,0.05); border-radius: 6px; padding: 8px 12px;
  font-size: 13px; color: #999; text-align: center; }
.gc-scn { border-radius: 8px; padding: 12px 8px; text-align: center; }
.gc-scn .n { font-size: 12px; font-weight: 600; color: #999; }
.gc-scn .p { font-size: 18px; font-weight: 700; color: #4CAF50; }
.gc-scn .a { font-size: 13px; font-weight: 500; color: #4CAF50; }
.gc-scn .a.neg { color: #F87171; }
.gc-chart-title { display: flex; justify-content: center; margin-bottom: 8px; }
.gc-chart-title > div { display: flex; align-items: center; gap: 14px; background: rgba(255,255,255,0.05);
  border: 1px solid #333; border-radius: 14px; padding: 12px 16px; }
.gc-chart-title .gc-logo { width: 44px; height: 44px; }
.gc-chart-title .t { font-size: 20px; font-weight: 700; color: #fff; }
.gc-chart-title .c { font-size: 14px; font-weight: 600; color: #fff; }
.gc-chart-title .k { font-size: 12px; color: #999; }

/* Inputs numéricos centrados */
[data-testid="stNumberInput"] input { text-align: center; background: rgba(255,255,255,0.05);
  border: 1px solid #333; border-radius: 6px; font-size: 14.4px; }
[data-testid="stNumberInput"] input:focus { border-color: #4ADE80; box-shadow: 0 0 0 2px rgba(74,222,128,0.15); }
/* Menús desplegables (popover) */
[data-testid="stPopover"] > button, [data-testid="stPopoverButton"] { background: #101010; border: 1px solid #333;
  border-radius: 8px; color: #999; font-size: 13.6px; font-weight: 500; }
</style>
"""


def inject_growth_css() -> None:
    inject_fundamentals_css()
    st.markdown(GROWTH_CSS, unsafe_allow_html=True)


FLOW_CSS = """
<style>
.flow-card { background: #1F1F1F; border: 1px solid #333; border-radius: 14px; padding: 14px 10px;
  text-align: center; min-height: 150px; }
.flow-name { font-size: 14px; font-weight: 600; color: #fff; }
.flow-ret { font-size: 26px; font-weight: 700; color: #fff; margin: 6px 0 2px; }
.flow-sub { font-size: 11.5px; color: #999; margin-bottom: 8px; }
.flow-leader { font-size: 11.5px; color: #999; margin-top: 8px; }
</style>
"""


def inject_flow_css() -> None:
    inject_fundamentals_css()
    st.markdown(FLOW_CSS, unsafe_allow_html=True)
