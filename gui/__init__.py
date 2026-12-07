"""Interfaz gráfica; no construye ni importa vistas hasta que se necesitan."""
__all__ = ['ModernEnglishApp']


def __getattr__(name):
    if name == 'ModernEnglishApp':
        from gui.app import ModernEnglishApp
        return ModernEnglishApp
    raise AttributeError(name)
