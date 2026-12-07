"""Observación optativa de la interacción nativa; no modifica handlers de producción.

ENGLISHFLOW_INPUT_REPEATS=5 tests/run_isolated.py --gui --pattern diagnose_dropdown_race.py
La traza queda en un temporal, se imprime su ruta y solo se escribe al acabar cada caso.
"""
from collections import deque
import ctypes
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import tempfile
import time
from unittest.mock import patch
import unittest

import test_gui_dropdown_clicks as desktop
from gui.components.option_menu import WidthMatchedOptionMenu


class NativeTrace(desktop.DropdownClickTests):
    def setUp(self):
        super().setUp()
        self.trace=deque(maxlen=800)
        self.started=time.perf_counter()
        self.current_control=None
        self.intended=None
        self.tag='EnglishFlowNativeProbe'
        self.api=ctypes.WinDLL('user32')
        for name in ('GetFocus','GetForegroundWindow'):
            getattr(self.api,name).restype=w.HWND
        self.api.GetAncestor.argtypes=(w.HWND,w.UINT);self.api.GetAncestor.restype=w.HWND
        self.api.WindowFromPoint.argtypes=(w.POINT,);self.api.WindowFromPoint.restype=w.HWND
        self.api.GetCursorPos.argtypes=(ctypes.POINTER(w.POINT),)
        self.api.ClientToScreen.argtypes=(w.HWND,ctypes.POINTER(w.POINT))
        for sequence in ('<ButtonPress-1>','<ButtonRelease-1>','<Double-Button-1>',
                         '<FocusIn>','<FocusOut>','<Map>','<Unmap>','<Destroy>','<Configure>'):
            self.app.bind_class(self.tag,sequence,lambda event,s=sequence:self.event(s,event))
        self.addCleanup(self.save_trace)
        original=WidthMatchedOptionMenu._create_popup
        def create(control,values):
            value=original(control,values)
            for widget in (control._popup,control._listbox):
                widget.bindtags((self.tag,)+widget.bindtags())
            self.record('popup_created')
            return value
        self.patches.enter_context(patch.object(WidthMatchedOptionMenu,'_create_popup',create))

    def describe(self,widget):
        if widget is None:return None
        try:
            return dict(path=str(widget),exists=bool(widget.winfo_exists()),mapped=bool(widget.winfo_ismapped()),
                        rect=[widget.winfo_rootx(),widget.winfo_rooty(),widget.winfo_width(),widget.winfo_height()],
                        hwnd=widget.winfo_id())
        except Exception as error:return {'path':str(widget),'unavailable':str(error)}

    def snapshot(self):
        control=self.current_control
        box=getattr(control,'_listbox',None)
        point=w.POINT();self.api.GetCursorPos(ctypes.byref(point))
        result=dict(focus=str(self.app.focus_get()),native_focus=self.api.GetFocus(),
                    foreground=self.api.GetForegroundWindow(),grab=str(self.app.grab_current()),
                    pointer=[point.x,point.y],pointer_hwnd=self.api.WindowFromPoint(point),
                    control=self.describe(control),popup=self.describe(getattr(control,'_popup',None)),
                    listbox=self.describe(box),intended=self.intended,
                    callbacks=list(self.app.tk.splitlist(self.app.tk.call('after','info'))))
        if control is not None:result['value']=control.get()
        if box is not None:
            result.update(selection=box.curselection(),active=box.index('active'),
                          selected_values=[box.get(i) for i in box.curselection()])
        return result

    def record(self,kind,**fields):
        self.trace.append(dict(ms=(time.perf_counter()-self.started)*1000,kind=kind,**fields))

    def event(self,sequence,event):
        self.record(sequence,widget=str(event.widget),x=getattr(event,'x',None),y=getattr(event,'y',None),
                    root=[getattr(event,'x_root',None),getattr(event,'y_root',None)],
                    state=getattr(event,'state',None),serial=getattr(event,'serial',None),
                    event_time=getattr(event,'time',None))

    def windows_click(self,target,x,y):
        point=w.POINT(x,y);self.api.ClientToScreen(target.winfo_id(),ctypes.byref(point))
        self.record('inject_before',target=self.describe(target),client=[x,y],screen=[point.x,point.y],
                    hit=self.api.WindowFromPoint(point),state=self.snapshot())
        super().windows_click(target,x,y)
        self.record('inject_return',state=self.snapshot())

    def choose(self,view,control,value,area='arrow',native=False):
        self.current_control=control;self.intended=value
        self.record('choose_begin',module=getattr(view,'module','settings'),value=value,control=str(control))
        try:
            super().choose(view,control,value,area,native)
            self.record('choose_passed',state=self.snapshot())
        except Exception:
            self.record('choose_failed_after_cleanup',state=self.snapshot())
            raise

    def until(self,predicate):
        try:return super().until(predicate)
        except Exception:
            self.record('timeout_before_cleanup',state=self.snapshot())
            raise

    def save_trace(self):
        folder=Path(tempfile.mkdtemp(prefix='EnglishFlow-dropdown-race-'))
        path=folder/'trace.json'
        path.write_text(json.dumps(list(self.trace),ensure_ascii=False,indent=2),encoding='utf8')
        print('DROPDOWN_TRACE '+str(path),flush=True)


def load_tests(loader,tests,pattern):
    count=int(os.environ.get('ENGLISHFLOW_INPUT_REPEATS','5'))
    if not 1<=count<=10:raise ValueError('Entre una y diez repeticiones acotadas.')
    return unittest.TestSuite(NativeTrace('test_windows_clicks_reach_popup_and_change_all_views') for _ in range(count))
