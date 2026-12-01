"""Gráficos de la ficha de fundamentales, según DESIGN_SYSTEM_DASHBOARD.md (sección 4.10)."""

import numpy as np
import pandas as pd
import plotly.graph_objects as go

# Paleta de series: (relleno tono 400, borde tono 500)
PALETTE = {
    "blue": ("#60A5FA", "#3B82F6"),
    "amber": ("#FBBF24", "#F59E0B"),
    "emerald": ("#34D399", "#10B981"),
    "red": ("#F87171", "#EF4444"),
    "pink": ("#F472B6", "#EC4899"),
    "violet": ("#A78BFA", "#8B5CF6"),
    "cyan": ("#22D3EE", "#06B6D4"),
    "orange": ("#FB923C", "#F97316"),
}
ACCENT = "#4ADE80"
AXIS, GRID = "#999999", "#333333"
GROWTH_MODES = {"Apagado": None, "vs. periodo anterior": "prev", "vs. mismo periodo del año anterior": "yoy"}
Series = tuple[str, str, str]  # (columna, nombre, color de la paleta)


def period_label(ts: pd.Timestamp, freq: str) -> str:
    return f"T{(ts.month - 1) // 3 + 1} {ts:%y}" if freq == "Q" else f"{ts.year}"


# ── base común ──
def style_axes(fig: go.Figure) -> None:
    """Fondo transparente, eje Y a la derecha, sin líneas de eje y tooltip oscuro."""
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=AXIS, size=11),
        hoverlabel=dict(bgcolor="#1F1F1F", bordercolor=GRID, font=dict(color="#FFFFFF")),
    )
    fig.update_xaxes(showline=False, showgrid=False)
    fig.update_yaxes(side="right", showline=False, gridcolor=GRID, gridwidth=1, zeroline=True, zerolinecolor=GRID)


def _frame(fig: go.Figure, title: str, legend: bool) -> go.Figure:
    """Tarjeta de 320px: título centrado 14px/700 #CCC, leyenda arriba solo con varias series."""
    fig.update_layout(
        height=288,
        margin=dict(t=96 if legend else 44, b=8, l=8, r=8),
        title=dict(
            text=title,
            x=0.5,
            xanchor="center",
            y=0.97,
            yanchor="top",
            yref="container",
            font=dict(size=14, color="#CCCCCC"),
        ),
        showlegend=legend,
        legend=dict(
            orientation="h",
            x=0.5,
            xanchor="center",
            y=1.0,
            yanchor="bottom",
            font=dict(size=12, color="#BBBBBB"),
            bgcolor="rgba(0,0,0,0)",
        ),
        hovermode="x unified",
    )
    style_axes(fig)
    return fig


def _xaxis(fig: go.Figure, labels: list[str], one_line: bool = False) -> None:
    """Etiquetas en dos líneas (trimestre arriba, año abajo); una de cada dos si hay muchas."""
    step = 1 if len(labels) <= 6 else 2
    shown = labels[::step]
    text = shown if one_line else [lab.replace(" ", "<br>", 1) for lab in shown]
    fig.update_xaxes(
        tickmode="array", tickvals=shown, ticktext=text, tickangle=0, categoryorder="array", categoryarray=labels
    )


def _yaxis(fig: go.Figure, unit: str, top: float) -> None:
    decimals = ",.0f" if top >= 100 else ",.1f"
    fmt = {
        "B": dict(tickprefix="$", ticksuffix="B", tickformat=decimals),
        "n": dict(ticksuffix="B", tickformat=",.1f"),
        "$": dict(tickprefix="$", tickformat=",.2f"),
        "%": dict(ticksuffix="%", tickformat=",.1f"),
        "x": dict(tickformat=",.2f"),
    }[unit]
    fig.update_yaxes(nticks=8, tickfont=dict(size=11, color=AXIS), **fmt)


def _scale(s: pd.Series, unit: str) -> pd.Series:
    return s / 1e9 if unit in ("B", "n") else s


