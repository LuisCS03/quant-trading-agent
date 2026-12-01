"""Cachés propias de la capa de datos (sin depender de Streamlit).

- `memo`: en memoria, con vencimiento. Comparte una misma descarga entre páginas y entre hilos: si dos hilos
  piden el mismo dato a la vez, el segundo espera al primero en lugar de descargarlo de nuevo.
- `disk_cache`: en disco (carpeta data/cache, no se versiona). Sobrevive a un reinicio del servidor, para que
  la primera carga después de reiniciar no tenga que volver a descargar datos que cambian poco.

En ambas, si la función lanza una excepción no se guarda nada: un fallo pasajero no se queda en caché.
"""

import functools
import hashlib
import logging
import os
import pickle
import threading
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)
CACHE_DIR = Path(__file__).resolve().parents[1] / "data" / "cache"


class _KeyLocks:
    """Un candado por clave: cálculos distintos no se bloquean entre sí."""

    def __init__(self):
        self._guard = threading.Lock()
        self._locks: dict = {}

    def get(self, key) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(key, threading.Lock())


def memo(ttl: float, maxsize: int = 512):
    """Guarda en memoria el resultado de la función durante `ttl` segundos (argumentos hashables).
    Con más de `maxsize` resultados se descartan primero los vencidos y luego los más antiguos."""

    def deco(fn: Callable):
        store: dict = {}
        locks = _KeyLocks()

        @functools.wraps(fn)
        def wrapper(*args):
            hit = store.get(args)
            if hit is not None and time.monotonic() - hit[0] < ttl:
                return hit[1]
            with locks.get(args):
                hit = store.get(args)  # otro hilo pudo calcularlo mientras se esperaba
                if hit is not None and time.monotonic() - hit[0] < ttl:
                    return hit[1]
                value = fn(*args)
                now = time.monotonic()
                if len(store) >= maxsize:  # para no crecer sin límite (copia: otros hilos pueden estar escribiendo)
                    for k in [k for k, (t, _) in list(store.items()) if now - t >= ttl]:
                        store.pop(k, None)
                    oldest = sorted(list(store.items()), key=lambda kv: kv[1][0])
                    for k, _ in oldest[: max(len(oldest) - maxsize + 1, 0)]:
                        store.pop(k, None)
                store[args] = (now, value)
                return value

        wrapper.cache_clear = store.clear
        return wrapper

    return deco


def _file_for(name: str, args: tuple) -> Path:
    key = hashlib.sha1(repr(args).encode("utf8")).hexdigest()[:16] if args else "all"
    return CACHE_DIR / f"{name}-{key}.pkl"


def _remove_expired(name: str, max_age: float) -> None:
    """Borra los archivos vencidos de esta caché (p. ej. de símbolos que ya no se consultan)."""
    now = time.time()
    for old in CACHE_DIR.glob(f"{name}-*.pkl"):
        try:
            if now - old.stat().st_mtime >= max_age:
                old.unlink()
        except OSError:
            pass


def disk_cache(name: str, max_age: float, keep: Callable[[object], bool] = lambda value: True):
    """Guarda en disco el resultado de la función durante `max_age` segundos.
    `keep(valor)` decide si un resultado se guarda (p. ej. no guardar una lista incompleta).
    Un archivo dañado o ilegible se ignora y se vuelve a descargar."""

    def deco(fn: Callable):
        locks = _KeyLocks()

        def read(path: Path):
            try:
                if time.time() - path.stat().st_mtime < max_age:
                    with path.open("rb") as fh:
                        return True, pickle.load(fh)
            except FileNotFoundError:
                pass
            except Exception as ex:  # archivo a medio escribir, de otra versión de pandas, etc.
                log.info("Caché en disco ilegible (%s): %s", path.name, ex)
            return False, None

        @functools.wraps(fn)
        def wrapper(*args):
            path = _file_for(name, args)
            with locks.get(args):
                found, value = read(path)
                if found:
                    return value
                value = fn(*args)
                if keep(value):
                    tmp = path.parent / f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
                    try:
                        CACHE_DIR.mkdir(parents=True, exist_ok=True)
                        with tmp.open("wb") as fh:
                            pickle.dump(value, fh, protocol=pickle.HIGHEST_PROTOCOL)
                        os.replace(tmp, path)  # escritura atómica: nunca se lee un archivo a medias
                    except OSError as ex:
                        log.info("No se pudo guardar la caché en disco (%s): %s", path.name, ex)
                        tmp.unlink(missing_ok=True)
                    _remove_expired(name, max_age)
                return value

        wrapper.cache_path = lambda *args: _file_for(name, args)
        return wrapper

    return deco
