"""Detalle completo de una empresa: Métricas, Estimados y Resultados (contenido del cuadro emergente)."""

import pandas as pd
import streamlit as st

from quant.fundamentals import (
    BASIS_FY,
    BASIS_TTM,
    build_metrics,
    estimates_table,
    growth_forward,
    growth_previous,
    market_cap,
    ttm,
    valuation_table,
)
from ui.constants import C_ALT, C_NEG, C_POS, C_PRICE, C_VIOLET
from ui.format import esc, money, pct, ratio
from ui.htmltable import growth_cell, growth_table_html, number_table_html, show, table_html
from ui.widgets import pills
from views.fundamentals_charts import donut, estimate_vs_actual

RECOMMENDATION = {
    "strong_buy": "Compra fuerte",
    "buy": "Compra",
    "hold": "Mantener",
    "underperform": "Rendimiento inferior",
    "sell": "Venta",
}
NAN = float("nan")


def _num(info: dict, key: str) -> float:
    v = info.get(key)
    return float(v) if isinstance(v, int | float) else NAN


def _div(a: float, b: float) -> float:
    return a / b if b and b == b and a == a else NAN


def kv_card(title: str, rows: list[tuple[str, str]], help_text: str | None = None) -> None:
    """Tarjeta con pares etiqueta/valor."""
    with st.container(border=True):
        st.markdown(f"**{title}**", help=help_text)
        table = "| | |\n|:--|--:|\n" + "\n".join(f"| {label} | **{esc(value)}** |" for label, value in rows)
        st.markdown(table)


def growth_box(data, mode: str, compact: bool = False, basis_key: str = "fund_basis") -> None:
    """Tabla de crecimiento: histórico (promedio anual) o esperado por analistas."""
    basis = BASIS_FY  # sin datos de la SEC solo existe el año fiscal
    if mode == "Anterior" and not data.sec_ttm.empty:
        basis = pills(
            "Base",
            [BASIS_FY, BASIS_TTM],
            basis_key,
            BASIS_TTM,
            "Año fiscal: años cerrados de la empresa. 12 meses: los últimos 12 meses contra los de hace N años "
            "(solo ingresos y utilidad por acción).",
            hide_label=True,
        )
    tbl = growth_previous(data, basis) if mode == "Anterior" else growth_forward(data)
    show(growth_table_html(tbl.head(2) if compact else tbl))
    if mode == "Anterior" and basis == BASIS_TTM:
        end = data.sec_ttm.index[-1]
        st.caption(
            f"Últimos 12 meses (hasta {end:%d/%m/%Y}) contra los 12 meses de hace 1, 2, 3, 5 y 10 años, en promedio "
            "anual. Solo ingresos y utilidad por acción; las demás filas no se calculan con esta base."
        )
    elif mode == "Anterior":
        last_fy = data.income_a.index[-1].year if len(data.income_a) else "—"
        st.caption(
            f"Promedio anual con años fiscales cerrados (el último: {last_fy}); otras fuentes usan los últimos "
            "12 meses y por eso pueden diferir. "
            + ("" if len(data.sec_history) else "Solo hay ~4 años: 5A y 10A no están disponibles.")
        )
    else:
        st.caption("Crecimiento que esperan los analistas frente al mismo periodo del año anterior.")


def valuation_box(data, mode: str) -> None:
    """Múltiplos (con estimados) o expectativas de analistas."""
    if mode == "Múltiplos":
        show(number_table_html(valuation_table(data)))
        st.caption(
            "12M = últimos 12 meses · Próx. 12M = lo que se espera · los años con (est.) = estimados de analistas. "
            "P/E = precio ÷ utilidad · P/S = precio ÷ ventas · EV/EBITDA = valor de la empresa ÷ EBITDA."
        )
        return
    est = estimates_table(data, "A")
    rows = [
        ("EPS est.", [f'<span class="num">{esc(ratio(v, 2))}</span>' for v in est["EPS"]]),
        ("Crec. EPS", [growth_cell(float(v)) for v in est["EPS crec."]]),
        ("Ingresos est.", [f'<span class="num">{esc(money(v))}</span>' for v in est["Ingresos"]]),
        ("Crec. ingresos", [growth_cell(float(v)) for v in est["Ing. crec."]]),
        ("Analistas", [f'<span class="num">{ratio(v, 0)}</span>' for v in est["Analistas"]]),
    ]
    show(table_html(list(est["Periodo"]), rows, "label-bold"))
    st.caption("Lo que esperan los analistas para los próximos años fiscales.")