# ── barras ──
def bars(
    m: pd.DataFrame,
    freq: str,
    title: str,
    series: list[Series],
    unit: str = "B",
    est: pd.DataFrame | None = None,
    growth: str | None = None,
    from_zero: bool = True,
    tight: bool = False,
):
    """Barras simples (una serie, sin leyenda) o agrupadas (varias, con leyenda arriba).

    `est` (columnas label y value) agrega la proyección de analistas a la PRIMERA serie: barras claras después de
    una línea punteada. Con `growth` la variación % también incluye las proyecciones."""
    lag = {"prev": 1, "yoy": 4 if freq == "Q" else 1}.get(growth)
    shown_unit = "%" if lag else unit
    labels = [period_label(i, freq) for i in m.index]
    est_labels = [] if est is None else list(est["label"])
    has_est = est is not None and est["value"].notna().any()
    n_actual = len(labels)
    fig = go.Figure()
    top, bottom = 0.0, 0.0
    for n, (col, name, color) in enumerate(series):
        raw = m[col].reset_index(drop=True)
        if n == 0 and has_est:
            raw = pd.concat([raw, est["value"].reset_index(drop=True)], ignore_index=True)
        s = raw.pct_change(lag, fill_method=None) * 100 if lag else _scale(raw, unit)
        if not s.iloc[:n_actual].notna().any() and not (n == 0 and has_est and s.iloc[n_actual:].notna().any()):
            continue
        fill, border = PALETTE[color]
        x = labels + est_labels if len(s) > n_actual else labels
        marker = dict(color=fill, line=dict(color=border, width=1), cornerradius=2)
        if len(s) > n_actual:
            # proyección: relleno más claro (la barra real queda intacta)
            marker["opacity"] = [1.0] * n_actual + [0.45] * (len(s) - n_actual)
        fig.add_trace(
            go.Bar(x=x, y=s.values, name=name, marker=marker, hovertemplate="%{y:,.2f}<extra>" + name + "</extra>")
        )
        valid = s.dropna()
        if len(valid):
            top, bottom = max(top, float(valid.max())), min(bottom, float(valid.min()))
    if not fig.data:
        return None
    multi = len(fig.data) > 1
    all_labels = labels + (est_labels if has_est else [])
    _frame(fig, title, legend=multi)
    fig.update_layout(barmode="group", bargap=0.0 if tight else (0.2 if multi else 0.1), bargroupgap=0.05)
    _xaxis(fig, all_labels, one_line=tight)
    _yaxis(fig, shown_unit, top)
    if has_est:  # línea punteada entre lo reportado y lo proyectado
        edge = n_actual - 0.5
        fig.add_shape(
            type="line",
            xref="x",
            yref="paper",
            x0=edge,
            x1=edge,
            y0=0,
            y1=1,
            line=dict(color=AXIS, width=1, dash="dash"),
        )
    if not from_zero and bottom >= 0:
        fig.update_yaxes(range=[bottom * 0.9, top * 1.05])
    return fig


# ── líneas ──
def lines(
    m: pd.DataFrame,
    freq: str,
    title: str,
    series: list[Series],
    unit: str = "%",
    points: bool = True,
    legend: bool = True,
    dual: bool = False,
):
    """Líneas de 2px suavizadas. `dual`: la segunda serie va en un eje derecho propio."""
    labels = [period_label(i, freq) for i in m.index]
    fig = go.Figure()
    tops = []
    for n, (col, name, color) in enumerate(series):
        if not m[col].notna().any():
            continue
        fill, _ = PALETTE[color]
        fig.add_trace(
            go.Scatter(
                x=labels,
                y=m[col].values,
                name=name,
                mode="lines+markers" if points else "lines",
                line=dict(color=fill, width=2, shape="spline", smoothing=0.35),
                marker=dict(size=6, color=fill),
                connectgaps=True,
                yaxis="y2" if dual and n == 1 else "y",
            )
        )
        tops.append(float(m[col].max()))
    if not fig.data:
        return None
    _frame(fig, title, legend=legend and len(fig.data) > 1)
    _xaxis(fig, labels)
    _yaxis(fig, unit, max(tops))
    if dual and len(fig.data) > 1:
        fig.update_layout(
            yaxis=dict(
                side="left",
                title=dict(text=series[0][1], font=dict(size=10, color=AXIS)),
                showgrid=True,
                gridcolor=GRID,
            ),
            yaxis2=dict(
                side="right",
                overlaying="y",
                title=dict(text=series[1][1], font=dict(size=10, color=AXIS)),
                showgrid=False,
                ticksuffix="%",
                tickformat=",.0f",
                tickfont=dict(size=11, color=AXIS),
            ),
        )
    return fig


