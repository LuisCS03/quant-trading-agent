"""Descargas en paralelo para funciones con `st.cache_data`.

`prefetch` lanza las llamadas en hilos de fondo y vuelve de inmediato. Después la vista llama a las mismas
funciones en su orden de siempre: si el dato ya llegó lo toma de la caché, y si sigue descargándose espera a esa
misma descarga (Streamlit calcula cada clave una sola vez a la vez). Así la página tarda lo que la descarga más
lenta y no la suma de todas, sin cambiar cómo se muestran los errores: si una descarga de fondo falla no se
guarda en caché, y la llamada normal lo vuelve a intentar y muestra el error como siempre.
"""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger(__name__)
_PREFIX = "prefetch"
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix=_PREFIX)


class _NoContextWarning(logging.Filter):
    """En los hilos de fondo no hay sesión de Streamlit: el aviso "missing ScriptRunContext" es esperable
    (el indicador de carga de la función cacheada simplemente no se dibuja desde ahí)."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not threading.current_thread().name.startswith(_PREFIX)


logging.getLogger("streamlit.runtime.scriptrunner_utils.script_run_context").addFilter(_NoContextWarning())


def _quiet(fn, args: tuple) -> None:
    try:
        fn(*args)
    except Exception as ex:  # la llamada normal de la vista repite la consulta y muestra el error
        log.info("Descarga anticipada fallida (%s): %s", getattr(fn, "__name__", fn), ex)


def prefetch(*calls: tuple) -> None:
    """Cada llamada es una tupla (función, *argumentos)."""
    for fn, *args in calls:
        _POOL.submit(_quiet, fn, tuple(args))
