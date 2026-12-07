"""Pruebas reales de widgets. Se omiten explícitamente si no existe una pantalla Tk.

Ejecutar en el escritorio: python -m unittest discover -s tests -p test_gui_smoke.py -v
Los datos se copian a una carpeta temporal; nunca se modifica el progreso real.
"""
import shutil
import gc
import json
import statistics
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

import customtkinter as ctk
from core import config_store, context_examples, difficult_store, pdf_parser, profile_store
from core.catalog_cache import clear_cache
from core import exam_engine
from gui.animations import AnimatedButton
from gui.scrolling import SmoothScrollableFrame
from gui import theme
from gui.app import ModernEnglishApp


class DesktopInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            root = tk.Tk()
            root.withdraw(); root.destroy()
        except tk.TclError as error:
            raise unittest.SkipTest(f'No hay pantalla Tk disponible: {error}')

    def setUp(self):
        # Los ciclos de ventanas anteriores incluyen fuentes y variables Tk.
        # Recogerlos aquí evita que __del__ llame a Tcl desde el trabajador.
        gc.collect()
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        data = root / 'data'
        shutil.copytree(Path(__file__).resolve().parents[1] / 'data', data)
        self.patches = ExitStack(); self.addCleanup(self.patches.close)
        replacements = [
            (profile_store, 'ROOT_DIR', root), (profile_store, 'PROFILE_JSON', data / 'profile.json'),
            (config_store, 'CONFIG_JSON', data / 'config.json'),
            (difficult_store, 'DIFFICULT_JSON', data / 'difficult_words.json'),
            (pdf_parser, 'DATA_DIR', str(data)), (pdf_parser, 'PDFS_DIR', str(data / 'pdfs')),
            (pdf_parser, 'VOCABULARY_JSON', str(data / 'vocabulary.json')),
            (pdf_parser, 'VERBS_JSON', str(data / 'verbs.json')),
            (pdf_parser, 'EXAMPLES_JSON', data / 'examples.json'),
            (context_examples, 'EXAMPLES_JSON', data / 'examples.json'),
        ]
        for module, name, value in replacements:
            self.patches.enter_context(patch.object(module, name, value))
        self.patches.enter_context(patch('gui.app.setup_logging', return_value=Mock()))
        clear_cache()
        self.app = ModernEnglishApp()
        self.addCleanup(self.close_app)
        self.errors = []
        self.app.report_callback_exception = lambda *error: self.errors.append(error)
        self.app.speak = Mock()
        self.app.update_preferences(reduce_motion=True)
        self.app.update()

    def close_app(self):
        if not self.app.closed:
            if self.app.exam_view is not None:
                self.app.exam_view.cancel_exam()
            self.app._close_app()
            DesktopInteractionTests.until(self, lambda: self.app.closed)
        clear_cache()
        theme.select_theme('Dark Navy')
        ctk.set_widget_scaling(1.0)

    def click(self, control):
        for event in ('<Enter>', '<ButtonPress-1>', '<ButtonRelease-1>'):
            control._canvas.event_generate(event, x=12, y=12)
        self.app.update()
        self.assertFalse(self.errors, self.errors)

    def test_jiminy_identity_reuses_the_brand_across_palettes_and_scales(self):
        self.assertTrue(self.app.title().startswith("Jiminy"))
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            desktop = ctypes.WinDLL("user32")
            desktop.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
            desktop.GetAncestor.restype = wintypes.HWND
            desktop.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
            desktop.SendMessageW.restype = ctypes.c_ssize_t
            window = desktop.GetAncestor(self.app.winfo_id(), 2)
            self.assertTrue(desktop.SendMessageW(window, 0x007F, 1, 0))  # WM_GETICON, ICON_BIG
        emblem = self.app.brand_image
        for palette, scale in zip(theme.PALETTES, (1.0, 1.25, 1.5), strict=True):
            self.app.update_preferences(theme=palette)
            ctk.set_widget_scaling(scale)
            self.app.show_view("grammar")
            self.app.show_view("dashboard")
            self.app.update()
            for view in (self.app.sidebar, self.app.views["dashboard"]):
                self.assertIs(view.brand_label.cget("image"), emblem)
                self.assertTrue(view.brand_label.winfo_viewable())
        self.close_app()
        self.assertIsNone(self.app.brand_image)

    def until(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate():
            self.app.update()
            self.assertFalse(self.errors, self.errors)
            if time.monotonic() > deadline:
                self.fail('La interfaz no completó la acción en cinco segundos.')
            time.sleep(0.005)

    def test_mouse_click_navigation_and_all_live_themes(self):
        self.assertEqual(tuple(self.app.sidebar.nav_buttons),
                         ('dashboard', 'vocabulary', 'verbs', 'grammar', 'learning', 'settings'))
        for name in ('vocabulary', 'verbs', 'grammar', 'learning', 'settings', 'dashboard'):
            self.click(self.app.sidebar.nav_buttons[name])
            self.assertEqual(self.app.active_view, name)
        table = self.app.views['vocabulary'].preview_table
        table.change_page(1)
        for name in theme.PALETTES:
            self.app.update_preferences(theme=name)
            self.app.update()
            self.assertEqual(self.app.cget('fg_color'), theme.BG_MAIN)
            self.assertEqual(self.app.sidebar.cget('fg_color'), theme.BG_SIDEBAR)
            self.assertEqual(table.row_pool[0]['boxes'][0].cget('bg'), str(theme.TABLE_ROW_EVEN))
            self.assertEqual(table.row_pool[1]['boxes'][0].cget('bg'), str(theme.TABLE_ROW_ODD))
            self.assertEqual(table.page, 1)
        self.assertFalse(self.errors, self.errors)

    def test_table_pool_alignment_pagination_audio_and_dpi(self):
        self.app.show_view('verbs'); self.app.update()
        table = self.app.views['verbs'].preview_table
        identities = [id(row['frame']) for row in table.row_pool]
        for scaling in (1.0, 1.25, 1.5, 1.0):
            ctk.set_widget_scaling(scaling); self.app.update()
            header = [(box.winfo_x(), box.winfo_width()) for box in table.header['boxes']]
            row = [(box.winfo_x(), box.winfo_width()) for box in table.row_pool[0]['boxes']]
            self.assertEqual(row, header)
        table.page_var.set('2'); table.jump_to_page(); self.app.update()
        self.assertEqual(table.page, 1)
        self.assertEqual(identities, [id(row['frame']) for row in table.row_pool])
        self.assertLessEqual(sum(bool(row['frame'].winfo_manager()) for row in table.row_pool), 10)
        for column, control in table.row_pool[0]['audios'].items():
            control.invoke()
            self.app.speak.assert_called_with(table.audio_texts[10][column])
        table.search_var.set('a'); table._search_now(); self.app.update()
        self.assertEqual(table.page, 0)
        self.assertFalse(self.errors, self.errors)

    def test_quantity_widgets_background_preparation_and_exam_completion(self):
        self.app.show_view('vocabulary'); self.app.update()
        view = self.app.views['vocabulary']
        count = view.quantity_control
        count.variable.set('3')
        self.assertEqual(round(count.slider.get()), 3)
        count.slider._canvas.event_generate('<Button-1>', x=80, y=10)
        self.app.update()
        self.assertEqual(int(count.variable.get()), round(count.slider.get()))
        count.variable.set('1'); view.test_mode.set('Opción Múltiple')
        self.click(view.start_button)
        self.until(lambda: view.current_mode == 'exam')
        self.assertEqual(len(view.questions), 1)
        correct = view.questions[0]['correct_answer']
        control = next(button for button, answer in view.option_buttons if answer == correct)
        self.click(control)
        self.click(view.next_btn)
        self.assertEqual(view.current_mode, 'results')
        self.assertEqual(view.exam_score, 1)
        self.assertTrue(view.stats_saved)
        self.assertFalse(self.errors, self.errors)

    def test_large_verb_preparation_keeps_gui_alive_and_reports_session_latency(self):
        self.app.show_view('verbs'); self.app.update()
        view = self.app.views['verbs']
        # Crear los widgets una vez; medir luego sesiones con la interfaz ya preparada.
        view._mode_changed('Modo Completo')
        view.quantity_menu.set('10')
        view.start_exam()
        self.until(lambda: view.current_mode == 'exam')
        view.cancel_exam(); self.app.update()
        view.quantity_menu.set('Todos')
        owner, worker_threads, samples = threading.get_ident(), [], {}
        def prepare(*args, **kwargs):
            worker_threads.append(threading.get_ident())
            return exam_engine.build_verb_questions(*args, **kwargs)
        with patch('gui.views.verbs_view.build_verb_questions', side_effect=prepare):
            for mode in ('Escritura Libre', 'Opción Múltiple'):
                latencies = []
                for _ in range(3):
                    view._mode_changed('Modo Completo')
                    view.test_mode.set(mode)
                    exam_engine._similarity.cache_clear()
                    heartbeat = []
                    started = time.perf_counter()
                    view.start_exam()
                    pulse = self.app.after(0, lambda: heartbeat.append(view._preparing))
                    try:
                        self.until(lambda: view.current_mode == 'exam')
                        self.app.update_idletasks()
                    finally:
                        self.app.after_cancel(pulse)
                    latencies.append(time.perf_counter() - started)
                    self.assertEqual(len(view.questions), len(view.all_verbs) * 4)
                    self.assertTrue(all(bool(q['options']) == (mode == 'Opción Múltiple') for q in view.questions))
                    if mode == 'Opción Múltiple':
                        self.assertEqual(heartbeat, [True], 'Tk debe atender eventos mientras se prepara el examen.')
                    view.cancel_exam(); self.app.update()
                samples[mode] = {'seconds': latencies, 'median': statistics.median(latencies)}
        self.assertTrue(worker_threads)
        self.assertTrue(all(thread != owner for thread in worker_threads))
        print('LATENCIA_SESION_VERBOS ' + json.dumps(samples, ensure_ascii=False), flush=True)

    def test_verb_completion_after_changing_fields_and_response_mode(self):
        self.app.show_view('verbs'); self.app.update()
        view = self.app.views['verbs']
        before = profile_store.load_profile()['stats']['completed_exams']
        view.eval_mode.set('Personalizado'); view._mode_changed('Personalizado')
        view.quantity_menu.set('Personalizado'); view.quantity_control.set(1)
        view.secondary_menu.set('Ninguna')
        for index, (mode, primary, field) in enumerate((
                ('Escritura Libre', 'Pasado', 'past_simple'),
                ('Opción Múltiple', 'Participio', 'past_participle')), 1):
            view.primary_menu.set(primary); view.test_mode.set(mode)
            self.click(view.start_button)
            self.until(lambda: view.current_mode == 'exam')
            self.assertEqual(len(view.questions), 1)
            question = view.questions[0]
            self.assertEqual(question['field'], field)
            if mode == 'Escritura Libre':
                view.entry_field.insert(0, question['correct_answer'])
                self.click(view.submit_btn)
            else:
                control = next(button for button, answer in view.option_buttons if answer == question['correct_answer'])
                self.click(control)
            self.click(view.next_btn)
            self.assertEqual(view.exam_score, 1)
            self.assertTrue(view.stats_saved)
            self.assertEqual(profile_store.load_profile()['stats']['completed_exams'], before + index)
            view.cancel_exam(); self.app.update()

    def test_scroll_bindings_and_position_survive_repeated_navigation(self):
        for name in self.app.view_classes:
            self.app.show_view(name)
        self.app.show_view('review')
        self.app.show_view('verbs'); self.app.update()
        view = self.app.views['verbs']
        view._manual_scroll('moveto', 0.3); self.app.update()
        position = view._parent_canvas.yview()[0]
        bindings = {sequence: self.app.bind(sequence) for sequence in ('<MouseWheel>', '<Button-4>', '<Button-5>')}
        for _ in range(3):
            for name in self.app.view_classes:
                self.app.show_view(name); self.app.update()
                self.assertTrue(self.app.views[name].winfo_viewable())
                self.assertTrue(self.app._active_panel()._parent_frame.winfo_ismapped())
                self.assertTrue(all(not other.winfo_viewable()
                                    for key, other in self.app.views.items() if key != name))
        self.app.show_view('verbs'); self.app.update()
        self.assertAlmostEqual(view._parent_canvas.yview()[0], position, places=3)
        self.assertEqual(set(self.app._scroll_router.frames), set(self.app._session_views()))
        for sequence, script in bindings.items():
            self.assertEqual(self.app.bind(sequence), script)
        self.assertEqual(self.app.bind_all('<MouseWheel>'), '')

    def test_dpi_change_does_not_remap_inactive_views(self):
        for name in self.app.view_classes:
            self.app.show_view(name)
        self.app.show_view('verbs'); self.app.update()
        for scaling in (1.25, 1.5, 1.0):
            ctk.set_widget_scaling(scaling)
            self.app.update()
            mapped = [name for name, view in self.app.views.items() if view.winfo_viewable()]
            self.assertEqual(mapped, ['verbs'])
        for name in self.app.view_classes:
            self.app.show_view(name); self.app.update()
            self.assertTrue(self.app.views[name].winfo_viewable())
            self.assertTrue(self.app._active_panel()._parent_frame.winfo_ismapped())

    def test_scroll_wheel_on_horizontal_bar_does_not_move_vertical_panel(self):
        self.app.geometry('1000x700')  # Fuerza desbordamiento con las columnas adaptables.
        self.app.show_view('verbs'); self.app.update()
        view = self.app.views['verbs']
        view._manual_scroll('moveto', 0.3); self.app.update()
        table = view.preview_table
        table.viewport.xview_moveto(0)
        vertical = view._parent_canvas.yview()
        control = table.horizontal_bar._canvas
        with patch.object(self.app, 'winfo_containing', return_value=control):
            control.event_generate('<MouseWheel>', delta=-120)
            self.app.update()
        self.assertEqual(view._parent_canvas.yview(), vertical)
        self.assertGreater(table.viewport.xview()[0], 0)
        # Arrastre real del scrollbar vertical: debe cancelar el movimiento
        # pendiente de la rueda y actualizar la misma posición del Canvas.
        self.app.preferences['reduce_motion'] = False
        view.scroll_pixels(-240)
        control = view._scrollbar._canvas
        control.event_generate('<Button-1>', x=max(1, control.winfo_width()//2), y=control.winfo_height()-10)
        control.event_generate('<B1-Motion>', x=max(1, control.winfo_width()//2), y=control.winfo_height()//2)
        control.event_generate('<ButtonRelease-1>')
        self.app.update()
        self.assertIsNone(view._scroll_job)
        self.assertNotEqual(view._parent_canvas.yview(), vertical)
        self.assertGreaterEqual(view._parent_canvas.yview()[0], 0)
        self.assertLessEqual(view._parent_canvas.yview()[1], 1)

    def test_rapid_scrolling_resize_and_dpi_keep_widgets_and_valid_bounds(self):
        self.app.show_view('verbs'); self.app.update()
        view = self.app.views['verbs']
        self.app.preferences['reduce_motion'] = False
        row_ids = [id(row['frame']) for row in view.preview_table.row_pool]
        canvas = view._parent_canvas
        for scaling in (1.0, 1.25, 1.5, 1.0):
            ctk.set_widget_scaling(scaling)
            self.app.geometry('1100x740' if scaling > 1 else '1260x820')
            self.app.update()
            view._manual_scroll('moveto', 0.3)
            for amount in (240, 240, -240, -240, 240, -480):
                view.scroll_pixels(amount)
                self.app.update()
            self.until(lambda: view._scroll_job is None)
            self.assertGreaterEqual(canvas.yview()[0], 0)
            self.assertLessEqual(canvas.yview()[1], 1)
            self.assertEqual([id(row['frame']) for row in view.preview_table.row_pool], row_ids)
        view.scroll_pixels(240)
        view._manual_scroll('moveto', 0.2)
        self.assertIsNone(view._scroll_job)
        self.assertAlmostEqual(canvas.yview()[0], 0.2, places=3)
        self.assertFalse(self.errors, self.errors)

    def test_destroy_scrolling_frame_and_clicked_button_leaves_no_invalid_callback(self):
        self.app.show_view('verbs'); self.app.update()
        view = self.app.views['verbs']
        before = len(self.app._scroll_router.frames)
        nested = SmoothScrollableFrame(view.config_container, height=100)
        nested.pack(fill='x')
        control = AnimatedButton(nested, text='Cerrar prueba', command=lambda: None)
        control.pack()
        ctk.CTkLabel(nested, text='Contenido de prueba', height=500).pack()
        self.app.update()
        background_errors = []
        self.app.tk.createcommand('capture_scroll_error', lambda error: background_errors.append(str(error)))
        self.app.tk.eval('proc bgerror {message} {capture_scroll_error $message}')
        try:
            control._on_enter(); control._on_release()
            nested.scroll_pixels(240)
            nested.destroy()
            self.assertEqual(len(self.app._scroll_router.frames), before)
            elapsed = []
            self.app.after(180, lambda: elapsed.append(True))
            self.until(lambda: bool(elapsed))
            self.assertEqual(background_errors, [])
        finally:
            self.app.tk.eval('rename bgerror {}')
            self.app.tk.deletecommand('capture_scroll_error')

    def test_navigation_cancels_pending_session_and_scroll(self):
        self.app.show_view('verbs'); self.app.update()
        view = self.app.views['verbs']
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        def work():
            entered.set()
            release.wait(2)
            finished.set()
            return [{'term':'test'}]
        try:
            with patch.object(view, 'start_session') as start:
                self.app.preferences['reduce_motion'] = False
                view.scroll_pixels(240)
                view.prepare_exam(work, 'Escritura Libre')
                self.until(entered.is_set)
                self.app.show_view('settings')
                self.assertIsNone(view._scroll_job)
                self.assertFalse(view._preparing)
                release.set()
                self.until(finished.is_set)
                elapsed = []
                self.app.after(100, lambda: elapsed.append(True))
                self.until(lambda: bool(elapsed))
                start.assert_not_called()
                self.assertEqual(self.app.active_view, 'settings')
        finally:
            release.set()

    def test_root_close_cancels_native_timers_and_next_root_starts_trackers(self):
        first = self.app
        self.assertTrue(first.tk.call('after', 'info'))
        first._close_app()
        self.assertFalse(first.tk.call('after', 'info'))
        self.app = ModernEnglishApp()
        self.app.report_callback_exception = lambda *error: self.errors.append(error)
        commands = [str(self.app.tk.call('after', 'info', ident)[0])
                    for ident in self.app.tk.splitlist(self.app.tk.call('after', 'info'))]
        self.assertTrue(any(command.endswith('update') for command in commands))
        self.assertTrue(any(command.endswith('check_dpi_scaling') for command in commands))
        self.app.update()
        self.assertFalse(self.errors, self.errors)


if __name__ == '__main__':
    unittest.main()
