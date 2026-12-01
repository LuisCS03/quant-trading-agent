"""Calculadora de crecimiento: proyección del precio de una acción a partir del EPS (DESIGN_GROWTH_CALCULATOR.md)."""

import html
import logging
import re
from datetime import date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from quant import config
from quant import projection as pr
from quant.errors import DataUnavailableError
from quant.fundamentals import estimates_table
from ui.constants import DISCLAIMER
from ui.format import ratio, usd_html
from ui.htmltable import show
from ui.theme import inject_growth_css
from ui.widgets import multi_pills, pills, ticker_input
from views.fundamentals import load_stock

log = logging.getLogger(__name__)
EPS_TYPES = ["Non-Op", "Tax", "All"]
CASE_COLORS = {"Bear": "#F44336", "Base": "#2196F3", "Bull": "#4CAF50"}
CASE_NAMES = {"Bear": "Pesimista", "Base": "Base", "Bull": "Optimista"}
BADGE_MODES = ["Ponderado", "Todas", "Apagado"]
GREEN, YELLOW = "#4CAF50", "#FFD600"


def _ok(v: float) -> bool:
    return v == v and v is not None


def _num(v: float, fallback: float = 0.0) -> float:
    return float(v) if _ok(v) else fallback


def _field(label: str, tip: str, key: str, default: float, step: float = 0.1, fmt: str = "%.2f") -> float:
    """Fila con "?" + etiqueta a la izquierda y entrada numérica a la derecha."""
    st.session_state.setdefault(key, _num(default))
    left, right = st.columns([3, 2], vertical_alignment="center")
    left.markdown(
        f'<span class="gc-q" title="{html.escape(tip, quote=True)}">?</span>'
        f'<span class="gc-label">{html.escape(label)}</span>',
        unsafe_allow_html=True,
    )
    return float(right.number_input(label, key=key, step=step, format=fmt, label_visibility="collapsed"))


def _apply_analyst(start_key: str, growth_keys: tuple[str, ...], eps: float, growth: float) -> None:
    """Callback del botón Aplicar: rellena las entradas con los estimados de analistas."""
    if _ok(eps):
        st.session_state[start_key] = float(eps)
    if _ok(growth):
        for key in growth_keys:
            st.session_state[key] = round(float(growth), 1)