# ── catálogo de las 25 tarjetas (orden del documento de diseño) ──
def business_specs(m, freq, est_rev, est_eps, est_ni, growth):
    """Lista de (figura, explicación) de los 25 gráficos de negocio."""
    g = growth
    return [
        (
            bars(m, freq, "Ingresos", [("revenue", "Ingresos", "blue")], est=est_rev, growth=g),
            "Lo que vende la empresa. Lo ideal es que crezca de forma sostenida.",
        ),
        (
            bars(m, freq, "Utilidad por acción (EPS)", [("eps", "EPS", "amber")], "$", est_eps, g),
            "La ganancia que le toca a cada acción. Si sube, la empresa gana más por cada acción que posees.",
        ),
        (
            bars(m, freq, "Flujo de caja libre", [("fcf", "FCF", "emerald")], growth=g),
            "El dinero que queda después de pagar la operación y las inversiones. "
            "Es lo que puede repartir o reinvertir.",
        ),
        (
            lines(
                m,
                freq,
                "Márgenes",
                [
                    ("gross_margin", "Margen bruto", "blue"),
                    ("op_margin", "Margen operativo", "amber"),
                    ("net_margin", "Margen neto", "emerald"),
                ],
            ),
            "De cada 100 dólares que vende, cuánto se queda como ganancia. "
            "Márgenes estables o al alza son buena señal.",
        ),
        (
            bars(m, freq, "Utilidad bruta", [("gross_profit", "Utilidad bruta", "blue")], growth=g),
            "Ventas menos el costo directo de producir lo que vende.",
        ),
        (
            bars(m, freq, "EBIT", [("ebit", "EBIT", "red")], growth=g),
            "Ganancia del negocio antes de intereses e impuestos.",
        ),
        (
            bars(m, freq, "EBITDA", [("ebitda", "EBITDA", "pink")], growth=g),
            "Como el EBIT, pero sin contar depreciaciones: aproxima el dinero que genera el negocio.",
        ),
        (
            bars(m, freq, "Ingreso operativo", [("operating_income", "Ingreso operativo", "violet")], growth=g),
            "Ganancia del negocio principal después de los gastos de operar.",
        ),
        (
            bars(m, freq, "Utilidad neta", [("net_income", "Utilidad neta", "cyan")], est=est_ni, growth=g),
            "La ganancia final, después de todos los costos, intereses e impuestos.",
        ),
        (
            bars(m, freq, "Otros ingresos/gastos (neto)", [("other_income", "Otros", "red")]),
            "Partidas fuera del negocio principal (intereses, inversiones). Conviene que no pesen demasiado.",
        ),
        (
            bars(m, freq, "Flujo de caja operativo", [("ocf", "Flujo operativo", "red")], growth=g),
            "Dinero que genera el negocio en su operación diaria.",
        ),
        (
            bars(m, freq, "FCF por acción (12 meses)", [("fcf_ps", "FCF/acción", "emerald")], "$", from_zero=False)
            if "fcf_ps" in m
            else None,
            "Flujo libre de los últimos 12 meses dividido entre las acciones. Necesita 4 trimestres de historia.",
        ),
        (
            bars(
                m,
                freq,
                "Deuda vs. efectivo",
                [
                    ("lt_debt", "Deuda largo plazo", "blue"),
                    ("st_debt", "Deuda corto plazo", "amber"),
                    ("cash", "Efectivo", "emerald"),
                ],
            ),
            "Si el efectivo cubre bien la deuda, la empresa está holgada.",
        ),
        (
            bars(m, freq, "Acciones en circulación", [("shares", "Acciones", "orange")], "n", growth=g, tight=True),
            "Si baja con el tiempo, la empresa recompra sus acciones y tu parte del negocio crece.",
        ),
        (
            bars(m, freq, "Recompras de acciones", [("buybacks", "Recompras", "blue")], growth=g),
            "Dinero que gasta en comprar sus propias acciones.",
        ),
        (
            bars(m, freq, "Compensación en acciones", [("sbc", "Compensación en acciones", "pink")], growth=g),
            "Lo que paga a sus empleados en acciones. Es un costo real: diluye a los accionistas.",
        ),
        (
            bars(m, freq, "Dividendos", [("dividends", "Dividendos", "emerald")], growth=g),
            "Dinero que reparte a los accionistas.",
        ),
        (
            lines(
                m,
                freq,
                "Retornos (ROIC, ROE, ROA)",
                [("roe", "ROE", "amber"), ("roic", "ROIC", "blue"), ("roa", "ROA", "emerald")],
                points=False,
                legend=False,
            ),
            "Qué tan bien convierte el capital en ganancias (anualizado). Más alto es mejor.",
        ),
        (
            bars(
                m,
                freq,
                "Gastos: ventas, I+D y depreciación",
                [
                    ("sga", "Ventas y administración", "blue"),
                    ("rnd", "I+D", "amber"),
                    ("da", "Depreciación", "emerald"),
                ],
            ),
            "En qué gasta para operar: vender, investigar y desarrollar, y el desgaste de sus activos.",
        ),
        (
            bars(
                m,
                freq,
                "Inversión (CapEx) y gastos operativos",
                [("capex", "CapEx", "blue"), ("opex", "Gastos operativos", "amber")],
            ),
            "CapEx es lo que invierte en equipos y fábricas; los gastos operativos son el costo de operar.",
        ),
        (
            bars(
                m,
                freq,
                "Patrimonio vs. pasivos",
                [("equity", "Patrimonio", "blue"), ("liabilities", "Pasivos", "amber")],
            ),
            "Lo que es de los accionistas frente a lo que se debe.",
        ),
        (
            lines(
                m,
                freq,
                "Ratios de deuda",
                [("debt_equity", "Deuda/Patrimonio", "blue"), ("debt_assets", "Deuda/Activos (%)", "amber")],
                "x",
                dual=True,
            ),
            "Cuántas veces la deuda supera al patrimonio (izquierda) y qué parte de los activos es deuda "
            "(derecha). Menos es más seguro.",
        ),
        (
            lines(
                m,
                freq,
                "Liquidez",
                [("current_ratio", "Razón corriente", "emerald"), ("quick_ratio", "Razón rápida", "red")],
                "x",
            ),
            "Si está sobre 1, la empresa puede pagar sus deudas de corto plazo con lo que tiene a mano.",
        ),
        (
            bars(m, freq, "Ingresos diferidos", [("deferred_revenue", "Ingresos diferidos", "cyan")], growth=g),
            "Dinero cobrado por adelantado de servicios que aún no presta. Anticipa ventas futuras.",
        ),
        (
            bars(m, freq, "Inventario", [("inventory", "Inventario", "orange")], growth=g),
            "Mercancía almacenada. Si crece mucho más rápido que las ventas, puede haber problemas.",
        ),
    ]


