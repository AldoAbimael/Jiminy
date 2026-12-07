"""Diagnóstico optativo de entrada: estado real de foco y coordenadas, sin parches GUI."""
import ctypes
from ctypes import wintypes as w
import json
import unittest

import test_gui_dropdown_clicks as dropdown
import test_gui_quantity_interaction as quantity


def state(case):
    api = ctypes.WinDLL('user32')
    api.GetForegroundWindow.restype = w.HWND
    api.GetFocus.restype = w.HWND
    api.GetAncestor.argtypes = (w.HWND, w.UINT)
    api.GetAncestor.restype = w.HWND
    return dict(tk_focus=str(case.app.focus_get()), native_focus=api.GetFocus(),
                foreground=api.GetForegroundWindow(), root=api.GetAncestor(case.app.winfo_id(), 2),
                grab=str(case.app.grab_current()))


class ClickProbe(dropdown.DropdownClickTests):
    def windows_click(self, target, x, y):
        api = ctypes.WinDLL('user32')
        api.GetClientRect.argtypes = (w.HWND, ctypes.POINTER(w.RECT))
        rect = w.RECT()
        api.GetClientRect(target.winfo_id(), ctypes.byref(rect))
        print('NATIVE_COORDINATES ' + json.dumps(dict(widget=str(target),point=[x,y],
              tk_size=[target.winfo_width(), target.winfo_height()],client=[rect.right,rect.bottom],
              state=state(self))), flush=True)
        super().windows_click(target, x, y)


class FocusProbe(quantity.QuantityInteractionTests):
    def press_mouse(self, target, x, y, native=False):
        before=state(self)
        super().press_mouse(target,x,y,native)
        print('FOCUS_MOUSE ' + json.dumps(dict(widget=str(target),native=native,
                                               before=before,after=state(self))),flush=True)

    def edit(self, count, value):
        super().edit(count,value)
        print('FOCUS_EDIT ' + json.dumps(dict(length=len(value),raw=value[:25],state=state(self))),flush=True)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([
        ClickProbe('test_windows_clicks_reach_popup_and_change_all_views'),
        FocusProbe('test_entry_margins_resize_dpi_disabled_and_exam_focus'),
        FocusProbe('test_commit_limits_both_views_without_interrupting_partial_edits'),
    ])
