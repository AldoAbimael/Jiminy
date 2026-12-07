"""Regresiones de geometría, rutas de rueda y vida útil de callbacks."""
import tkinter as tk
import unittest
import weakref
from types import SimpleNamespace
from unittest.mock import Mock, patch

import customtkinter as ctk
from gui.lifecycle import cancel_widget_callbacks
from gui.scrolling import ScrollRouter, SmoothScrollableFrame, ViewportScrollbar


class Node:
    def __init__(self, master=None):
        self.master = master


class ScrollLifecycleTests(unittest.TestCase):
    def router(self, hovered):
        router = ScrollRouter.__new__(ScrollRouter)
        router.root = SimpleNamespace(winfo_containing=lambda *args: hovered)
        router.frames = weakref.WeakSet()
        return router

    def event(self, widget, shift=False):
        return SimpleNamespace(widget=widget, delta=-120, state=int(shift), num='??', x_root=1, y_root=1)

    def test_scrollbar_wheel_does_not_also_scroll_its_parent(self):
        frame = Node()
        frame.scroll_pixels, frame.scroll_horizontal = Mock(), Mock()
        frame.winfo_ismapped = lambda: True
        bar = ctk.CTkScrollbar.__new__(ctk.CTkScrollbar)
        bar.master = frame
        canvas = Node(bar)
        router = self.router(canvas)
        router.frames.add(frame)
        for shift in (False, True):
            self.assertIsNone(router.dispatch(self.event(canvas, shift)))
        frame.scroll_pixels.assert_not_called()
        frame.scroll_horizontal.assert_not_called()

    def test_blank_canvas_routes_to_its_content_frame(self):
        frame = Node()
        frame.scroll_pixels = Mock()
        frame.winfo_ismapped = lambda: True
        canvas = Node()
        canvas._scroll_frame = weakref.ref(frame)
        router = self.router(canvas)
        router.frames.add(frame)
        self.assertEqual(router.dispatch(self.event(canvas)), 'break')
        frame.scroll_pixels.assert_called_once()

    def test_position_only_configure_does_not_rewrite_region(self):
        canvas = Mock()
        canvas.bbox.return_value = (0,0,100,1000)
        frame = SimpleNamespace(_scroll_region_size=None, _parent_canvas=canvas)
        for y in range(100):
            SmoothScrollableFrame._update_scroll_region(frame, SimpleNamespace(width=100,height=1000,y=-y))
        canvas.configure.assert_called_once_with(scrollregion=(0,0,100,1000))
        SmoothScrollableFrame._update_scroll_region(frame, SimpleNamespace(width=120,height=900))
        self.assertEqual(canvas.configure.call_count, 2)

    def test_scrollbar_avoids_nested_idle_processing_and_restores_canvas(self):
        bar = ViewportScrollbar.__new__(ViewportScrollbar)
        original = Mock()
        bar._canvas = SimpleNamespace(update_idletasks=original)
        other = Mock()
        def draw(self, *_):
            self._canvas.update_idletasks()
            other.update_idletasks()
        with patch.object(ctk.CTkScrollbar, '_draw', draw):
            bar._draw()
        original.assert_not_called()
        other.update_idletasks.assert_called_once()
        self.assertIs(bar._canvas.update_idletasks, original)
        with patch.object(ctk.CTkScrollbar, '_draw', side_effect=ValueError('draw failure')):
            with self.assertRaises(ValueError):
                bar._draw()
        self.assertIs(bar._canvas.update_idletasks, original)

    def test_unchanged_scrollbar_values_do_not_redraw(self):
        bar = ViewportScrollbar.__new__(ViewportScrollbar)
        bar._start_value, bar._end_value = 0.0, 0.5
        with patch.object(ctk.CTkScrollbar, 'set') as original:
            bar.set('0.0', '0.5')
            original.assert_not_called()
            bar.set('0.1', '0.6')
            original.assert_called_once_with(0.1, 0.6)

    def test_settling_motion_does_not_move_same_pixel_again(self):
        canvas = Mock()
        canvas.yview.return_value = (0.1, 0.5)
        frame = SimpleNamespace(_scroll_job='old', winfo_exists=lambda: True, winfo_ismapped=lambda: True,
            _last_tick=0, _extent=lambda:(1000,600), _parent_canvas=canvas,
            _motion=SimpleNamespace(advance=lambda *args:(100.1,True)))
        SmoothScrollableFrame._scroll_tick(frame)
        self.assertIsNone(frame._scroll_job)
        canvas.yview_moveto.assert_not_called()

    def test_cancel_callbacks_keeps_other_owners_and_is_idempotent(self):
        interpreter = tk.Tcl()
        def owner():
            widget = tk.Misc()
            widget.tk, widget.master, widget._tclCommands = interpreter.tk, None, []
            return widget
        first, second = owner(), owner()
        calls = []
        first.after(0, lambda: calls.append('cancelled timer'))
        first.after_idle(lambda: calls.append('cancelled idle'))
        second.after(0, lambda: calls.append('survivor'))
        self.assertEqual(len(cancel_widget_callbacks(first)), 2)
        self.assertEqual(cancel_widget_callbacks(first), set())
        interpreter.eval('update')
        self.assertEqual(calls, ['survivor'])
