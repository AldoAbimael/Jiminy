"""Comprobación visual opcional: --gui --pattern diagnose_stage4.py.

Las capturas contienen solo ventanas de prueba con perfil sintético. Se
guardan fuera del proyecto y se informa su ubicación para inspeccionarlas.
"""
import json
from pathlib import Path
import tempfile
import tkinter as tk
import unittest

import customtkinter as ctk
from PIL import ImageGrab
import test_gui_stage4 as stage4
import test_gui_smoke as desktop


class Stage4Diagnostic(unittest.TestCase):
    setUpClass = classmethod(desktop.DesktopInteractionTests.setUpClass.__func__)
    setUp = desktop.DesktopInteractionTests.setUp
    close_app = desktop.DesktopInteractionTests.close_app
    until = desktop.DesktopInteractionTests.until
    start_one_question = stage4.Stage4InteractionTests.start_one_question
    test_dropdown_interaction = stage4.Stage4InteractionTests.test_dropdown_keyboard_escape_mouse_selection_and_navigation_cleanup
    test_exam_layout = stage4.Stage4InteractionTests.test_exam_dpi_resize_and_exit_preserve_sidebar_identity

    def test_preview_and_geometry(self):
        captures = Path(tempfile.mkdtemp(prefix='EnglishFlow-stage4-captures-'))
        self.app.geometry('1200x760'); ctk.set_widget_scaling(1.0)
        def capture(name, widget=None):
            self.app.update()
            target = widget if widget is not None else self.app
            ImageGrab.grab(window=target.winfo_id()).save(captures / f'{name}.png')
        self.app.show_view('verbs'); self.app.update()
        view = self.app.views['verbs']
        capture('verbos-campos')
        view.complete_switch.toggle(); self.app.update()
        capture('verbos-completo')
        control = view.verb_type_selector
        control._open_dropdown_menu(); self.app.update()
        capture('desplegable', control._popup)
        control.suspend_pending()
        view._manual_scroll('moveto', 0.6)
        capture('tabla-verbos')
        view = self.start_one_question()
        capture('examen-columnas')
        self.app.geometry('1000x700'); ctk.set_widget_scaling(1.5)
        capture('examen-apilado-dpi')
        view.cancel_exam()
        probe = tk.Toplevel(self.app); probe.withdraw()
        negative_geometry = {}
        for position in ('100x100+-100+20', '100x100-100+20'):
            try:
                probe.geometry(position); probe.deiconify(); self.app.update()
                negative_geometry[position] = probe.winfo_rootx()
            except tk.TclError as error:
                negative_geometry[position] = str(error)
        probe.destroy()
        print('STAGE4_CAPTURE ' + json.dumps({'directory':str(captures),
              'negative_geometry':negative_geometry}), flush=True)
        self.assertFalse(self.errors, self.errors)
