"""Registro local acotado para fallos del motor y callbacks de Tk."""
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import platform
import sys

from core.paths import data_directory


def setup_logging(directory=None):
    logger = logging.getLogger('EnglishFlow')
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    folder = Path(directory or data_directory() / 'logs')
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(folder / 'app.log', maxBytes=256_000, backupCount=2, encoding='utf-8')
    except OSError:
        if sys.stderr is None:
            raise
        handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    logger.addHandler(handler)
    logger.propagate = False
    logger.info('Python %s; sistema %s', sys.version.split()[0], platform.system())
    return logger
