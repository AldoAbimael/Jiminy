"""Vistas públicas con importación diferida y compatibilidad de nombres."""
from importlib import import_module

_MODULES = {
    'DashboardView': 'dashboard_view', 'HomeView': 'home_view',
    'VocabularyView': 'vocabulary_view', 'VerbsView': 'verbs_view',
    'SettingsView': 'settings_view', 'ReviewView': 'review_view',
}
__all__ = list(_MODULES)


def __getattr__(name):
    if name not in _MODULES:
        raise AttributeError(name)
    value = getattr(import_module(f'gui.views.{_MODULES[name]}'), name)
    globals()[name] = value
    return value