# ───────────────────────── Pestaña Métricas ─────────────────────────
def _metrics_tab(data) -> None:
    info, t = data.info, ttm(data)
    mq = build_metrics(data, "Q")
    price, mcap = _num(info, "currentPrice"), market_cap(data)
    net_debt = t["total_debt"] - t["cash"]
    ev = _num(info, "enterpriseValue")

    st.info(
        "**Cómo leer esto:** 12 meses = últimos doce meses reportados. Los porcentajes de crecimiento son el promedio "
        "anual. Los datos pueden tener retraso.",
        icon=":material/lightbulb:",
    )
    with st.container(border=True):
        st.markdown("**Fundamentales**")
        mode = pills("Fundamentales", ["Anterior", "Futuro"], "fund_d_growth", "Anterior", hide_label=True)
        growth_box(data, mode, basis_key="fund_d_basis")
    with st.container(border=True):
        st.markdown("**Valuación**")
        vmode = pills("Valuación", ["Múltiplos", "Expectativas"], "fund_d_val", "Múltiplos", hide_label=True)
        valuation_box(data, vmode)
        if vmode == "Múltiplos":
            peg_ntm = _div(
                _num(info, "forwardPE"),
                float(data.eps_est["growth"].get("+1y", NAN)) * 100 if "growth" in data.eps_est.columns else NAN,
            )
            r1, r2, r3 = st.columns(3)
            r1.metric("P/FCF", ratio(_div(mcap, t["fcf"])), help="Capitalización ÷ flujo de caja libre de 12 meses.")
            r2.metric("P/OCF", ratio(_div(mcap, t["ocf"])), help="Capitalización ÷ flujo de caja operativo.")
            r3.metric("P/Ingreso operativo", ratio(_div(mcap, t["operating_income"])))
            r4, r5, r6 = st.columns(3)
            dy = _num(info, "dividendYield")
            r4.metric(
                "Rendimiento por dividendo",
                pct(dy, 2) if dy == dy else "—",
                f"${_num(info, 'dividendRate'):,.2f} al año"
                if _num(info, "dividendRate") == _num(info, "dividendRate")
                else None,
                delta_color="off",
            )
            r5.metric(
                "PEG (12 meses)",
                ratio(_num(info, "trailingPegRatio")),
                help="P/E ÷ crecimiento. Cerca de 1 es razonable.",
            )
            r6.metric("PEG (próx. 12 meses)", ratio(peg_ntm))

    left, right = st.columns(2)
    with left:
        kv_card(
            "Márgenes (12 meses)",
            [
                ("Margen bruto", pct(_div(t["gross_profit"], t["revenue"]) * 100)),
                ("Margen EBITDA", pct(_div(t["ebitda"], t["revenue"]) * 100)),
                ("Margen operativo", pct(_div(t["operating_income"], t["revenue"]) * 100)),
                ("Margen neto", pct(_div(t["net_income"], t["revenue"]) * 100)),
                ("Margen de flujo libre", pct(_div(t["fcf"], t["revenue"]) * 100)),
                ("Conversión de caja (FCF ÷ utilidad)", pct(_div(t["fcf"], t["net_income"]) * 100)),
            ],
        )
        roe, roa = _num(info, "returnOnEquity"), _num(info, "returnOnAssets")
        shares_yoy = mq["shares"].pct_change(4, fill_method=None).iloc[-1] * 100 if len(mq) > 4 else NAN
        kv_card(
            "Retornos y apalancamiento",
            [
                ("ROE", pct(roe * 100)),
                ("ROA", pct(roa * 100)),
                ("ROIC (anualizado)", pct(float(mq["roic"].dropna().iloc[-1]) if mq["roic"].notna().any() else NAN)),
                ("Deuda neta", money(net_debt)),
                ("Deuda neta ÷ EBITDA", ratio(_div(net_debt, t["ebitda"]), 1, "x")),
                ("Cobertura de intereses", ratio(_div(t["ebit"], float(mq["interest_expense"].tail(4).sum())), 1, "x")),
                (
                    "Regla de 40",
                    ratio(float(mq["rule_of_40"].dropna().iloc[-1]) if mq["rule_of_40"].notna().any() else NAN, 0),
                ),
                ("Cambio en acciones (anual)", pct(shares_yoy, 1, True)),
                ("Ingreso por empleado", money(_div(t["revenue"], _num(info, "fullTimeEmployees")), 1)),
            ],
            "ROIC se calcula a partir del último trimestre.",
        )
        kv_card(
            "Balance",
            [
                ("Efectivo", money(t["cash"])),
                ("Deuda total", money(t["total_debt"])),
                ("Capital de trabajo", money(t["current_assets"] - t["current_liab"])),
                ("Deuda ÷ patrimonio", ratio(_div(t["total_debt"], t["equity"]), 2)),
                ("Razón corriente", ratio(_div(t["current_assets"], t["current_liab"]), 2)),
                (
                    "Valor en libros por acción",
                    f"${_num(info, 'bookValue'):,.2f}" if _num(info, "bookValue") == _num(info, "bookValue") else "—",
                ),
                ("Efectivo ÷ deuda", ratio(_div(t["cash"], t["total_debt"]), 2)),
                ("Efectivo como % de la capitalización", pct(_div(t["cash"], mcap) * 100)),
                ("Valor de la empresa (EV)", money(ev)),
            ],
        )
    with right:
        dy = _num(info, "dividendYield")
        kv_card(
            "Dividendos",
            [
                ("Rendimiento por dividendo", pct(dy, 2)),
                (
                    "Dividendo anual por acción",
                    f"${_num(info, 'dividendRate'):,.2f}"
                    if _num(info, "dividendRate") == _num(info, "dividendRate")
                    else "—",
                ),
                ("Pago sobre utilidad", pct(_num(info, "payoutRatio") * 100)),
                ("Pago sobre flujo libre", pct(_div(t["dividends"], t["fcf"]) * 100)),
            ],
        )
        kv_card(
            "Uso del capital",
            [
                ("Compensación en acciones (% ingresos)", pct(_div(t["sbc"], t["revenue"]) * 100)),
                ("Compensación en acciones (% utilidad)", pct(_div(t["sbc"], t["net_income"]) * 100)),
                ("Efectivo ÷ deuda", ratio(_div(t["cash"], t["total_debt"]), 2)),
                ("Efectivo como % de la capitalización", pct(_div(t["cash"], mcap) * 100)),
                ("Rendimiento de flujo libre", pct(_div(t["fcf"], mcap) * 100)),
            ],
        )
        _targets_card(info, price)
        kv_card(
            "Empresa",
            [
                ("Sector", info.get("sector", "—")),
                ("Industria", info.get("industry", "—")),
                ("País", info.get("country", "—")),
                (
                    "Empleados",
                    f"{_num(info, 'fullTimeEmployees'):,.0f}"
                    if _num(info, "fullTimeEmployees") == _num(info, "fullTimeEmployees")
                    else "—",
                ),
                ("Capitalización", money(mcap, 2)),
                ("Sitio web", info.get("website", "—")),
            ],
        )

    _breakdown(t)