# ───────────────────────── toolbar ─────────────────────────
def _toolbar() -> dict | None:
    """Barra superior: ticker, modo, tipo de EPS, menús (Parámetros / Analista / Más) y Guardar.
    Devuelve las opciones elegidas, o None si no se pudo cargar la empresa."""
    ctx: dict = {}
    with st.container(key="gc_toolbar"):
        cols = st.columns([1.3, 1.5, 2.0, 1.3, 1.0, 1.0], vertical_alignment="center")
        with cols[0]:
            ticker = ticker_input(collapsed=True)
        with cols[1]:
            mode = pills("Modo", ["Simple", "Avanzado"], "gc_mode", "Simple", hide_label=True)
        if not ticker or not re.match(config.TICKER_PATTERN, ticker):
            st.info("Escribe el símbolo de una acción, por ejemplo AAPL.", icon=":material/search:")
            return None
        try:
            data, ticker, note = load_stock(ticker)
        except DataUnavailableError as ex:
            st.warning(str(ex), icon=":material/info:")
            return None
        except Exception:
            log.exception("Fallo inesperado cargando %s", ticker)
            st.error("Ocurrió un error inesperado al descargar los datos.", icon=":material/error:")
            return None

        advanced = mode == "Avanzado"
        ctx["note"] = note
        eps_help = (
            "Tipo de EPS inicial. Non-Op quita lo no operativo; Tax y All usan la utilidad normalizada. "
            "Sin ninguno activo se usa el EPS reportado."
        )
        with cols[2]:
            if not advanced:
                c1, c2 = st.columns([0.35, 1], vertical_alignment="center")
                c1.markdown(f'<span class="gc-label" title="{eps_help}">EPS</span>', unsafe_allow_html=True)
                with c2:
                    eps_type = multi_pills("Tipo de EPS", EPS_TYPES, "gc_eps_type", [], hide_label=True)
            else:
                with st.popover("Parámetros ⌄", width="stretch"):
                    st.caption("MODELO")
                    st.markdown("**EPS** (Rev+Margen y FCF no están disponibles)")
                    st.caption("TIPO DE EPS")
                    eps_type = multi_pills("Tipo de EPS", EPS_TYPES, "gc_eps_type", [], eps_help, hide_label=True)
                    st.caption("MODO DE CASO")
                    case = pills("Modo de caso", ["Único", "3 escenarios"], "gc_case", "Único", hide_label=True)
                    st.caption("PARÁMETROS DEL MODELO")
                    toggles = {}
                    for key, label in (
                        ("mos", "Margen de seguridad"),
                        ("dil", "Dilución"),
                        ("buy", "Recompras"),
                        ("div", "Dividendos"),
                        ("adj", "Ajuste de crecimiento"),
                    ):
                        st.session_state.setdefault(f"gc_t_{key}", False)
                        toggles[key] = st.toggle(label, key=f"gc_t_{key}")
                ctx["case"] = case
                ctx["toggles"] = toggles
        with cols[3]:
            if advanced:
                with st.popover("Analista ⌄", width="stretch"):
                    st.caption("PERIODO DEL ESTIMADO")
                    est = estimates_table(data, "A")
                    periods = [str(p) for p in est["Periodo"]]
                    chosen = pills("Periodo", periods, "gc_analyst_period", periods[0], hide_label=True)
                    row = est[est["Periodo"].astype(str) == chosen].iloc[0]
                    st.caption(
                        f"EPS estimado {chosen}: ${row['EPS']:,.2f} · crecimiento {row['EPS crec.'] * 100:+.1f}%"
                    )
                    sig = "-".join(sorted(eps_type)) or "gaap"
                    st.button(
                        "Aplicar",
                        key="gc_apply",
                        on_click=_apply_analyst,
                        args=(
                            f"gc_start_{ticker}_{sig}",
                            (f"gc_growth_{ticker}", f"gc_g_Base_{ticker}"),
                            float(row["EPS"]),
                            float(row["EPS crec."]) * 100,
                        ),
                        width="stretch",
                    )
        with cols[4]:
            with st.popover("Más ⌄", width="stretch"):
                st.caption("OPCIONES DEL GRÁFICO")
                st.session_state.setdefault("gc_show_eps", False)
                ctx["show_eps"] = st.toggle("Mostrar EPS", key="gc_show_eps")
                ctx["badges"] = pills("Etiquetas", BADGE_MODES, "gc_badges", "Ponderado")
                st.caption("MIS PROYECCIONES")
                saved = pr.load_saved()
                if saved:
                    view = pd.DataFrame(saved)
                    st.dataframe(
                        view.drop(columns=[c for c in view if c in ("growth",)], errors="ignore"),
                        hide_index=True,
                        width="stretch",
                    )
                    st.button("Borrar todas", key="gc_clear", on_click=pr.clear_saved)
                else:
                    st.caption("Aún no hay proyecciones guardadas.")
        ctx["save"] = cols[5].button("Guardar", key="gc_save", type="primary", width="stretch")
    ctx.update(ticker=ticker, data=data, advanced=advanced, eps_type=eps_type)
    ctx.setdefault("case", "Único")
    ctx.setdefault("toggles", {k: False for k in ("mos", "dil", "buy", "div", "adj")})
    ctx.setdefault("show_eps", False)
    ctx.setdefault("badges", "Ponderado")
    if not advanced:
        ctx["case"], ctx["toggles"] = "Único", {k: False for k in ctx["toggles"]}
    return ctx


# ───────────────────────── bloques ─────────────────────────
def _header(name: str, ticker: str, price: float) -> None:
    with st.container(key="gc_header"):
        show(
            f'<div class="gc-hero"><div class="gc-logo">{html.escape(ticker[:2])}</div><div class="gc-divider"></div>'
            f'<div><div class="gc-h1">Modelo EPS</div><div class="gc-h2">{html.escape(name)}</div>'
            f'<div class="gc-h3">{html.escape(ticker)}</div></div><div class="gc-divider"></div>'
            f'<div class="gc-price">Precio actual <b>{usd_html(price)}</b></div></div>'
        )


def _slider() -> int:
    with st.container(key="gc_slider"):
        title = st.empty()
        st.session_state.setdefault("gc_years", 5)
        years = st.slider("Años de proyección", 1, 10, key="gc_years", label_visibility="collapsed")
        title.markdown(f'<div class="gc-slider-title">Proyección: <b>{years} años</b></div>', unsafe_allow_html=True)
        show(
            '<div style="display:flex;justify-content:space-between;color:#999;font-size:12px"><span>1A</span>'
            "<span>10A</span></div>"
        )
    return years


