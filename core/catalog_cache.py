"""Caché de datos por ruta, tamaño, inode y mtime; no oculta cambios externos."""
import copy
import json
import threading
from pathlib import Path

_lock = threading.RLock()
_cache = {}


def file_stamp(path):
    path = Path(path).resolve()
    info = path.stat()
    return str(path), info.st_mtime_ns, info.st_size, info.st_ino


def cached_value(key, paths, loader, isolate=True):
    stamps = tuple(file_stamp(path) for path in paths)
    with _lock:
        entry = _cache.get(key)
        if entry is not None and entry[0] == stamps:
            return copy.deepcopy(entry[1]) if isolate else entry[1]
    value = loader()
    # Un escritor pudo sustituir el archivo durante la lectura. No cachear
    # esa lectura bajo la firma de una versión diferente.
    if tuple(file_stamp(path) for path in paths) == stamps:
        with _lock:
            _cache[key] = (stamps, value)
    return copy.deepcopy(value) if isolate else value


def read_json_cached(path):
    path = Path(path)
    def read():
        with path.open(encoding='utf-8') as stream:
            return json.load(stream)
    return cached_value(('json', str(path.resolve())), [path], read, isolate=False)


def clear_cache():
    with _lock:
        _cache.clear()
