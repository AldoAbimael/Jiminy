"""Trabajo pesado fuera de Tk; callbacks entregados solo por poll en el hilo GUI."""
import logging
import queue
import threading
from itertools import count


class TaskRunner:
    def __init__(self):
        self._tasks = queue.Queue()
        self._results = queue.Queue()
        self._ids = count(1)
        self._pending = {}
        self._closed = threading.Event()
        self._thread = threading.Thread(target=self._run, name='EnglishFlow-tareas', daemon=True)
        self._thread.start()

    def submit(self, key, work, success, failure, cancelled=None):
        if self._closed.is_set() or key in self._pending:
            return False
        ident, cancel = next(self._ids), threading.Event()
        self._pending[key] = (ident, cancel, success, failure, cancelled)
        self._tasks.put((key, ident, cancel, work))
        return True

    def busy(self, key):
        return key in self._pending

    def cancel(self, key):
        item = self._pending.pop(key, None)
        if item is not None:
            item[1].set()
            if item[4] is not None:
                item[4]()

    def _run(self):
        while not self._closed.is_set():
            item = self._tasks.get()
            if item is None:
                return
            key, ident, cancel, work = item
            if cancel.is_set():
                continue
            try:
                result = work()
                self._results.put((key, ident, True, result))
            except Exception as error:
                logging.getLogger('EnglishFlow').exception('Error en tarea %s', key)
                self._results.put((key, ident, False, error))

    def poll(self, limit=8):
        for _ in range(limit):
            try:
                key, ident, ok, value = self._results.get_nowait()
            except queue.Empty:
                break
            item = self._pending.get(key)
            if item is None or item[0] != ident:
                continue
            del self._pending[key]
            if not item[1].is_set() and not self._closed.is_set():
                (item[2] if ok else item[3])(value)

    def close(self):
        self._closed.set()
        for item in self._pending.values():
            item[1].set()
        self._pending.clear()
        self._tasks.put(None)