def _metrics_card(d: pr.Defaults) -> None:
    with st.container(key="gc_metrics"):
        show('<div class="gc-title">Métricas actuales</div>')
        show(
            f'<div class="gc-row"><span>EPS (12 meses)</span><b>{usd_html(d.eps_ttm)}</b></div>'
            f'<div class="gc-row"><span>P/E actual</span><b>{ratio(d.pe, 1)}</b></div>'
        )
        head = "".join(f"<th>{c}</th>" for c in d.cagr.columns)
        rows = ""
        for label, row in d.cagr.iterrows():
            short = "Ing." if label == "Ingresos" else "EPS"
            cells = "".join(
                '<td class="neg">' + f"{v * 100:.1f}%</td>"
                if v == v and v < 0
                else f"<td>{v * 100:.1f}%</td>"
                if v == v
                else "<td>—</td>"
                for v in row
            )
            rows += f'<tr><td class="lab">{short}</td>{cells}</tr>'
        show(
            f'<table class="gc-cagr"><thead><tr><th class="first">CAGR</th>{head}</tr></thead>'
            f"<tbody>{rows}</tbody></table>"
        )


def _shared_inputs(ctx: dict, d: pr.Defaults, sig: str, advanced_toggles: dict) -> dict:
    """Entradas comunes (EPS inicial y parámetros activados). Devuelve los valores."""
    t = ctx["ticker"]
    out = {"start": _field("EPS inicial", "EPS desde el que arranca la proyección.", f"gc_start_{t}_{sig}", d.eps_ttm)}
    if advanced_toggles["mos"]:
        out["mos"] = _field(
            "Margen de seguridad (%)", "Descuento que se aplica al precio proyectado.", f"gc_mos_{t}", 15, 1.0, "%.1f"
        )
    if advanced_toggles["dil"]:
        out["dil"] = _field(
            "Dilución (%/año)", "Acciones nuevas que se emiten cada año.", f"gc_dil_{t}", 1, 0.5, "%.1f"
        )
    if advanced_toggles["buy"]:
        out["buy"] = _field(
            "Recompras (%/año)", "Acciones que la empresa recompra cada año.", f"gc_buy_{t}", 2, 0.5, "%.1f"
        )
    if advanced_toggles["div"]:
        info = ctx["data"].info
        out["dps"] = _field(
            "Dividendo/acción",
            "Dividendo anual por acción del primer año.",
            f"gc_dps_{t}",
            _num(info.get("dividendRate")),
        )
        out["dg"] = _field("Crec. dividendo (%)", "Crecimiento anual del dividendo.", f"gc_dg_{t}", 5, 0.5, "%.1f")
    return out


def _single_inputs(ctx: dict, d: pr.Defaults, sig: str, adj: bool) -> dict:
    t = ctx["ticker"]
    with st.container(key="gc_inputs"):
        show('<div class="gc-title">Entradas de proyección</div>')
        out = _shared_inputs(ctx, d, sig, ctx["toggles"])
        if adj:
            left, right = st.columns([3, 2], vertical_alignment="center")
            left.markdown('<span class="gc-label">Crecimiento del EPS (%)</span>', unsafe_allow_html=True)
            right.markdown(
                '<div style="color:#4ADE80;font-size:12.8px;font-weight:500;text-align:center">Por año ↓</div>',
                unsafe_allow_html=True,
            )
            out["growth"] = _num(st.session_state.get(f"gc_growth_{t}", d.growth))
            st.session_state.setdefault(f"gc_growth_{t}", d.growth)
        else:
            out["growth"] = _field("Crecimiento (%)", "Crecimiento anual esperado del EPS.", f"gc_growth_{t}", d.growth)
        out["pe"] = _field("P/E futuro", "Múltiplo con el que se valorará el EPS al final.", f"gc_pe_{t}", d.pe, 0.5)
    return out


