"""Reproducción optativa con filas ficticias, independiente de EnglishFlow.

Windows: .venv/Scripts/python.exe -X utf8 -B tests/run_isolated.py --gui --pattern diagnose_rendering.py
Las capturas registran pintura durante el movimiento; no afirman ausencia de artefactos.
El hilo de captura solo lee píxeles y no accede a objetos de Tk.
"""
import json
import os
import statistics
import sys
from pathlib import Path
import tempfile
import threading
import time
import tkinter as tk
import unittest

import customtkinter as ctk
from PIL import ImageGrab
from gui.scrolling import ScrollMotion


def window_bounds(root):
    """Rectángulo físico del cliente: ImageGrab no usa las unidades DPI de Tk."""
    if sys.platform=='win32':
        import ctypes
        from ctypes import wintypes
        api=ctypes.WinDLL('user32',use_last_error=True)
        api.GetClientRect.argtypes=(wintypes.HWND,ctypes.POINTER(wintypes.RECT))
        api.ClientToScreen.argtypes=(wintypes.HWND,ctypes.POINTER(wintypes.POINT))
        # Pillow captura píxeles físicos. Consultar Win32 en ese mismo espacio
        # y restaurar inmediatamente el contexto del hilo; no cambia Windows.
        hwnd=root.winfo_id()
        dpi_context=getattr(api,'SetThreadDpiAwarenessContext',None)
        previous=None
        if dpi_context is not None:
            dpi_context.argtypes=(ctypes.c_void_p,)
            dpi_context.restype=ctypes.c_void_p
            previous=dpi_context(ctypes.c_void_p(-4))
        rect=wintypes.RECT(); origin=wintypes.POINT()
        try:
            if not (api.GetClientRect(hwnd,ctypes.byref(rect)) and
                    api.ClientToScreen(hwnd,ctypes.byref(origin))):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            if previous:dpi_context(previous)
        return (origin.x,origin.y,origin.x+rect.right,origin.y+rect.bottom)
    return (root.winfo_rootx(),root.winfo_rooty(),root.winfo_rootx()+root.winfo_width(),
            root.winfo_rooty()+root.winfo_height())


