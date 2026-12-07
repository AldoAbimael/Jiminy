"""Diagnóstico optativo sobre una copia aislada, fuera de la suite habitual.

Windows: .venv/Scripts/python.exe -X utf8 -B tests/run_isolated.py --gui --pattern diagnose_gui.py
No demuestra ausencia de artefactos visuales: mide eventos, trabajo y geometría.
Las capturas se limitan a la ventana de prueba y se conservan en un temporal.
"""
from collections import Counter
from contextlib import ExitStack
import json
from pathlib import Path
import random
import statistics
import tempfile
import threading
import time
import tkinter as tk
import unittest
from unittest.mock import patch

import customtkinter as ctk
from PIL import ImageGrab
from core import exam_engine
from gui.animations import AnimatedButton
from gui.scrolling import SmoothScrollableFrame
import test_gui_smoke
from diagnose_rendering import window_bounds


def stats(values):
    values = sorted(values)
    return {'count': len(values), 'median_ms': statistics.median(values) * 1000,
            'p95_ms': values[min(len(values)-1, int(len(values)*0.95))] * 1000,
            'max_ms': max(values) * 1000} if values else {'count': 0}


class GuiDiagnostics(unittest.TestCase):
    def setUp(self):
        test_gui_smoke.DesktopInteractionTests.setUpClass()
        self.desktop = test_gui_smoke.DesktopInteractionTests('runTest')
        self.addCleanup(self.desktop.doCleanups)
        self.desktop.setUp()
        self.app = self.desktop.app
        self.app.preferences['reduce_motion'] = False
        self.app.show_view('verbs')
        self.pump(0.2)

    def pump(self, seconds):
        done = tk.BooleanVar(self.app, value=False)
        self.app.after(round(seconds * 1000), lambda: done.set(True))
        self.app.wait_variable(done)

    def scroll_sample(self, view, pattern, direct=False):
        canvas, bar = view._parent_canvas, view._scrollbar
        view.stop_scrolling()
        view._manual_scroll('moveto', 0.3)
        self.pump(0.06)
        counts, scheduled, timings = Counter(), Counter(), []
        draws, heartbeat, moves = [], [], []
        depth = 0
        active = True
        emitted = False
        original_after, original_idle = tk.Misc.after, tk.Misc.update_idletasks
        original_draw, original_configure = bar._draw, canvas.configure
        original_move = canvas.yview_moveto
        original_init, original_destroy = tk.BaseWidget.__init__, tk.BaseWidget.destroy
        def after(widget, delay, function=None, *args):
            if function:
                scheduled[getattr(function, '__name__', type(function).__name__)] += 1
            return original_after(widget, delay, function, *args)
        def idle(widget):
            counts['forced_idle'] += 1
            return original_idle(widget)
        def draw(*args, **kwargs):
            nonlocal depth
            depth += 1
            counts['max_draw_depth'] = max(counts['max_draw_depth'], depth)
            start = time.perf_counter()
            try:
                return original_draw(*args, **kwargs)
            finally:
                draws.append(time.perf_counter() - start)
                depth -= 1
        def configure(*args, **kwargs):
            if 'scrollregion' in kwargs:
                counts['scrollregion_writes'] += 1
            return original_configure(*args, **kwargs)
        def move(fraction):
            before = canvas.yview()
            result = original_move(fraction)
            counts['move_calls'] += 1
            if canvas.yview() == before:
                counts['no_op_moves'] += 1
            moves.append(time.perf_counter())
            return result
        def create(widget, *args, **kwargs):
            counts['widgets_created'] += 1
            return original_init(widget, *args, **kwargs)
        def destroy(widget):
            counts['widgets_destroyed'] += 1
            return original_destroy(widget)
        def expose(event):
            counts['expose_events'] += 1
        def geometry(event):
            if event.widget is view:
                counts['content_configure_events'] += 1
        def pulse(expected):
            if active:
                now = time.perf_counter()
                heartbeat.append(max(0, now - expected))
                self.app.after(10, pulse, now + 0.010)
        def emit(index=0):
            nonlocal emitted
            start = time.perf_counter()
            if direct:
                view._manual_scroll('moveto', pattern[index])
            else:
                self.app.event_generate('<MouseWheel>', delta=pattern[index],
                    rootx=canvas.winfo_rootx()+20, rooty=canvas.winfo_rooty()+60)
            timings.append(time.perf_counter() - start)
            if index + 1 < len(pattern):
                self.app.after(4, emit, index + 1)
            else:
                emitted = True
        bindings = [(sequence, self.app.bind(sequence, callback, add='+')) for sequence, callback in
                    (('<Expose>', expose), ('<Configure>', geometry))]
        with ExitStack() as stack:
            for target, name, replacement in ((tk.Misc, 'after', after), (tk.Misc, 'update_idletasks', idle),
                    (bar, '_draw', draw), (canvas, 'configure', configure), (canvas, 'yview_moveto', move),
                    (tk.BaseWidget, '__init__', create), (tk.BaseWidget, 'destroy', destroy)):
                stack.enter_context(patch.object(target, name, replacement))
            stack.enter_context(patch.object(self.app, 'winfo_containing', return_value=view))
            self.app.after(10, pulse, time.perf_counter()+0.010)
            started = time.perf_counter()
            emit()
            deadline = time.perf_counter()+5
            while not emitted and time.perf_counter() < deadline:
                self.pump(0.02)
            self.assertTrue(emitted)
            while view._scroll_job is not None and time.perf_counter() < deadline:
                self.pump(0.02)
            elapsed = time.perf_counter()-started
            self.pump(0.05)
            active = False
        for sequence, ident in bindings:
            self.app.unbind(sequence, ident)
        return {'counts': dict(counts), 'scheduled': dict(scheduled), 'event': stats(timings),
                'scrollbar_draw': stats(draws), 'heartbeat_delay': stats(heartbeat),
                'movement_interval': stats([b-a for a,b in zip(moves, moves[1:])]),
                'elapsed_ms': elapsed*1000, 'settled': view._scroll_job is None, 'yview': canvas.yview()}

    def session_sample(self, view, queued=False):
        view._mode_changed('Modo Completo')  # Comparar siempre los mismos cuatro campos.
        stamps = {}
        released = threading.Event()
        if queued:
            self.app.jobs.submit('diagnostic-blocker', lambda: released.wait(2), lambda _: None, self.fail)
            self.app.after(200, released.set)
        original_submit = self.app.jobs.submit
        def submit(key, work, success, failure, cancelled=None):
            stamps['submitted'] = time.perf_counter()
            def measured_work():
                stamps['worker_start'] = time.perf_counter()
                result = work()
                stamps['worker_end'] = time.perf_counter()
                return result
            def measured_success(result):
                stamps['ui_start'] = time.perf_counter()
                success(result)
                stamps['ui_end'] = time.perf_counter()
                self.app.after_idle(lambda: stamps.update(idle=time.perf_counter()))
            return original_submit(key, measured_work, measured_success, failure, cancelled)
        exam_engine._similarity.cache_clear()
        random.seed(101)
        stamps['request'] = time.perf_counter()
        try:
            with patch.object(self.app.jobs, 'submit', side_effect=submit):
                view.start_exam()
                deadline = time.perf_counter()+10
                while 'idle' not in stamps and time.perf_counter() < deadline:
                    self.pump(0.01)
            self.assertIn('idle', stamps)
        finally:
            released.set()
        result = {name: (stamps[end]-stamps[start])*1000 for name,start,end in (
            ('controller_ms','request','submitted'), ('queue_ms','submitted','worker_start'),
            ('worker_ms','worker_start','worker_end'), ('delivery_ms','worker_end','ui_start'),
            ('ui_callback_ms','ui_start','ui_end'), ('idle_ms','ui_end','idle'),
            ('total_ms','request','idle'))}
        view.cancel_exam()
        self.pump(0.05)
        return result

    def test_record_diagnostics(self):
        result = {'ctk': ctk.__version__, 'tk': self.app.tk.call('info','patchlevel'),
                  'scroll': {}, 'session': {}}
        view = self.app.views['verbs']
        patterns = {'down': [-120]*32, 'up': [120]*32,
                    'reverse': [-120]*12+[120]*12+[-120]*12+[120]*12,
                    'bar': [i/40 for i in range(30)]+[i/40 for i in range(29,-1,-1)]}
        for name, pattern in patterns.items():
            result['scroll'][name] = [self.scroll_sample(view, pattern, name == 'bar') for _ in range(3)]
            print('SCROLL_COMPLETED ' + name, flush=True)
        result['wheel_bindings'] = {sequence: self.app.bind(sequence) for sequence in ('<MouseWheel>','<Button-4>','<Button-5>')}
        result['global_wheel_binding'] = self.app.bind_all('<MouseWheel>')
        # Panel pequeño, cambios de vista, geometría y escalado.
        self.app.show_view('review'); self.pump(0.05)
        result['short_panel'] = self.scroll_sample(self.app.views['learning'].review, [-120]*8+[120]*8)
        self.app.show_view('verbs'); self.pump(0.05)
        result['resize'] = []
        for scaling, geometry in ((1.25,'1100x740'), (1.5,'1200x780'), (1.0,'1260x820')):
            view.scroll_pixels(300)
            ctk.set_widget_scaling(scaling)
            self.app.geometry(geometry)
            self.pump(0.3)
            result['resize'].append({'scaling':scaling, 'extent':view._extent(), 'yview':view._parent_canvas.yview()})
        view.scroll_pixels(300)
        self.app.show_view('dashboard'); self.pump(0.1)
        result['hidden_job'] = view._scroll_job
        self.app.show_view('verbs'); self.pump(0.1)
        # El foco del puntero es simulado, sin mover el ratón real del usuario.
        table = view.preview_table
        view._manual_scroll('moveto', 0.4); self.pump(0.05)
        table.viewport.xview_moveto(0)
        before = view._parent_canvas.yview(), table.viewport.xview()
        control = table.horizontal_bar._canvas
        with patch.object(self.app, 'winfo_containing', return_value=control):
            control.event_generate('<MouseWheel>', delta=-120)
            self.pump(0.2)
        result['wheel_on_horizontal_bar'] = {'before':before, 'after':(view._parent_canvas.yview(),table.viewport.xview())}
        # Prueba de callback pendiente tras destruir un botón real.
        background_errors = []
        self.app.tk.createcommand('diagnostic_bgerror', lambda message: background_errors.append(str(message)))
        self.app.tk.eval('proc bgerror {message} {diagnostic_bgerror $message}')
        button = AnimatedButton(view, text='Prueba', command=lambda: None)
        button.pack(); self.pump(0.02)
        button._on_enter(); button._on_release(); button.destroy()
        self.pump(0.2)
        result['destroy_errors'] = background_errors
        self.app.tk.eval('rename bgerror {}')
        self.app.tk.deletecommand('diagnostic_bgerror')
        view.quantity_menu.set('Todos'); view.test_mode.set('Opción Múltiple')
        for queued in (False, True):
            result['session']['queued' if queued else 'idle'] = [self.session_sample(view,queued) for _ in range(3)]
        # Capturas separadas de las mediciones; no se capturan otras ventanas.
        captures = Path(tempfile.mkdtemp(prefix='EnglishFlow-scroll-captures-'))
        try:
            self.app.attributes('-topmost', True)
            self.app.lift()
            self.pump(0.2)
            result['view_mapping'] = {name: bool(frame._parent_frame.winfo_ismapped())
                                      for name, frame in self.app.views.items()}
            def capture(path):
                # PrintWindow puede devolver una superficie obsoleta/negra en
                # Windows. Capturar solo el rectángulo visible de esta ventana.
                ImageGrab.grab(bbox=window_bounds(self.app)).save(path)
            for direction, movements in (('up',(-480,-480,-480)),
                                         ('down',(480,480,480)),
                                         ('reverse',(-480,480,-480,480))):
                view._manual_scroll('moveto', 0.5); self.pump(0.1)
                for index, movement in enumerate(movements):
                    view.scroll_pixels(movement); self.pump(0.03)
                    capture(captures/f'{direction}-{index}.png')
            self.pump(0.4)
            capture(captures/'settled.png')
            result['captures'] = str(captures)
        except (OSError, ValueError) as error:
            result['capture_error'] = str(error)
        finally:
            self.app.attributes('-topmost', False)
        result['python_callback_errors'] = [str(error) for error in self.desktop.errors]
        (captures/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        print('GUI_DIAGNOSTICS ' + json.dumps(result, ensure_ascii=False), flush=True)