def _case_cards(ctx: dict, d: pr.Defaults, years: int) -> dict[str, dict]:
    """Tres tarjetas de escenario (probabilidad, crecimiento y P/E)."""
    t = ctx["ticker"]
    base_g, base_pe = d.growth, _num(d.pe, 20.0)
    defaults = {
        "Base": (50, base_g, base_pe),
        "Bear": (25, round(base_g * 0.5, 1), round(base_pe * 0.8, 1)),
        "Bull": (25, round(base_g * 1.5, 1), round(base_pe * 1.2, 1)),
    }
    out: dict[str, dict] = {}
    top = st.columns(2)
    with top[0]:
        _metrics_card(d)
    bottom = st.columns(2)
    slots = {"Base": top[1], "Bear": bottom[0], "Bull": bottom[1]}
    for name, col in slots.items():
        prob0, g0, pe0 = defaults[name]
        with col, st.container(key=f"gc_case_{name.lower()}"):
            color = CASE_COLORS[name]
            show(f'<div class="gc-title" style="color:{color}">{CASE_NAMES[name]}</div>')
            prob = _field(
                "Probabilidad (%)",
                "Las tres probabilidades deben sumar 100.",
                f"gc_prob_{name}_{t}",
                prob0,
                5.0,
                "%.0f",
            )
            g = _field("Crecimiento (%)", "Crecimiento anual esperado del EPS.", f"gc_g_{name}_{t}", g0)
            pe = _field("P/E futuro", "Múltiplo final.", f"gc_pe_{name}_{t}", pe0, 0.5)
            out[name] = {"prob": prob, "growth": g, "pe": pe}
    return out


def _growth_by_year(ctx: dict, base_growth: float, years: int) -> list[float]:
    """Tarjeta con un crecimiento distinto por año (gráfico + una entrada por año)."""
    t = ctx["ticker"]
    with st.container(key="gc_growth_year"):
        st.markdown("**Crecimiento del EPS por año (%)**")
        values = []
        cols = st.columns(years)
        for y, col in enumerate(cols, start=1):
            key = f"gc_gy_{t}_{y}"
            st.session_state.setdefault(key, _num(base_growth))
            with col:
                values.append(float(st.number_input(f"A{y}", key=key, step=0.5, format="%.1f")))
        fig = go.Figure(
            go.Scatter(
                x=[f"Año {y}" for y in range(1, years + 1)],
                y=values,
                mode="lines+markers",
                line=dict(color=GREEN, width=2),
                marker=dict(size=8, color=GREEN),
                fill="tozeroy",
                fillcolor="rgba(76,175,80,0.1)",
            )
        )
        fig.update_layout(
            height=200,
            margin=dict(t=10, b=10, l=10, r=10),
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font=dict(color="#E0E0E0", size=11),
        )
        fig.update_yaxes(ticksuffix="%", gridcolor="rgba(255,255,255,0.15)")
        fig.update_xaxes(gridcolor="rgba(255,255,255,0.15)")
        st.plotly_chart(fig, width="stretch")
    return values


def _tile(css: str, label: str, value: str, sub: str = "") -> str:
    extra = f'<div class="sub">{sub}</div>' if sub else ""
    return f'<div class="gc-tile {css}"><div class="lab">{label}</div><div class="val">{value}</div>{extra}</div>'


def _tiles(res: pr.Result, weighted_mode: bool, mos_on: bool) -> str:
    """Cuatro casillas de resultado. En modo ponderado con margen de seguridad muestran el valor previo."""
    show_pre = weighted_mode and mos_on
    pre_price = f"({usd_html(res.projected_price_pre_mos)} antes del margen)" if show_pre else ""
    pre_annual = f"({res.pre_mos_annual_return * 100:.1f}% antes del margen)" if show_pre else ""
    pre_total = f"({res.pre_mos_total_return * 100:.1f}% antes del margen)" if show_pre else ""
    return (
        '<div class="gc-tiles">'
        + _tile("", "EPS proyectado", usd_html(res.projected_eps))
        + _tile("price", "Precio proyectado", usd_html(res.projected_price), pre_price)
        + _tile("annual", "Retorno anual", f"{res.annual_return * 100:.1f}%", pre_annual)
        + _tile("hl", "Retorno total", f"{res.total_return * 100:.1f}%", pre_total)
        + "</div>"
    )


