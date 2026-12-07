"""Regresiones de scroll, trabajo asíncrono, caché y tablas sin servidor gráfico."""
import json
import tempfile
import threading
import time
import tkinter as tk
import unittest
import weakref
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from core.catalog_cache import cached_value, clear_cache, read_json_cached
from core.catalog_actions import _merge
from core.config_store import load_config, update_config
from core.context_examples import context_sentence
from core.storage import write_json
from core.tasks import TaskRunner
from gui import theme
from gui.components.table import PagedTable
from gui.scrolling import ScrollMotion, ScrollRouter, SmoothScrollableFrame, wheel_pixels


def wait_for(predicate):
    deadline = time.monotonic() + 2
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError('La tarea no terminó en el tiempo de prueba.')
        time.sleep(0.002)


class ScrollTests(unittest.TestCase):
    def test_fractional_mouse_and_touchpad_deltas_are_not_discarded(self):
        self.assertAlmostEqual(wheel_pixels(1, platform='win32')[1], -0.4)
        self.assertEqual(wheel_pixels(-120, platform='win32'), (0, 48))
        self.assertEqual(wheel_pixels(2, platform='darwin'), (0, -2))
        self.assertEqual(wheel_pixels(number=4), (0, -48))
        self.assertEqual(wheel_pixels(number=5), (0, 48))
        packed = ((-7 & 65535) << 16) | (12 & 65535)
        self.assertEqual(wheel_pixels(packed, touchpad=True), (7, -12))

    def test_motion_settles_with_a_finite_number_of_frames(self):
        motion = ScrollMotion()
        motion.push(120, 1000)
        positions = []
        for _ in range(120):
            position, settled = motion.advance(0.016, 1000)
            positions.append(position)
            if settled:
                break
        self.assertTrue(settled)
        self.assertLess(len(positions), 40)
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(positions[-1], 120)

    def test_reversing_scroll_does_not_wait_for_old_momentum(self):
        motion = ScrollMotion()
        motion.reset(200)
        motion.push(300, 1000)
        before, _ = motion.advance(0.016, 1000)
        motion.push(-30, 1000)
        after, _ = motion.advance(0.016, 1000)
        self.assertLess(after, before)
        motion.push(-10000, 1000)
        self.assertEqual(motion.target, 0)
        motion.push(10000, 500)
        self.assertEqual(motion.target, 500)
        position, _ = motion.advance(0.016, 10)
        self.assertLessEqual(position, 10)

    def test_separate_subpixel_gestures_accumulate_despite_canvas_rounding(self):
        class Canvas:
            position = 0
            def yview(self): return (self.position / 1000, 0.2)
            def yview_moveto(self, fraction): self.position = round(fraction * 1000)
        canvas = Canvas()
        frame = SimpleNamespace(_scroll_job=None, _motion=ScrollMotion(), _parent_canvas=canvas,
            _extent=lambda: (1000, 800),
            winfo_toplevel=lambda: SimpleNamespace(preferences={'reduce_motion': True}),
            stop_scrolling=Mock(), after=Mock())
        for _ in range(10):
            SmoothScrollableFrame.scroll_pixels(frame, 0.4)
        self.assertEqual(canvas.position, 4)
        frame.after.assert_not_called()

    def test_router_binds_only_scroll_events_once_and_cleans_its_bindings(self):
        root = Mock()
        root.tk.call.side_effect = tk.TclError('Tk 8')
        root.bind.side_effect = ['wheel', 'up', 'down']
        router = ScrollRouter(root)
        sequences = [call.args[0] for call in root.bind.call_args_list]
        self.assertEqual(sequences, ['<MouseWheel>', '<Button-4>', '<Button-5>'])
        root.bind_all.assert_not_called()
        router.close()
        self.assertEqual(root.unbind.call_count, 3)
        self.assertFalse(router.bindings)

    def test_router_dispatches_only_to_hovered_frame_or_horizontal_table(self):
        class Node:
            def __init__(self, master=None): self.master = master
        frame = Node(); frame.scroll_pixels = Mock(); frame.winfo_ismapped = lambda: True
        table = Node(frame); table.scroll_horizontal = Mock()
        cell = Node(table)
        router = ScrollRouter.__new__(ScrollRouter)
        router.root = SimpleNamespace(winfo_containing=lambda x, y: None)
        router.frames = weakref.WeakSet([frame])
        event = SimpleNamespace(widget=cell, delta=-120, state=0, num='??')
        with patch('gui.scrolling.sys.platform', 'win32'):
            self.assertEqual(router.dispatch(event), 'break')
            frame.scroll_pixels.assert_called_once_with(48)
            event.state = 1
            self.assertEqual(router.dispatch(event), 'break')
            table.scroll_horizontal.assert_called_once_with(48)
            event.widget = Node(); event.state = 0
            self.assertIsNone(router.dispatch(event))
            # Un editor conserva el desplazamiento propio.
            event.widget = tk.Text.__new__(tk.Text); event.widget.master = frame
            self.assertIsNone(router.dispatch(event))
        self.assertEqual(frame.scroll_pixels.call_count, 1)

    def test_hiding_view_cancels_scroll_and_pending_widget_work(self):
        child = SimpleNamespace(suspend_pending=Mock(), winfo_children=lambda: [])
        view = SimpleNamespace(stop_scrolling=Mock(), winfo_children=lambda: [child])
        SmoothScrollableFrame.suspend_interactions(view)
        view.stop_scrolling.assert_called_once()
        child.suspend_pending.assert_called_once()