def _targets_card(info: dict, price: float) -> None:
    low, high = _num(info, "fiftyTwoWeekLow"), _num(info, "fiftyTwoWeekHigh")
    t_low, t_mean, t_high = _num(info, "targetLowPrice"), _num(info, "targetMeanPrice"), _num(info, "targetHighPrice")
    with st.container(border=True):
        st.markdown("**Precio y objetivos de analistas**")
        if low == low and high == high and high > low and price == price:
            st.caption(
                f"Rango de 52 semanas: {esc(money(low, 2))} – {esc(money(high, 2))} · "
                f"{pct((price / high - 1) * 100, 1, True)} del máximo"
            )
            st.progress(min(max((price - low) / (high - low), 0.0), 1.0))
        if t_low == t_low and t_high == t_high and t_high > t_low and price == price:
            st.caption(
                f"Precio objetivo de analistas: {esc(money(t_low, 2))} – {esc(money(t_high, 2))} "
                f"({_num(info, 'numberOfAnalystOpinions'):.0f} analistas)"
            )
            st.progress(
                min(max((t_mean - t_low) / (t_high - t_low), 0.0), 1.0),
                text=f"Objetivo promedio {esc(money(t_mean, 2))}",
            )
        rows = [
            (
                "Potencial implícito",
                pct((t_mean / price - 1) * 100, 1, True) if t_mean == t_mean and price == price else "—",
            ),
            ("Objetivo mediano", money(_num(info, "targetMedianPrice"), 2)),
            ("Recomendación", RECOMMENDATION.get(str(info.get("recommendationKey", "")), "—")),
        ]
        st.markdown("| | |\n|:--|--:|\n" + "\n".join(f"| {a} | **{esc(b)}** |" for a, b in rows))