def _results(
    res: pr.Result,
    weighted_mode: bool,
    p: pr.Params,
    scenarios: dict[str, pr.Result] | None,
    probs: dict[str, float] | None,
) -> None:
    with st.container(key="gc_results"):
        show(f'<div class="gc-title">{"Resultado ponderado" if weighted_mode else "Resultado de la proyección"}</div>')
        show(_tiles(res, weighted_mode, p.mos > 0))
        if p.dividend > 0:
            show(
                f'<div class="gc-bar">Dividendos totales: {usd_html(res.dividends)}/acción · '
                f"Retorno con dividendos: {res.return_incl_dividends * 100:.1f}%</div>"
            )
        if scenarios and probs:
            cols = st.columns(3)
            tints = {
                "Bear": "background:rgb(61,40,38);border:1px solid rgb(99,55,52)",
                "Base": "background:rgb(36,50,61);border:1px solid rgb(47,76,99)",
                "Bull": "background:rgb(41,53,41);border:1px solid rgb(57,82,58)",
            }
            for col, name in zip(cols, ("Bear", "Base", "Bull"), strict=True):
                r = scenarios[name]
                neg = " neg" if r.annual_return < 0 else ""
                with col:
                    show(
                        f'<div class="gc-scn" style="{tints[name]}"><div class="n">{CASE_NAMES[name].upper()} '
                        f'({probs[name]:.0f}%)</div><div class="p">{usd_html(r.projected_price, 0)}</div>'
                        f'<div class="a{neg}">{r.annual_return * 100:.1f}% anual</div></div>'
                    )