class TaskTests(unittest.TestCase):
    def setUp(self):
        self.runner = TaskRunner()

    def tearDown(self):
        self.runner.close()
        self.runner._thread.join(2)
        self.assertFalse(self.runner._thread.is_alive())

    def test_work_runs_off_gui_and_completion_only_runs_when_gui_polls(self):
        main = threading.get_ident()
        worker, callbacks = [], []
        entered, release = threading.Event(), threading.Event()
        def slow():
            worker.append(threading.get_ident())
            entered.set(); release.wait(2)
            return 42
        try:
            self.runner.submit('prepare', slow, lambda value: callbacks.append((threading.get_ident(), value)), self.fail)
            self.assertTrue(entered.wait(1))
            self.assertTrue(self.runner._thread.daemon)
            interpreter = tk.Tcl(); events = []
            interpreter.after(0, lambda: events.append(True)); interpreter.eval('update')
            self.assertEqual(events, [True])
            self.assertNotEqual(worker, [main])
            self.assertFalse(callbacks)
        finally:
            release.set()
        wait_for(lambda: not self.runner._results.empty())
        self.assertFalse(callbacks)
        self.runner.poll()
        self.assertEqual(callbacks, [(main, 42)])

    def test_duplicate_jobs_are_refused_and_only_latest_cancelled_key_completes(self):
        entered, release = threading.Event(), threading.Event()
        result, cancelled = [], []
        def slow():
            entered.set(); release.wait(2)
            return 'old'
        try:
            self.assertTrue(self.runner.submit('exam', slow, result.append, self.fail, lambda: cancelled.append(True)))
            self.assertTrue(entered.wait(1))
            self.assertFalse(self.runner.submit('exam', lambda: 'duplicate', result.append, self.fail))
            self.runner.cancel('exam')
            self.assertTrue(self.runner.submit('exam', lambda: 'new', result.append, self.fail))
        finally:
            release.set()
        wait_for(lambda: self.runner._results.qsize() == 2)
        self.runner.poll()
        self.assertEqual(result, ['new'])
        self.assertEqual(cancelled, [True])
        self.assertFalse(self.runner.busy('exam'))

    def test_a_failed_task_does_not_stop_following_jobs(self):
        errors, result = [], []
        def fail(): raise ValueError('PDF no legible')
        with self.assertLogs('EnglishFlow', level='ERROR'):
            self.runner.submit('bad', fail, result.append, errors.append)
            self.runner.submit('good', lambda: 'ok', result.append, errors.append)
            wait_for(lambda: self.runner._results.qsize() == 2)
        self.runner.poll()
        self.assertEqual(result, ['ok'])
        self.assertEqual(str(errors[0]), 'PDF no legible')

    def test_poll_is_bounded_and_close_discards_callbacks(self):
        results = []
        for i in range(20):
            self.runner.submit(str(i), lambda value=i: value, results.append, self.fail)
        wait_for(lambda: self.runner._results.qsize() == 20)
        self.runner.poll()
        self.assertEqual(len(results), 8)
        self.runner.close(); self.runner.poll(100)
        self.assertEqual(len(results), 8)
        self.assertFalse(self.runner.submit('later', lambda: 1, results.append, self.fail))


