"""Recorridos de raton/teclado, incluidos clics nativos de Windows.

Usar tests/run_isolated.py --gui. El caso Windows comprueba el HWND bajo
cada punto antes de inyectar entrada y restaura el cursor al terminar.
"""
import json
import statistics
import sys
import time
import unittest
from unittest.mock import Mock, patch

import customtkinter as ctk
from core import difficult_store, exam_engine, pdf_parser
from gui.components.common import menu
from gui.components.option_menu import popup_bounds
from gui.scrolling import SmoothScrollableFrame
import test_gui_smoke as desktop


class DropdownClickTests(unittest.TestCase):
    setUpClass = classmethod(desktop.DesktopInteractionTests.setUpClass.__func__)
    close_app = desktop.DesktopInteractionTests.close_app
    until = desktop.DesktopInteractionTests.until

    def setUp(self):
        desktop.DesktopInteractionTests.setUp(self)
        self.app.geometry('1100x740+16+16')
        self.app.lift()
        self.app.focus_force()
        self.app.update()
        self.open_samples = []
        self.native_clicks = 0
        self.native_selections = 0

    def show(self, name):
        self.app.show_view(name)
        self.app.update()
        if name == 'review':
            return self.app.views['learning'].review
        return self.app.views[name]

    def reveal(self, view, control):
        canvas = view._parent_canvas
        total = max(1, canvas.bbox('all')[3])
        content_y = control.winfo_rooty() - view.winfo_rooty()
        canvas.yview_moveto(max(0, (content_y - 40) / total))
        self.app.update()

    def windows_click(self, target, x, y, *, hover_ready=None):
        import ctypes
        from ctypes import wintypes
        api = ctypes.WinDLL('user32', use_last_error=True)
        api.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
        api.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
        api.SetCursorPos.argtypes = (ctypes.c_int, ctypes.c_int)
        api.WindowFromPoint.argtypes = (wintypes.POINT,)
        api.WindowFromPoint.restype = wintypes.HWND
        api.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
        api.GetAncestor.restype = wintypes.HWND
        api.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
        api.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT)
        class MouseInput(ctypes.Structure):
            _fields_ = [('dx', wintypes.LONG), ('dy', wintypes.LONG),
                        ('mouseData', wintypes.DWORD), ('dwFlags', wintypes.DWORD),
                        ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t)]

        class InputData(ctypes.Union):
            _fields_ = [('mi', MouseInput)]

        class Input(ctypes.Structure):
            _anonymous_ = ('data',)
            _fields_ = [('type', wintypes.DWORD), ('data', InputData)]

        api.GetSystemMetrics.argtypes = (ctypes.c_int,)
        api.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int)
        api.SendInput.restype = wintypes.UINT
        if not hasattr(self, '_original_cursor'):
            cursor = wintypes.POINT()
            self.assertTrue(api.GetCursorPos(ctypes.byref(cursor)))
            self._original_cursor = (cursor.x, cursor.y)
            self.addCleanup(lambda: api.SetCursorPos(*self._original_cursor))
            # Llevar solo esta ventana al frente; no dejarla siempre visible.
            root = api.GetAncestor(self.app.winfo_id(), 2)
            flags = 0x0001 | 0x0002 | 0x0040  # conservar posicion/tamano, mostrar
            self.assertTrue(api.SetWindowPos(root, -1, 0, 0, 0, 0, flags))
            self.assertTrue(api.SetWindowPos(root, -2, 0, 0, 0, 0, flags))
            self.app.update()
        point = wintypes.POINT(x, y)
        self.assertTrue(api.ClientToScreen(target.winfo_id(), ctypes.byref(point)))
        expected = api.GetAncestor(target.winfo_id(), 2)
        hit = api.WindowFromPoint(point)
        actual = api.GetAncestor(hit, 2)
        rect = wintypes.RECT()
        api.GetWindowRect(expected, ctypes.byref(rect))
        self.assertEqual(actual, expected, json.dumps({
            'error': 'El clic no alcanzaria la ventana esperada; no se envia.',
            'expected_hwnd': expected, 'hit_hwnd': hit, 'hit_root': actual,
            'point': (point.x, point.y),
            'expected_rect': (rect.left, rect.top, rect.right, rect.bottom)}))
        # Una sola secuencia nativa: otro movimiento no puede intercalarse
        # entre situar el puntero, pulsar y soltar. No cambia la sincronización
        # con Tk ni los límites de espera de las comprobaciones siguientes.
        left, top, width, height = (api.GetSystemMetrics(i) for i in (76, 77, 78, 79))
        self.assertGreater(width, 0)
        self.assertGreater(height, 0)
        absolute_x = min(65535, max(0, round((point.x - left + .5) * 65536 / width)))
        absolute_y = min(65535, max(0, round((point.y - top + .5) * 65536 / height)))
        events = (Input * 3)()
        events[0].mi = MouseInput(absolute_x, absolute_y, 0, 0x8000 | 0x4000 | 0x0001, 0, 0)
        if hover_ready is not None:
            # CTkButton solo ejecuta el comando de liberación tras recibir Enter.
            self.assertEqual(api.SendInput(1, events, ctypes.sizeof(Input)), 1)
            self.until(hover_ready)
        events[1].mi.dwFlags = 0x0002
        events[2].mi.dwFlags = 0x0004
        sent = api.SendInput(len(events), events, ctypes.sizeof(Input))
        self.assertEqual(sent, len(events), f'SendInput incompleto: {sent}; Win32={ctypes.get_last_error()}')
        self.native_clicks += 1
        self.app.update()

    def press_mouse(self, target, x, y, native=False):
        if native:
            self.windows_click(target, x, y)
        else:
            # event_generate no activa una ventana de Windows como un clic
            # físico. Establecer esa precondición únicamente en el banco.
            if self.app.focus_get() is None:
                self.app.focus_force()
            target.event_generate('<Enter>', x=x, y=y)
            target.event_generate('<ButtonPress-1>', x=x, y=y)
            self.app.update()
            target.event_generate('<ButtonRelease-1>', x=x, y=y)
            self.app.update()
        self.assertFalse(self.errors, self.errors)

    def open_by_click(self, control, area='arrow', native=False):
        target = control._canvas if area == 'arrow' else control._text_label
        x = target.winfo_width() - 14 if area == 'arrow' else target.winfo_width() // 2
        started = time.perf_counter()
        self.press_mouse(target, max(2, x), max(2, target.winfo_height() // 2), native)
        self.until(lambda: control._popup is not None)
        self.assertTrue(control._popup.winfo_ismapped())
        self.assertTrue(control._listbox.winfo_ismapped())
        self.assertIs(self.app.focus_get(), control._listbox, 'El teclado debe permanecer en la lista.')
        self.assertEqual(control._listbox.get(0, 'end'), tuple(control.cget('values')))
        self.open_samples.append((time.perf_counter() - started) * 1000)
        return control._listbox

    def choose(self, view, control, value, area='arrow', native=False):
        self.reveal(view, control)
        try:
            with patch.object(control, '_command', wraps=control.cget('command')) as callback:
                box = self.open_by_click(control, area, native)
                index = control.cget('values').index(value)
                box.see(index); self.app.update()
                x, y, width, height = box.bbox(index)
                self.press_mouse(box, min(x + 8, box.winfo_width() - 4), y + height // 2, native)
                self.until(lambda: control._popup is None)
                self.assertEqual(control.get(), value)
                self.assertEqual(control._text_label.cget('text'), value)
                callback.assert_called_once_with(value)
                if native:
                    self.native_selections += 1
        finally:
            control.suspend_pending()

    def seed_error(self):
        words = pdf_parser.load_vocabulary()
        question = exam_engine.build_vocabulary_questions(
            words[:1], words, include_options=False)[0]
        self.app.record_answer('vocabulary', question, 'incorrecta', False, event_id='dropdown-test-error')
        self.until(lambda: not self.app.answers.needs_delivery and not self.app.answers.pending)

    def test_vocabulary_arrow_and_text_apply_dependent_filters(self):
        view = self.show('vocabulary')
        for attr in ('range_menu', 'specific_menu', 'qty_mode', 'test_mode'):
            control = getattr(view, attr)
            for area in ('arrow', 'text'):
                options = control.cget('values')
                value = options[(options.index(control.get()) + 1) % len(options)]
                self.choose(view, control, value, area)
                if attr == 'range_menu':
                    self.assertEqual(view.specific_menu.cget('values'), pdf_parser.specific_lesson_options(value))
                expected = pdf_parser.filter_vocabulary(view.all_words, view.range_menu.get(), view.specific_menu.get())
                self.assertEqual(view.filtered_words, expected)
        self.choose(view, view.qty_mode, 'Personalizado')
        view.quantity_control.entry.delete(0, 'end'); view.quantity_control.entry.insert(0, '2')
        self.app.update()
        self.assertEqual(view._selected_count(), 2)
        mode = view.test_mode.get()
        self.reveal(view, view.start_button)
        self.press_mouse(view.start_button._canvas, 15, 15)
        self.until(lambda: view.current_mode == 'exam')
        self.assertEqual(len(view.questions), 2)
        self.assertTrue(all(bool(q['options']) == (mode != 'Escritura Libre') for q in view.questions))

    def test_variable_display_and_callback_change_once_with_mouse_and_keyboard(self):
        view = self.show('vocabulary')
        observed = Mock()
        control = menu(view.config_container, ['Primera', 'Segunda', 'Tercera'], observed)
        control.pack(fill='x'); self.app.update()
        variable = ctk.StringVar(value='Primera')
        control.configure(variable=variable)
        for area, value in (('arrow', 'Segunda'), ('text', 'Tercera')):
            observed.reset_mock()
            self.choose(view, control, value, area)
            observed.assert_called_once_with(value)
            self.assertEqual(variable.get(), value)
        observed.reset_mock()
        control.focus_force(); control._text_label.event_generate('<Down>'); self.app.update()
        control._listbox.event_generate('<Down>'); control._listbox.event_generate('<Return>')
        self.app.update()
        self.assertEqual(variable.get(), 'Primera')
        observed.assert_called_once_with('Primera')
        self.assertIsNone(control._popup)

    def configure_verbs(self, native=False):
        view = self.show('verbs')
        if view.complete_switch.get():view.complete_switch.toggle()
        self.app.update()
        choices = [('verb_type_selector', 'Irregulares'), ('block_menu', 'Bloque 1'),
                   ('primary_menu', 'Gerundio'), ('secondary_menu', 'Significado'),
                   ('quantity_menu', 'Personalizado'), ('test_mode', view.test_mode.cget('values')[1])]
        for index, (name, value) in enumerate(choices):
            self.choose(view, getattr(view, name), value, 'arrow' if index % 2 else 'text', native)
        self.assertEqual(view._fields(), ('gerund', 'translation'))
        self.assertTrue(all(v['type'] == 'Irregular' and v['block'] == 'Bloque 1' for v in view.filtered_verbs))
        return view

    def test_verbs_mouse_selections_determine_exam_fields_and_mode(self):
        view = self.configure_verbs()
        view.quantity_control.entry.delete(0, 'end'); view.quantity_control.entry.insert(0, '1')
        self.app.update()
        self.reveal(view, view.start_button)
        self.press_mouse(view.start_button._canvas, 15, 15)
        self.until(lambda: view.current_mode == 'exam')
        self.assertEqual(len(view.questions), 2)
        self.assertEqual({q['field'] for q in view.questions}, {'gerund', 'translation'})
        self.assertTrue(all(len(q['options']) == 4 for q in view.questions))
        self.assertTrue(all(q['term'] in {v['infinitive'] for v in view.filtered_verbs} for q in view.questions))

    def exercise_review_and_settings(self, native=False):
        self.seed_error()
        view = self.show('review')
        for attr, value in (('module_menu', 'Vocabulario'), ('quantity_menu', 'Todos'),
                            ('test_mode', view.test_mode.cget('values')[1])):
            self.choose(view, getattr(view, attr), value, native=native)
        self.assertTrue(view.items)
        self.assertTrue(all(item['module'] == 'vocabulary' for item in view.items))
        view = self.show('settings')
        choices = [(view.editor.level_menu, 'C1'), (view.goal_menu, '30 minutos'),
                   (view.strictness_menu, view.strictness_menu.cget('values')[1]),
                   (view.scroll_menu, view.scroll_menu.cget('values')[-1]),
                   (view.theme_menu, view.theme_menu.cget('values')[-1])]
        for control, value in choices:
            self.choose(view, control, value, native=native)
        self.assertEqual(self.app.profile['level'], 'C1')
        self.assertEqual(self.app.preferences['daily_goal_minutes'], 30)
        self.assertEqual(self.app.preferences['theme'], view.theme_menu.get())
        self.assertEqual(self.app.preferences['writing_strictness'], view.strictness_menu.get())
        self.assertEqual(self.app.preferences['scroll_speed'], view.scroll_menu.get())

    def test_review_settings_and_profile_callbacks_work_by_mouse(self):
        self.exercise_review_and_settings()

    def test_repeated_clicks_escape_outside_and_navigation_release_resources(self):
        view = self.show('vocabulary')
        control = view.range_menu
        self.reveal(view, control)
        bindings = self.app.bind('<Configure>').strip()
        for index in range(12):
            box = self.open_by_click(control, 'arrow' if index % 2 else 'text')
            popup = control._popup
            if index % 2:
                box.event_generate('<Escape>')
            else:
                popup.event_generate('<ButtonPress-1>', x=-12, y=-12)
            self.app.update()
            self.assertIsNone(control._popup)
            self.assertFalse(popup.winfo_exists())
            self.assertIsNone(control._focus_job)
            self.assertIsNone(control._root_binding)
            self.assertIsNone(self.app.grab_current())
            self.assertEqual(self.app.bind('<Configure>').strip(), bindings)
        self.open_by_click(control)
        self.show('review')
        self.assertIsNone(control._popup)
        self.show('vocabulary')
        self.open_by_click(control, 'text')
        control._listbox.event_generate('<Escape>'); self.app.update()

    def test_clicks_resize_dpi_and_destroying_view_clean_up_popup(self):
        view = self.show('verbs')
        control = view.verb_type_selector
        for scaling in (1.0, 1.25, 1.5):
            ctk.set_widget_scaling(scaling); self.app.update()
            self.reveal(view, control)
            box = self.open_by_click(control)
            popup = control._popup
            self.assertEqual(popup.winfo_width(), control.winfo_width())
            bounds = popup_bounds(control)
            self.assertLessEqual(popup.winfo_rootx()+popup.winfo_width(), bounds[2])
            self.assertLessEqual(popup.winfo_rooty()+popup.winfo_height(), bounds[3])
            box.event_generate('<Escape>'); self.app.update()
            self.open_by_click(control, 'text')
            self.app.geometry('1050x720+16+16' if scaling != 1.25 else '1100x740+16+16')
            self.app.update()
            self.assertIsNone(control._popup)
        temporary_view = SmoothScrollableFrame(self.app.content)
        temporary_view.grid(row=0, column=0, sticky='nsew')
        temporary_control = menu(temporary_view, ['Uno', 'Dos'])
        temporary_control.pack(fill='x'); self.app.update()
        self.open_by_click(temporary_control)
        popup = temporary_control._popup
        temporary_view.destroy(); self.app.update()
        self.assertFalse(popup.winfo_exists())
        self.assertIsNone(temporary_control._root_binding)
        self.assertIsNone(temporary_control._focus_job)
        self.assertIsNone(self.app.grab_current())
        self.show('dashboard')
        self.assertFalse(self.errors, self.errors)

    def test_disabled_and_hidden_selectors_do_not_open(self):
        view = self.show('vocabulary')
        control = view.range_menu
        control.configure(state='disabled')
        self.press_mouse(control._canvas, control.winfo_width()-14, 15)
        self.assertIsNone(control._popup)
        control.configure(state='normal')
        self.show('review')
        self.press_mouse(control._text_label, 12, 12)
        self.assertIsNone(control._popup)

    @unittest.skipUnless(sys.platform == 'win32', 'Entrada nativa exclusiva de Windows.')
    def test_windows_clicks_reach_popup_and_change_all_views(self):
        view = self.show('vocabulary')
        self.app.preferences['reduce_motion'] = False
        for attr in ('range_menu', 'specific_menu', 'qty_mode', 'test_mode'):
            control = getattr(view, attr)
            for area in ('arrow', 'text'):
                options = control.cget('values')
                value = options[(options.index(control.get()) + 1) % len(options)]
                self.choose(view, control, value, area, native=True)
        self.configure_verbs(native=True)
        self.exercise_review_and_settings(native=True)
        view = self.app.views['settings']
        control = view.theme_menu
        self.reveal(view, control)
        self.open_by_click(control, native=True)
        # Escape tambien recorre la cola nativa; solo se envia con foco propio.
        import ctypes
        from ctypes import wintypes
        api = ctypes.WinDLL('user32', use_last_error=True)
        api.GetFocus.restype = wintypes.HWND
        api.GetForegroundWindow.restype = wintypes.HWND
        api.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
        api.GetAncestor.restype = wintypes.HWND
        api.keybd_event.argtypes = (wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t)
        expected = api.GetAncestor(control._popup.winfo_id(), 2)
        owned_windows = (expected, api.GetAncestor(self.app.winfo_id(), 2))
        # Tk puede mantener el foco Win32 en la raiz y el foco logico en la lista.
        self.assertIn(api.GetAncestor(api.GetFocus(), 2), owned_windows)
        self.assertIn(api.GetAncestor(api.GetForegroundWindow(), 2), owned_windows)
        self.assertIs(self.app.focus_get(), control._listbox)
        api.keybd_event(0x1B, 0, 0, 0)
        api.keybd_event(0x1B, 0, 0x0002, 0)
        self.until(lambda: control._popup is None)
        value = control.get()
        self.open_by_click(control, native=True)
        target = self.app.sidebar.nav_buttons['settings']._canvas
        self.windows_click(target, 12, target.winfo_height()//2)
        self.until(lambda: control._popup is None)
        self.assertEqual(control.get(), value)
        self.assertFalse(self.errors, self.errors)
        print('WINDOWS_DROPDOWN_INTERACTION ' + json.dumps({
            'native_clicks': self.native_clicks, 'selections': self.native_selections, 'native_escape': True,
            'open_ms': self.open_samples, 'median_open_ms': statistics.median(self.open_samples)}), flush=True)
