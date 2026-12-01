"""Formato de números para mostrar en pantalla."""

import math


def esc(text: str) -> str:
    """Escapa '$': dos signos de dólar en un texto de Streamlit se leen como fórmula matemática."""
    return text.replace("$", "\\$")


def _bad(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


def money(v: float, decimals: int = 1) -> str:
    """$4.9T, $113.4B, $62.4M (texto plano)."""
    if _bad(v):
        return "—"
    sign = "-" if v < 0 else ""
    v = abs(v)
    for div, suf in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if v >= div:
            return f"{sign}${v / div:,.{decimals}f}{suf}"
    return f"{sign}${v:,.0f}"


def pct(v: float, decimals: int = 1, signed: bool = False) -> str:
    if _bad(v):
        return "—"
    return f"{v:{'+' if signed else ''}.{decimals}f}%"


def ratio(v: float, decimals: int = 1, suffix: str = "") -> str:
    return "—" if _bad(v) else f"{v:,.{decimals}f}{suffix}"


def usd_html(v: float, decimals: int = 2) -> str:
    """Monto en HTML: el signo $ va como entidad para que Markdown no lo lea como fórmula."""
    return "—" if _bad(v) else f"&#36;{v:,.{decimals}f}"
