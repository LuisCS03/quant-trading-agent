"""Widgets compartidos entre vistas."""

import re

import streamlit as st

_TICKER_CSS = '<style>input[aria-label="Ticker"]{text-transform:uppercase}</style>'


def _normalize_ticker() -> None:
    """Deja el símbolo en mayúsculas y sin caracteres raros al confirmar el campo."""
    raw = st.session_state.get("ticker", "")
    st.session_state["ticker"] = re.sub(r"[^A-Z0-9.\-^=]", "", raw.upper())[:12]


def pills(
    label: str, options: list[str], key: str, default: str, help_text: str | None = None, hide_label: bool = False
) -> str:
    """Selector de una opción en forma de píldoras. Siempre devuelve una opción válida y la recuerda
    al cambiar de página (aunque el usuario desmarque la actual)."""
    if st.session_state.get(key) not in options:
        st.session_state[key] = default
    st.segmented_control(
        label, options, key=key, help=help_text, label_visibility="collapsed" if hide_label else "visible"
    )
    return st.session_state.get(key) or default


def ticker_input(help_text: str = "Símbolo de la acción, p. ej. AAPL, MSFT, NKE.", collapsed: bool = False) -> str:
    """Campo de ticker compartido: siempre en mayúsculas y recordado al cambiar de página."""
    st.session_state.setdefault("ticker", "AAPL")  # inicial vía session_state (sin default en el widget)
    # Mayúsculas también mientras se escribe (visual); el valor real se normaliza en on_change.
    st.markdown(_TICKER_CSS, unsafe_allow_html=True)
    return (
        st.text_input(
            "Ticker",
            key="ticker",
            on_change=_normalize_ticker,
            help=help_text,
            label_visibility="collapsed" if collapsed else "visible",
        )
        .upper()
        .strip()
    )


def multi_pills(
    label: str, options: list[str], key: str, default: list[str], help_text: str | None = None, hide_label: bool = False
) -> tuple[str, ...]:
    """Varias opciones activas a la vez (cada una en verde). Siempre devuelve una selección válida."""
    state = st.session_state.get(key)
    if not isinstance(state, list) or any(x not in options for x in state):
        st.session_state[key] = list(default)
    st.segmented_control(
        label,
        options,
        selection_mode="multi",
        key=key,
        help=help_text,
        label_visibility="collapsed" if hide_label else "visible",
    )
    return tuple(st.session_state.get(key) or ())
