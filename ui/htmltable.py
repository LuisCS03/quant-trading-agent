"""Tablas HTML de la ficha de fundamentales (insignias de color según el crecimiento)."""

import html
import math

import streamlit as st

from ui.format import ratio


def _bad(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


def growth_class(v: float) -> str:
    """Color de la insignia: ≥20% verde, 12-20% lima, 7-12% ámbar, <7% naranja, negativo rojo."""
    if _bad(v):
        return "b-na"
    if v < 0:
        return "b-r"
    if v >= 0.20:
        return "b-g1"
    if v >= 0.12:
        return "b-g2"
    return "b-y" if v >= 0.07 else "b-o"


def growth_cell(v: float) -> str:
    if _bad(v):
        return '<span class="b-na">—</span>'
    return f'<span class="badge {growth_class(v)}">{v * 100:+.0f}%</span>'


def table_html(headers: list[str], rows: list[tuple[str, list[str]]], label_class: str) -> str:
    head = "".join(f"<th>{html.escape(h)}</th>" for h in [""] + headers)
    body = "".join(
        f'<tr><td class="{label_class}">{html.escape(label)}</td>' + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"
        for label, cells in rows
    )
    return (
        f'<div class="fund-scroll"><table class="fund-table"><thead><tr>{head}</tr></thead>'
        f"<tbody>{body}</tbody></table></div>"
    )


def growth_table_html(df) -> str:
    """`df`: filas = partidas, columnas = periodos, valores = crecimiento (0.14 = +14%)."""
    rows = [(str(idx).upper(), [growth_cell(float(v)) for v in row]) for idx, row in df.iterrows()]
    return table_html([str(c) for c in df.columns], rows, "label")


def number_table_html(df, decimals: int = 1) -> str:
    """`df`: filas = múltiplos, columnas = periodos; números en negrita."""
    rows = [
        (str(idx), [f'<span class="num">{ratio(float(v), decimals)}</span>' for v in row]) for idx, row in df.iterrows()
    ]
    return table_html([str(c) for c in df.columns], rows, "label-bold")


def show(html_text: str) -> None:
    st.markdown(html_text, unsafe_allow_html=True)