# ───────────────────────── gráfico ─────────────────────────
def _chart(name: str, ticker: str, years: int, lines: list[dict], badge_mode: str, show_eps: bool) -> None:
    base = date.today().year
    labels = [f"T4<br>{base + i}" for i in range(years + 1)]
    cats = [f"T4 {base + i}" for i in range(years + 1)]
    fig = go.Figure()
    tops: list[float] = []
    for ln in lines:
        fig.add_trace(
            go.Scatter(
                x=cats,
                y=ln["price"],
                name=ln["name"],
                mode="lines+markers",
                customdata=ln["eps"],
                line=dict(color=ln["color"], width=ln["width"], shape="spline", smoothing=0.3),
                marker=dict(size=ln["marker"], color=ln["color"]),
                hovertemplate="%{x}<br>Precio: $%{y:,.2f}<br>EPS: $%{customdata:,.2f}<extra>" + ln["name"] + "</extra>",
            )
        )
        tops += ln["price"]
        if badge_mode == "Apagado" or (badge_mode == "Ponderado" and not ln["main"]):
            continue
        for i, (xc, v) in enumerate(zip(cats, ln["price"], strict=True)):
            text = f"${v:,.0f}" + (f" · EPS {ln['eps'][i]:,.2f}" if show_eps else "")
            fig.add_annotation(
                x=xc,
                y=v,
                text=text,
                showarrow=False,
                yshift=24,
                bgcolor="rgba(0,0,0,0.85)",
                borderpad=4,
                font=dict(color="#FFFFFF", size=14, family="system-ui, sans-serif"),
            )
    lo, hi = min(tops), max(tops)
    fig.update_layout(
        height=430,
        margin=dict(t=48 if len(lines) > 1 else 24, b=70, l=10, r=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        showlegend=len(lines) > 1,
        hovermode="closest",
        legend=dict(orientation="h", x=0.5, xanchor="center", y=1.12, font=dict(size=14, color="#E0E0E0")),
        hoverlabel=dict(bgcolor="#1F1F1F", bordercolor="#333333", font=dict(color="#FFFFFF")),
    )
    fig.update_xaxes(
        tickmode="array",
        tickvals=cats,
        ticktext=labels,
        gridcolor="rgba(255,255,255,0.15)",
        tickfont=dict(size=15, color="#E0E0E0", family="Helvetica Neue, Helvetica, Arial"),
    )
    fig.update_yaxes(
        side="right",
        tickprefix="$",
        tickformat=",.0f",
        gridcolor="rgba(255,255,255,0.15)",
        range=[lo * 0.85, hi * 1.2],
        nticks=6,
        tickfont=dict(size=15, color=GREEN, family="Helvetica Neue, Helvetica, Arial"),
    )
    with st.container(key="gc_chart"):
        show(
            '<div class="gc-chart-title"><div>'
            f'<div class="gc-logo">{html.escape(ticker[:2])}</div><div class="gc-divider"></div>'
            f'<div><div class="t">Precio proyectado de la acción</div><div class="c">{html.escape(name)}</div>'
            f'<div class="k">{html.escape(ticker)}</div></div></div></div>'
        )
        st.plotly_chart(fig, width="stretch")


# ───────────────────────── página ─────────────────────────
def growth_view():
    inject_growth_css()
    ctx = _toolbar()
    if ctx is None:
        return
    data, ticker = ctx["data"], ctx["ticker"]
    if ctx.get("note"):
        st.info(ctx["note"], icon=":material/swap_horiz:")
    eps_type = ctx["eps_type"]
    sig = "-".join(sorted(eps_type)) or "gaap"
    d = pr.defaults(data, tuple(eps_type))
    if not _ok(d.price):
        st.warning("No hay precio actual disponible para esta acción.", icon=":material/info:")
        return
    name = str(data.info.get("longName") or ticker)
    toggles, three = ctx["toggles"], ctx["case"] == "3 escenarios"

    left, right = st.columns([1, 1.2], gap="large")
    with left:
        _header(name, ticker, d.price)
        years = _slider()
        if three:
            shared = {}
            with st.container(key="gc_inputs"):
                show('<div class="gc-title">Entradas comunes</div>')
                shared = _shared_inputs(ctx, d, sig, toggles)
            cases = _case_cards(ctx, d, years)
            base_growth = cases["Base"]["growth"]
        else:
            col_a, col_b = st.columns(2)
            with col_a:
                _metrics_card(d)
            with col_b:
                single = _single_inputs(ctx, d, sig, toggles["adj"])
            shared, base_growth = single, single["growth"]

        by_year = _growth_by_year(ctx, base_growth, years) if toggles["adj"] else None

        def params(growth: float, pe: float, override: list[float] | None = None) -> pr.Params:
            return pr.Params(
                start_eps=shared["start"],
                current_price=d.price,
                growth=override or [growth] * years,
                future_pe=pe,
                mos=shared.get("mos", 0.0),
                dilution=shared.get("dil", 0.0),
                buybacks=shared.get("buy", 0.0),
                dividend=shared.get("dps", 0.0),
                dividend_growth=shared.get("dg", 0.0),
            )

        if three:
            scen = {
                n: pr.project(params(c["growth"], c["pe"], by_year if n == "Base" else None)) for n, c in cases.items()
            }
            probs = {n: c["prob"] for n, c in cases.items()}
            if abs(sum(probs.values()) - 100) > 0.01:
                st.warning(
                    f"Las probabilidades suman {sum(probs.values()):.0f}%, no 100%. Se normalizan para el cálculo."
                )
            result = pr.weighted(scen, probs)
            p_main = params(base_growth, cases["Base"]["pe"], by_year)
            _results(result, True, p_main, scen, probs)
        else:
            p_main = params(shared["growth"], shared["pe"], by_year)
            result, scen, probs = pr.project(p_main), None, None
            _results(result, False, p_main, None, None)

    with right:
        if three:
            lines = [
                dict(
                    name="Precio ponderado",
                    price=result.price,
                    eps=result.eps,
                    color=YELLOW,
                    width=3,
                    marker=7,
                    main=True,
                )
            ]
            for n in ("Bear", "Base", "Bull"):
                lines.append(
                    dict(
                        name=f"Precio {CASE_NAMES[n]}",
                        price=scen[n].price,
                        eps=scen[n].eps,
                        color=CASE_COLORS[n],
                        width=1,
                        marker=3,
                        main=False,
                    )
                )
        else:
            lines = [
                dict(
                    name="Precio proyectado",
                    price=result.price,
                    eps=result.eps,
                    color=GREEN,
                    width=3,
                    marker=6,
                    main=True,
                )
            ]
        _chart(name, ticker, years, lines, ctx["badges"], ctx["show_eps"])
        st.caption(
            "Las proyecciones son un ejercicio matemático con los supuestos que elijas, no una predicción. "
            + DISCLAIMER
        )

    if ctx["save"]:
        pr.save_projection(
            {
                "ticker": ticker,
                "años": years,
                "eps_inicial": round(shared["start"], 2),
                "crecimiento_%": round(base_growth, 1),
                "pe_futuro": round(shared.get("pe", p_main.future_pe), 1),
                "precio_proyectado": round(result.projected_price, 2),
                "retorno_anual_%": round(result.annual_return * 100, 1),
            }
        )
        st.toast("Proyección guardada")