def valuation_specs(v: pd.DataFrame, freq: str):
    """Múltiplos al cierre de cada periodo."""

    def line(col, title, name, color, unit, why):
        data = pd.DataFrame({col: v[col]}, index=v.index)
        return lines(data, freq, title, [(col, name, color)], unit, legend=False), why

    return [
        line(
            "pe",
            "P/E (precio ÷ utilidad)",
            "P/E",
            "blue",
            "x",
            "Cuántas veces las ganancias de 12 meses se paga por la acción en ese momento.",
        ),
        line("ps", "P/S (precio ÷ ventas)", "P/S", "amber", "x", "Cuántas veces las ventas se paga por la empresa."),
        line(
            "p_fcf",
            "P/FCF (precio ÷ flujo libre)",
            "P/FCF",
            "emerald",
            "x",
            "Cuántos años de flujo libre se pagan por la empresa.",
        ),
        line(
            "ev_ebitda",
            "EV/EBITDA",
            "EV/EBITDA",
            "violet",
            "x",
            "Valor de la empresa (incluida su deuda neta) entre lo que genera operativamente.",
        ),
        line(
            "fcf_yield",
            "Rendimiento de flujo libre",
            "FCF yield",
            "cyan",
            "%",
            "Flujo libre de 12 meses como % de lo que vale la empresa. Más alto = más barata.",
        ),
        line(
            "div_yield",
            "Rendimiento por dividendo",
            "Dividend yield",
            "pink",
            "%",
            "Dividendos de 12 meses como % de lo que vale la empresa.",
        ),
    ]


def kpi_specs(m: pd.DataFrame, freq: str):
    """KPIs financieros comunes (Yahoo no entrega KPIs propios de cada empresa)."""
    return [
        (
            bars(
                m,
                freq,
                "Conversión de caja (FCF ÷ utilidad neta)",
                [("fcf_conversion", "FCF/Utilidad", "emerald")],
                "%",
            ),
            "Qué parte de la utilidad contable se convierte en dinero real. Sobre 100% es excelente.",
        ),
        (
            lines(
                m,
                freq,
                "Compensación en acciones (% de ingresos y de utilidad)",
                [("sbc_pct_rev", "% de ingresos", "amber"), ("sbc_pct_ni", "% de utilidad neta", "pink")],
            ),
            "Cuánto del negocio se paga en acciones a empleados. Más alto diluye más a los accionistas.",
        ),
        (
            bars(m, freq, "Recompras ÷ compensación en acciones", [("buyback_vs_sbc", "Recompras/SBC", "blue")], "x"),
            "Si es mayor a 1, las recompras compensan la dilución de las acciones que se dan a empleados.",
        ),
        (
            lines(m, freq, "Margen de flujo libre", [("fcf_margin", "Margen FCF", "emerald")], legend=False),
            "Cuánto de cada dólar vendido queda como dinero libre.",
        ),
        (
            bars(m, freq, "Deuda neta ÷ EBITDA", [("net_debt_ebitda", "Deuda neta/EBITDA", "violet")], "x"),
            "Años de EBITDA que tomaría pagar la deuda neta. Bajo 2-3 suele ser cómodo; negativo = más caja que deuda.",
        ),
        (
            bars(
                m, freq, "Cobertura de intereses (EBIT ÷ intereses)", [("interest_coverage", "Cobertura", "amber")], "x"
            ),
            "Cuántas veces las ganancias cubren los intereses. Bajo 2-3 es una señal de riesgo.",
        ),
        (
            bars(m, freq, "Crecimiento de ingresos (anual)", [("rev_growth", "Crecimiento", "blue")], "%"),
            "Cuánto crecieron las ventas contra el mismo periodo del año anterior.",
        ),
        (
            lines(
                m, freq, "Regla de 40 (crecimiento + margen FCF)", [("rule_of_40", "Regla de 40", "cyan")], legend=False
            ),
            "Crecimiento de ingresos + margen de flujo libre. Sobre 40 se considera un negocio saludable.",
        ),
    ]