class RenderingDiagnostics(unittest.TestCase):
    def pump(self, root, milliseconds):
        done = tk.BooleanVar(root, value=False)
        root.after(milliseconds, lambda: done.set(True))
        root.wait_variable(done)

    def test_native_and_ctk_rows(self):
        captures = Path(tempfile.mkdtemp(prefix='EnglishFlow-minimal-scroll-'))
        results = {}
        kinds=('tk','ctk','ctk_deferred','canvas_items','tk_place','ctk_root')
        selected=os.environ.get('ENGLISHFLOW_RENDER_CASES')
        if selected:
            requested=selected.split(',')
            if not set(requested).issubset(kinds):raise ValueError('Unknown rendering case')
            kinds=tuple(requested)
        for kind in kinds:
            root = ctk.CTk() if kind=='ctk_root' else tk.Tk()
            root.title('Prueba aislada de pintura: ' + kind)
            root.geometry('1000x650+20+20')
            root.attributes('-topmost', True)
            errors, pictures = [], []
            events={'Expose':0,'Configure':0}
            def count_event(name):
                def counted(event):events[name]+=1
                return counted
            for name in events:root.bind('<'+name+'>',count_event(name),add='+')
            root.report_callback_exception = lambda *error: errors.append(str(error))
            worker = None
            try:
                if kind.startswith('tk') or kind=='canvas_items':
                    canvas = tk.Canvas(root, highlightthickness=0, bg='#0f172a')
                    canvas.pack(fill='both', expand=True)
                    if kind!='canvas_items':
                        frame = tk.Frame(canvas, bg='#0f172a')
                        if kind=='tk_place':
                            frame.place(x=0,y=0,relwidth=1)
                        else:
                            window = canvas.create_window(0, 0, window=frame, anchor='nw')
                            frame.bind('<Configure>', lambda event: canvas.configure(scrollregion=canvas.bbox('all')))
                            canvas.bind('<Configure>', lambda event: canvas.itemconfigure(window, width=event.width))
                else:
                    frame = ctk.CTkScrollableFrame(root, fg_color='#0f172a')
                    frame.pack(fill='both', expand=True)
                    canvas = frame._parent_canvas
                    if kind in ('ctk_deferred','ctk_root'):
                        # Variante de diagnóstico, limitada a esta barra temporal.
                        # La aplicación usa ViewportScrollbar para evitar ese flush.
                        frame._scrollbar._canvas.update_idletasks = lambda: None
                for index in range(60):
                    text = f'FILA {index+1:02d} — prueba de pintura'
                    background = '#1e293b' if index % 2 else '#334155'
                    if kind=='canvas_items':
                        canvas.create_rectangle(0,index*52,1400,index*52+50,fill=background,outline='')
                        canvas.create_text(500,index*52+25,text=text,fill='white',font=('Segoe UI',14))
                    elif kind.startswith('tk'):
                        control = tk.Label(frame, text=text, bg=background, fg='white', font=('Segoe UI',14))
                        control.pack(fill='x', ipady=12, pady=1)
                    else:
                        control = ctk.CTkLabel(frame, text=text, fg_color=background, text_color='white', height=50)
                        control.pack(fill='x', pady=1)
                if kind=='canvas_items':canvas.configure(scrollregion=(0,0,1000,60*52))
                if kind=='ctk_root':
                    # Una sola inicialización: CTk.update muestra la ventana
                    # que su constructor retira para configurar el título.
                    root.update()
                self.pump(root, 250)
                self.assertTrue(root.winfo_ismapped())
                self.assertGreater(root.winfo_width(),100)
                results[kind]={'tk':root.tk.call('info','patchlevel'),'patterns':{}}
                for direction in ('up','down','reverse'):
                    canvas.yview_moveto(0.5)
                    if kind=='tk_place':frame.place_configure(y=-round(frame.winfo_height()*.5))
                    self.pump(root,100)
                    bounds=window_bounds(root)
                    initial_events=dict(events)
                    pictures=[]
                    stop_capture=threading.Event()
                    def capture():
                        try:
                            for _ in range(8):
                                if stop_capture.wait(.04):break
                                pictures.append(ImageGrab.grab(bbox=bounds))
                        except Exception as error:errors.append(str(error))
                    height=frame.winfo_height() if kind=='tk_place' else canvas.bbox('all')[3]
                    limit=max(0,height-canvas.winfo_height())
                    motion=ScrollMotion(); motion.reset(.5*height if kind=='tk_place' else canvas.yview()[0]*height)
                    timings=[]; delays=[]
                    done=tk.BooleanVar(root,value=False)
                    def move(index=0,expected=None):
                        started=time.perf_counter()
                        if expected is not None:delays.append(max(0,started-expected)*1000)
                        pixels=(-96 if direction=='up' else 96 if direction=='down' else
                                96 if index//5%2 else -96)
                        motion.push(pixels,limit)
                        position,_=motion.advance(.016,limit)
                        if kind=='tk_place':frame.place_configure(y=-round(position))
                        else:canvas.yview_moveto(position/height)
                        timings.append((time.perf_counter()-started)*1000)
                        if index<39:root.after(16,move,index+1,time.perf_counter()+.016)
                        else:done.set(True)
                    worker=threading.Thread(target=capture,daemon=True); worker.start()
                    deadline=root.after(5000,lambda:done.set(True))
                    root.after(0,move)
                    root.wait_variable(done); root.after_cancel(deadline)
                    stop_capture.set(); worker.join(1)
                    self.assertFalse(worker.is_alive())
                    self.assertEqual(len(timings),40)
                    self.assertFalse(errors,errors)
                    for index,picture in enumerate(pictures):
                        picture.save(captures/f'{kind}-{direction}-{index}.png')
                    results[kind]['patterns'][direction]={'captures':len(pictures),'ticks':len(timings),
                        'callback_median_ms':statistics.median(timings),
                        'queue_delay_median_ms':statistics.median(delays),'queue_delay_max_ms':max(delays),
                        'events':{name:events[name]-initial_events[name] for name in events}}
                # Ocultar/mostrar y redimensionar sin alterar datos ni el sistema DPI.
                root.withdraw(); root.deiconify(); root.geometry('900x600+20+20')
                self.pump(root,100)
                ImageGrab.grab(bbox=window_bounds(root)).save(captures/f'{kind}-resized.png')
            finally:
                if worker is not None:
                    worker.join(1)
                for ident in root.tk.splitlist(root.tk.call('after','info')):
                    root.tk.call('after','cancel',ident)
                root.destroy()
                from customtkinter.windows.widgets.appearance_mode.appearance_mode_tracker import AppearanceModeTracker
                from customtkinter.windows.widgets.scaling.scaling_tracker import ScalingTracker
                AppearanceModeTracker.app_list = [app for app in AppearanceModeTracker.app_list if app is not root]
                ScalingTracker.window_widgets_dict.pop(root,None)
                ScalingTracker.window_dpi_scaling_dict.pop(root,None)
                if not AppearanceModeTracker.app_list:
                    AppearanceModeTracker.update_loop_running = False
                if not ScalingTracker.window_widgets_dict:
                    ScalingTracker.update_loop_running = False
        (captures/'results.json').write_text(json.dumps(results,indent=2),encoding='utf8')
        print('RENDER_DIAGNOSTICS '+json.dumps({'captures':str(captures),'results':results}),flush=True)