class CatalogAndPreferencesTests(unittest.TestCase):
    def setUp(self):
        clear_cache()
        self.temporary = tempfile.TemporaryDirectory()
        self.folder = Path(self.temporary.name)

    def tearDown(self):
        clear_cache(); self.temporary.cleanup()

    def test_cache_is_invalidated_after_atomic_json_replacement(self):
        path = self.folder / 'words.json'
        write_json(path, ['first'])
        self.assertEqual(read_json_cached(path), ['first'])
        write_json(path, ['second'])
        self.assertEqual(read_json_cached(path), ['second'])

    def test_callers_cannot_mutate_cached_catalogs(self):
        path = self.folder / 'words.json'; write_json(path, {})
        loader = Mock(return_value=[{'translation': 'original'}])
        first = cached_value('words', [path], loader)
        first[0]['translation'] = 'changed'
        second = cached_value('words', [path], loader)
        self.assertEqual(second[0]['translation'], 'original')
        self.assertEqual(loader.call_count, 1)

    def test_editing_context_examples_is_reflected_without_restart(self):
        path = self.folder / 'examples.json'
        with patch('core.context_examples.EXAMPLES_JSON', path):
            write_json(path, {'vocabulary': {'apple': 'I eat an apple.'}})
            self.assertEqual(context_sentence('apple'), 'I eat an apple.')
            write_json(path, {'vocabulary': {'apple': 'The apple is fresh.'}})
            self.assertEqual(context_sentence('apple'), 'The apple is fresh.')

    def test_import_keeps_existing_words_from_other_lessons(self):
        old = {'id': 1, 'word': 'apple', 'translation': 'manzana', 'book': 'Libro 1', 'lesson': 1}
        new = {'id': 1, 'word': 'pear', 'translation': 'pera', 'book': 'Libro 1', 'lesson': 2}
        path = self.folder / 'vocabulary.json'
        with patch('core.catalog_actions.parser.load_vocabulary', return_value=[old]), \
             patch('core.catalog_actions.parser.VOCABULARY_JSON', path):
            result = _merge([new, new])
        self.assertEqual({row['word'] for row in result}, {'apple', 'pear'})
        self.assertEqual(len(result), 2)
        self.assertEqual(json.loads(path.read_text())['total'], 2)

    def test_legacy_config_gets_defaults_and_new_preferences_persist(self):
        path = self.folder / 'config.json'
        write_json(path, {'theme': 'Dark Navy'})
        config = load_config(path)
        self.assertEqual(config['scroll_speed'], 'Normal')
        self.assertFalse(config['reduce_motion'])
        update_config(path, scroll_speed='Suave', reduce_motion=True)
        self.assertTrue(load_config(path)['reduce_motion'])
        self.assertEqual(load_config(path)['scroll_speed'], 'Suave')
        with self.assertRaises(ValueError): update_config(path, reduce_motion='false')
        with self.assertRaises(ValueError): update_config(path, scroll_speed='invalid')


class TablePaletteTests(unittest.TestCase):
    def tearDown(self):
        theme.select_theme('Dark Navy')

    def test_native_cells_follow_the_theme_keep_dividers_and_zebra(self):
        def row(index, category='Verb'):
            cell = Mock(); cell.cget.return_value = category
            return {'header': False, 'index': index, 'color': theme.TEXT_INNER,
                    'frame': Mock(), 'boxes': [Mock()], 'cells': [cell], 'audios': {}}
        table = SimpleNamespace(badge_column=None, _badge_color=PagedTable._badge_color)
        even, odd = row(0), row(1)
        for name in theme.PALETTES:
            theme.select_theme(name)
            PagedTable._paint_row(table, even); PagedTable._paint_row(table, odd)
            self.assertEqual(even['cells'][0].configure.call_args.kwargs['bg'], str(theme.TABLE_ROW_EVEN))
            self.assertEqual(odd['cells'][0].configure.call_args.kwargs['bg'], str(theme.TABLE_ROW_ODD))
            self.assertNotEqual(str(theme.TABLE_ROW_EVEN), str(theme.TABLE_ROW_ODD))
            self.assertEqual(even['cells'][0].configure.call_args.kwargs['fg'], str(theme.TEXT_INNER))
            even['frame'].configure.assert_called_with(bg=str(theme.TABLE_GRID))
        table.badge_column = 0
        PagedTable._paint_row(table, even)
        self.assertEqual(even['cells'][0].configure.call_args.kwargs['bg'], str(theme.BADGE_VERB))

    def test_theme_traversal_reaches_native_table_hook(self):
        native_table = SimpleNamespace(winfo_children=lambda: [], apply_theme=Mock())
        root = SimpleNamespace(winfo_children=lambda: [native_table])
        with patch('gui.theme.install_defaults'), patch('customtkinter.set_appearance_mode'):
            import customtkinter as ctk
            theme.apply_to_tree(root, ctk)
        native_table.apply_theme.assert_called_once()


if __name__ == '__main__':
    unittest.main()