def estimate_vs_actual(eps_hist: pd.DataFrame) -> go.Figure | None:
    """Puntos de EPS estimado (círculo hueco) y real (verde si superó, rojo si falló)."""
    h = eps_hist.dropna(subset=["estimate"])
    if h.empty:
        return None
    labels = [f"{d:%b '%y}" for d in h.index]
    fig = go.Figure()
    for lab, row in zip(labels, h.itertuples(), strict=True):
        if row.actual == row.actual:
            fig.add_shape(type="line", x0=lab, x1=lab, y0=row.estimate, y1=row.actual, line=dict(color=GRID, width=1))
    fig.add_trace(
        go.Scatter(
            x=labels,
            y=h["estimate"],
            mode="markers",
            name="Estimado",
            marker=dict(symbol="circle-open", size=11, color=AXIS),
        )
    )
    done = h.dropna(subset=["actual"])
    beat = done["actual"] >= done["estimate"]
    for mask, name, color in ((beat, "Superó", ACCENT), (~beat, "Falló", "#EF4444")):
        sub = done[mask]
        fig.add_trace(
            go.Scatter(
                x=[f"{d:%b '%y}" for d in sub.index],
                y=sub["actual"],
                mode="markers",
                name=name,
                marker=dict(size=11, color=color),
            )
        )
    fig.update_layout(
        height=340, margin=dict(t=30, b=10, l=10, r=10), legend=dict(orientation="h", y=-0.15), hovermode="x unified"
    )
    style_axes(fig)
    fig.update_yaxes(tickprefix="$")
    return fig


def donut(title: str, value_text: str, parts: list[tuple[str, float, str]]) -> go.Figure:
    """Anillo con un texto al centro; `parts` = (nombre, valor, color)."""
    vals = [max(v, 0) if v == v else 0 for _, v, _ in parts]
    fig = go.Figure(
        go.Pie(
            labels=[p[0] for p in parts],
            values=vals if sum(vals) else [1, 0],
            marker=dict(colors=[p[2] for p in parts]),
            hole=0.72,
            sort=False,
            textinfo="none",
            hoverinfo="label+percent",
        )
    )
    fig.update_layout(
        height=210,
        margin=dict(t=30, b=0, l=0, r=0),
        showlegend=False,
        title=dict(text=title, font=dict(size=13, color="#CCCCCC"), x=0.5),
        annotations=[dict(text=value_text, x=0.5, y=0.5, showarrow=False, font=dict(size=20, color="#FFFFFF"))],
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    return fig


def price_chart(s: pd.Series) -> go.Figure:
    """Línea verde de 1.5px con área en degradado hacia abajo, sin cuadrícula y sin líneas de eje."""
    up = s.iloc[-1] >= s.iloc[0]
    line_color = ACCENT if up else "#F87171"
    rgb = "74,222,128" if up else "248,113,113"
    fig = go.Figure(
        go.Scatter(
            x=s.index,
            y=s.values,
            line=dict(color=line_color, width=1.5),
            fill="tozeroy",
            fillgradient=dict(type="vertical", colorscale=[[0, f"rgba({rgb},0)"], [1, f"rgba({rgb},0.35)"]]),
            hovertemplate="$%{y:,.2f}<extra></extra>",
        )
    )
    fig.update_layout(height=330, margin=dict(t=10, b=10, l=10, r=10), hovermode="x unified", showlegend=False)
    style_axes(fig)
    fig.update_yaxes(tickprefix="$", showgrid=False, range=[float(np.nanmin(s)) * 0.95, float(np.nanmax(s)) * 1.03])
    return fig