def _breakdown(t: dict) -> None:
    st.markdown("**Desglose visual** (últimos 12 meses)")
    rev = t["revenue"]
    items = [
        (
            "Efectivo vs. deuda",
            ratio(_div(t["cash"], t["total_debt"]), 1, "x"),
            [("Efectivo", t["cash"], C_POS), ("Deuda", t["total_debt"], C_NEG)],
        ),
        (
            "Margen neto",
            pct(_div(t["net_income"], rev) * 100, 0),
            [("Utilidad neta", t["net_income"], C_PRICE), ("Resto de ingresos", rev - t["net_income"], "#6b7280")],
        ),
        (
            "Utilidad vs. compensación en acciones",
            pct(_div(t["sbc"], t["net_income"]) * 100, 0),
            [("Compensación", t["sbc"], C_ALT), ("Resto de la utilidad", t["net_income"] - t["sbc"], "#6b7280")],
        ),
        (
            "Margen bruto",
            pct(_div(t["gross_profit"], rev) * 100, 0),
            [("Utilidad bruta", t["gross_profit"], C_VIOLET), ("Costo de ventas", rev - t["gross_profit"], "#6b7280")],
        ),
        (
            "Margen de flujo libre",
            pct(_div(t["fcf"], rev) * 100, 0),
            [("Flujo libre", t["fcf"], "#14b8a6"), ("Resto de ingresos", rev - t["fcf"], "#6b7280")],
        ),
        (
            "Recompras vs. compensación en acciones",
            ratio(_div(t["buybacks"], t["sbc"]) * 100, 0, "%"),
            [("Recompras", t["buybacks"], C_POS), ("Compensación", t["sbc"], C_ALT)],
        ),
    ]
    for row in range(0, len(items), 3):
        for col, (title, text, parts) in zip(st.columns(3), items[row : row + 3], strict=False):
            with col.container(border=True):
                st.plotly_chart(donut(title, text, parts), width="stretch")
                st.caption("Verde/azul/violeta: la parte que cuenta; gris: el resto.")


