"""Regresión de coordenadas nativas: el clic no debe depender de un cursor previo.

Solo altera la ruta antigua SetCursorPos dentro de una lista del propio test.
El movimiento, pulsación y liberación del mecanismo nuevo siguen siendo Win32.
"""
import ctypes
import sys
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import test_gui_dropdown_clicks as dropdown
from gui.components.common import menu


@unittest.skipUnless(sys.platform == 'win32', 'Interacción nativa de Windows.')
class NativeInputRegression(dropdown.DropdownClickTests):
    def windows_click(self, target, x, y):
        if not isinstance(target, tk.Listbox):
            return super().windows_click(target, x, y)
        original_loader = ctypes.WinDLL
        api = original_loader('user32', use_last_error=True)
        original_move = api.SetCursorPos
        # Simular un movimiento concurrente de una fila, conservando el punto
        # dentro de esta lista. Nunca se pulsa sobre otra aplicación.
        step = target.bbox(1)[1] - target.bbox(0)[1]

        def move_then_drift(screen_x, screen_y):
            ok = original_move(screen_x, screen_y)
            return original_move(screen_x, screen_y - step) and ok

        class ObservedAPI:
            SetCursorPos = staticmethod(move_then_drift)

            def __getattr__(self, name):
                return getattr(api, name)

        def load(name, *args, **kwargs):
            return ObservedAPI() if name.lower() == 'user32' else original_loader(name, *args, **kwargs)

        with patch.object(ctypes, 'WinDLL', side_effect=load):
            return super().windows_click(target, x, y)

    def test_native_click_keeps_requested_row_when_legacy_cursor_warp_drifts(self):
        view = self.show('vocabulary')
        selected = Mock()
        control = menu(view.config_container, ['Primera', 'Segunda', 'Tercera'], selected)
        control.pack(fill='x')
        self.app.update()
        variable = tk.StringVar(value='Primera')
        control.configure(variable=variable)
        self.choose(view, control, 'Segunda', native=True)
        self.assertEqual(variable.get(), 'Segunda')
        selected.assert_called_once_with('Segunda')
        self.assertIsNone(self.app.grab_current())
        self.assertIsNone(control._popup)


def load_tests(loader, tests, pattern):
    # Reutilizar el fixture sin volver a ejecutar sus casos heredados.
    return unittest.TestSuite([NativeInputRegression(
        'test_native_click_keeps_requested_row_when_legacy_cursor_warp_drifts')])
