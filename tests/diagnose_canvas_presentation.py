"""Distingue el modelo Canvas de la captura concurrente con su presentación.

Optativo: run_isolated.py --gui --pattern diagnose_canvas_presentation.py
Capturar desde el hilo Tk es SOLO un experimento de diagnóstico; no una solución.
"""
import json
from pathlib import Path
import tempfile
import threading
import time
import tkinter as tk
import unittest

import customtkinter as ctk
from PIL import ImageGrab
from canvas_table_prototype import CanvasTablePrototype, sample_records
from diagnose_rendering import window_bounds


class PresentationDiagnostics(unittest.TestCase):
    def test_model_consistency_and_capture_timing(self):
        output = Path(tempfile.mkdtemp(prefix='EnglishFlow-canvas-presentation-'))
        root = ctk.CTk()
        root.geometry('960x650+20+20')
        root.attributes('-topmost',True)
        root.update()
        errors, results = [],[]
        root.report_callback_exception = lambda *error:errors.append(str(error))
        table = CanvasTablePrototype(root,sample_records(1000),page_size=1000,
                                     scale=ctk.ScalingTracker.get_widget_scaling(root))
        table.pack(fill='both',expand=True)
        root.update()  # Solo inicialización, ninguna actualización forzada en la ráfaga.
        bounds = window_bounds(root)
        worker = None
        try:
            for mode in ('concurrent','after_idle'):
                for repeat in range(3):
                    pictures = []
                    state = (-1, ())
                    stop = threading.Event()
                    done = tk.BooleanVar(root,False)
                    def capture():
                        before = state
                        start = time.perf_counter()
                        try:
                            picture = ImageGrab.grab(bbox=bounds)
                            pictures.append((picture,{'state_before':before,'state_after':state,
                                                      'capture_ms':(time.perf_counter()-start)*1000}))
                        except Exception as error:
                            errors.append(repr(error))
                    def capture_worker():
                        for _ in range(8):
                            if stop.wait(.04):break
                            capture()
                    def tick(index=0):
                        nonlocal state
                        fraction = (index%12)/11 if index//12%2==0 else 1-(index%12)/11
                        table.offset_y = fraction*(table.heights[-1]-table.canvas.winfo_height())
                        table.render()
                        # Validar contenido y coordenadas reales dentro de Tcl, no solo Python.
                        ids = set()
                        for item,(row,column) in table.visible.items():
                            self.assertEqual(table.canvas.itemcget(item,'text'),table.lines[row][column])
                            self.assertAlmostEqual(table.canvas.coords(item)[1],
                                (table.heights[row]+table.heights[row+1])/2-table.offset_y)
                            ids.add(table.page_rows[row].ident)
                        ordered = tuple(sorted(ids))
                        self.assertEqual(ordered,tuple(range(ordered[0],ordered[-1]+1)))
                        state = index,ordered
                        if mode=='after_idle' and index%6==0:
                            root.after_idle(capture)
                        if index<47:
                            root.after(16,tick,index+1)
                        else:
                            root.after_idle(lambda:done.set(True))
                    if mode=='concurrent':
                        worker = threading.Thread(target=capture_worker,daemon=True)
                        worker.start()
                    timeout = root.after(8000,lambda:done.set(True))
                    root.after(0,tick)
                    root.wait_variable(done)
                    root.after_cancel(timeout)
                    stop.set()
                    if worker:
                        worker.join(2)
                        self.assertFalse(worker.is_alive())
                        worker = None
                    self.assertEqual(state[0],47)
                    self.assertFalse(errors,errors)
                    for index,(picture,metadata) in enumerate(pictures):
                        name = f'{mode}-{repeat}-{index}.png'
                        picture.save(output/name)
                        results.append({'file':name,**metadata})
            (output/'results.json').write_text(json.dumps(results,indent=2),encoding='utf8')
            print(f'CANVAS_PRESENTATION_EVIDENCE {output}',flush=True)
        finally:
            if worker:
                stop.set(); worker.join(2)
            for ident in root.tk.splitlist(root.tk.call('after','info')):
                root.tk.call('after','cancel',ident)
            root.destroy()
            # Limpiar únicamente esta raíz del registro global de CTk.
            from customtkinter.windows.widgets.appearance_mode.appearance_mode_tracker import AppearanceModeTracker
            from customtkinter.windows.widgets.scaling.scaling_tracker import ScalingTracker
            AppearanceModeTracker.app_list = [app for app in AppearanceModeTracker.app_list if app is not root]
            ScalingTracker.window_widgets_dict.pop(root,None)
            ScalingTracker.window_dpi_scaling_dict.pop(root,None)
            if not AppearanceModeTracker.app_list:AppearanceModeTracker.update_loop_running = False
            if not ScalingTracker.window_widgets_dict:ScalingTracker.update_loop_running = False