# ───────────────────────── Pestaña Estimados ─────────────────────────
def _estimates_tab(data) -> None:
    freq_label = pills("Estimados", ["Trimestral", "Anual"], "fund_d_est", "Trimestral", hide_label=True)
    est = estimates_table(data, "Q" if freq_label == "Trimestral" else "A")
    view = pd.DataFrame(
        {
            "EPS est.": est["EPS"],
            "Rango EPS": [
                f"{lo:.2f} – {hi:.2f}" if lo == lo else "—"
                for lo, hi in zip(est["EPS mín"], est["EPS máx"], strict=True)
            ],
            "Crec. EPS": est["EPS crec."],
            "Ingresos est.": est["Ingresos"].map(money),
            "Rango ingresos": [
                f"{money(lo)} – {money(hi)}" if lo == lo else "—"
                for lo, hi in zip(est["Ing. mín"], est["Ing. máx"], strict=True)
            ],
            "Crec. ingresos": est["Ing. crec."],
            "Analistas": est["Analistas"],
        },
        index=est["Periodo"],
    )
    st.dataframe(
        view.style.format(
            {"EPS est.": "${:,.2f}", "Crec. EPS": "{:+.1%}", "Crec. ingresos": "{:+.1%}", "Analistas": "{:.0f}"},
            na_rep="—",
        ),
        width="stretch",
    )
    st.caption(
        "Hay estimados para los próximos 2 trimestres y 2 años; el crecimiento compara contra el "
        "mismo periodo "
        "del año anterior."
    )
    st.markdown("**EPS: estimado vs. real (trimestral)**")
    fig = estimate_vs_actual(data.eps_hist)
    if fig is None:
        st.info("No hay historial de resultados de esta empresa.")
    else:
        st.plotly_chart(fig, width="stretch")
        st.caption(
            "Círculo hueco = lo que esperaban los analistas. Punto verde = la empresa lo superó, rojo = falló. "
            "El último círculo hueco sin punto es el próximo reporte."
        )
    st.caption("No hay historial de estimados de ingresos, por eso no hay gráfico equivalente para ingresos.")


# ───────────────────────── Pestaña Resultados ─────────────────────────
def _earnings_tab(data) -> None:
    h = data.eps_hist
    if h.empty:
        st.info("No hay historial de resultados de esta empresa.")
        return
    done = h.dropna(subset=["actual", "estimate"])
    upcoming = h[h["actual"].isna()]
    if len(upcoming):
        expected = upcoming["estimate"].iloc[-1]
        expected_text = "—" if expected != expected else f"${expected:,.2f}"
        st.info(
            f"**Próximo reporte:** {upcoming.index[-1]:%d/%m/%Y} · EPS esperado {esc(expected_text)}",
            icon=":material/event:",
        )
    if len(done):
        beats = int((done["actual"] >= done["estimate"]).sum())
        c1, c2, c3 = st.columns(3)
        c1.metric(
            "Trimestres que superó lo esperado",
            f"{beats} de {len(done)}",
            help="Cuántas veces el EPS real fue igual o mayor al estimado.",
        )
        c2.metric(
            "Sorpresa promedio",
            pct(float(done["surprise"].mean()), 1, True),
            help="Diferencia promedio entre el EPS real y el estimado.",
        )
        c3.metric("Último trimestre", pct(float(done["surprise"].iloc[-1]), 1, True))
        table = done.sort_index(ascending=False).rename(
            columns={"estimate": "EPS estimado", "actual": "EPS real", "surprise": "Sorpresa (%)"}
        )
        table.index = table.index.strftime("%d/%m/%Y")
        table.index.name = "Fecha del reporte"
        st.dataframe(
            table.style.format(
                {"EPS estimado": "${:,.2f}", "EPS real": "${:,.2f}", "Sorpresa (%)": "{:+.1f}%"}, na_rep="—"
            ),
            width="stretch",
        )
        st.caption(
            "Una empresa que supera seguido lo esperado suele tener analistas conservadores; "
            "no garantiza que la acción suba."
        )


def render_detail(data) -> None:
    t1, t2, t3 = st.tabs(["📊 Métricas", "🔮 Estimados", "📅 Resultados"])
    with t1:
        _metrics_tab(data)
    with t2:
        _estimates_tab(data)
    with t3:
        _earnings_tab(data)
