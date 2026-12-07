"""Preferencias persistentes con validación y sin dependencias de interfaz."""
import json
from pathlib import Path
from core.storage import write_json

from core.paths import data_directory

CONFIG_JSON = data_directory() / 'config.json'
THEMES = ('Dark Navy', 'Tema Morado', 'Tema Oscuro Alternativo')
THEME_ALIASES = {'Púrpura Neón':'Tema Morado', 'Soft Light Mode':'Tema Oscuro Alternativo'}
STRICTNESS = ('Tolerante', 'Estándar', 'Estricto')


def default_config():
    return {'version': 2, 'theme': 'Dark Navy', 'daily_goal_minutes': 20,
            'writing_strictness': 'Tolerante', 'speech_rate': 155, 'scroll_speed': 'Normal', 'reduce_motion': False}


def load_config(path=None):
    path = Path(path or CONFIG_JSON)
    config = default_config()
    if path.exists():
        with path.open(encoding='utf-8') as stream:
            saved = json.load(stream)
        if not isinstance(saved, dict):
            raise ValueError('config.json debe contener un objeto.')
        config.update(saved)
    else:
        write_json(path, config)
    config['theme'] = THEME_ALIASES.get(config['theme'], config['theme'])
    validate_config(config)
    return config


def validate_config(config):
    if config.get('scroll_speed') not in ('Suave', 'Normal', 'Rápida'):
        raise ValueError('Velocidad de desplazamiento no válida.')
    if not isinstance(config.get('reduce_motion'), bool):
        raise ValueError('La reducción de animaciones debe ser verdadera o falsa.')
    if config.get('theme') not in THEMES:
        raise ValueError('Tema visual no válido.')
    if config.get('writing_strictness') not in STRICTNESS:
        raise ValueError('Estrictez no válida.')
    if config.get('daily_goal_minutes') not in (10, 20, 30):
        raise ValueError('La meta diaria debe ser 10, 20 o 30 minutos.')
    if not isinstance(config.get('speech_rate'), int) or not 100 <= config['speech_rate'] <= 220:
        raise ValueError('La velocidad de voz debe estar entre 100 y 220.')


def update_config(path=None, **changes):
    if set(changes) - {'theme', 'daily_goal_minutes', 'writing_strictness', 'speech_rate', 'scroll_speed', 'reduce_motion'}:
        raise ValueError('Preferencia desconocida.')
    config = load_config(path)
    config.update(changes)
    config["theme"] = THEME_ALIASES.get(config["theme"], config["theme"])
    validate_config(config)
    write_json(path or CONFIG_JSON, config)
    return config
