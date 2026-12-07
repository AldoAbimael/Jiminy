"""A/B optativo, datos sintéticos y procesos frescos por caso.

tests/run_isolated.py --gui --pattern diagnose_canvas_prototype.py
Cada caso mide tres ráfagas sin capturas y luego captura otras tres ráfagas.
Los tiempos de comando/idle NO son FPS ni una medición del compositor.
"""
import argparse
import ctypes
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest

import customtkinter as ctk
from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from canvas_table_prototype import CanvasTablePrototype, sample_records
from diagnose_rendering import window_bounds
from gui.components.table import PagedTable
from gui.scrolling import SmoothScrollableFrame


def summary(values):
    ordered = sorted(values)
    return {'n':len(values), 'median':statistics.median(values),
            'p95':ordered[min(len(ordered)-1, math.ceil(.95*len(ordered))-1)],
            'min':min(values), 'max':max(values)} if values else {'n':0}


def memory():
    """Memoria de proceso Win32, incluye Tk/Tcl; no solo objetos Python."""
    if sys.platform != 'win32':
        return None
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_ = [('cb',wintypes.DWORD),('PageFaultCount',wintypes.DWORD)] + [
            (name,ctypes.c_size_t) for name in ('PeakWorkingSetSize','WorkingSetSize',
             'QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage','QuotaPeakNonPagedPoolUsage',
             'QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage','PrivateUsage')]
    kernel = ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi = ctypes.WinDLL('psapi',use_last_error=True)
    psapi.GetProcessMemoryInfo.argtypes = (wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD)
    counters = Counters(); counters.cb = ctypes.sizeof(counters)
    if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(),ctypes.byref(counters),counters.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    return {k:getattr(counters,k)/1048576 for k in ('WorkingSetSize','PrivateUsage','PeakWorkingSetSize')}


def pump(root, milliseconds):
    done = tk.BooleanVar(root,False)
    root.after(milliseconds,lambda:done.set(True))
    root.wait_variable(done)


def widgets(widget):
    return 1+sum(widgets(child) for child in widget.winfo_children())


def run_case(kind, scale, output):
    root = ctk.CTk()
    root.geometry('960x650+20+20')
    root.title(f'EnglishFlow · prototipo aislado · {kind} · escala {scale}')
    root.attributes('-topmost',True)
    root.preferences = {'reduce_motion':True}
    ctk.set_widget_scaling(scale)
    errors = []
    root.report_callback_exception = lambda *error:errors.append(str(error))
    root.update()  # Inicializar CTk una vez; ninguna llamada update en las ráfagas.
    # Adaptador del diagnóstico: la escala solicitada se multiplica por el DPI
    # detectado por CTk. Tk nativo no aplica ese multiplicador automáticamente.
    effective_scale = ctk.ScalingTracker.get_widget_scaling(root)
    records = sample_records(1000)
    before = memory()
    started = time.perf_counter()
    if kind == 'current':
        shell = SmoothScrollableFrame(root,fg_color='#0f172a')
        shell.pack(fill='both',expand=True)
        table = PagedTable(shell,'Tabla sintética',list(('Infinitivo','Pasado','Participio',
                           'Gerundio','Significado','Tipo / bloque')),expanded=True,
                           speak=lambda text:None,audio_columns=(0,1,2,3),
                           column_widths=[190,170,180,180,250,170])
        table.pack(fill='x')
        table.set_rows([r.cells for r in records],audio_texts=[r.audio for r in records])
        def move(fraction):
            height,limit = shell._extent()
            shell._parent_canvas.yview_moveto(fraction*limit/height)
    elif kind == 'nested':
        shell = SmoothScrollableFrame(root,fg_color='#0f172a')
        shell.pack(fill='both',expand=True)
        table = CanvasTablePrototype(shell,records,scale=effective_scale)
        table.configure(height=round(900*effective_scale))
        table.grid_propagate(False)
        table.pack(fill='x')
        def move(fraction):
            height,limit = shell._extent()
            shell._parent_canvas.yview_moveto(fraction*limit/height)
    else:
        shell = table = CanvasTablePrototype(root,records,page_size=1000 if kind=='virtual1000' else 10,scale=effective_scale)
        table.pack(fill='both',expand=True)
        def move(fraction):
            table.offset_y = fraction*max(0,table.heights[-1]-table.canvas.winfo_height())
            table.render()
    pump(root,150)
    build_ms = (time.perf_counter()-started)*1000-150
    after = memory()
    extent = shell._extent()[1] if kind in ('current','nested') else table.heights[-1]-table.canvas.winfo_height()
    if extent <= 0:raise AssertionError('Caso sin desplazamiento vertical: no es un benchmark válido')
    result = {'kind':kind,'scale':scale,'effective_scale':effective_scale,'vertical_extent':extent,
              'tk':root.tk.call('info','patchlevel'),
              'ctk':ctk.__version__,'python':sys.version,'tk_pixels_per_inch':root.winfo_fpixels('1i'),
              'records':1000,'page_size':1000 if kind=='virtual1000' else 10,
              'build_and_layout_ms_approx':build_ms,'memory_before_mib':before,'memory_built_mib':after,
              'widgets':widgets(root),'samples':[],'captures':{}}
    def burst(pattern, count=72, capture=False):
        pictures = []
        stop = threading.Event()
        bounds = window_bounds(root)
        def grab():
            try:
                for _ in range(8):
                    if stop.wait(.025):break
                    pictures.append(ImageGrab.grab(bbox=bounds))
            except Exception as error:
                errors.append(repr(error))
        worker = threading.Thread(target=grab,daemon=True) if capture else None
        if worker:worker.start()
        commands, idle, delays = [],[],[]
        done = tk.BooleanVar(root,False)
        cpu0,wall0 = time.process_time(),time.perf_counter()
        def tick(index=0,expected=None):
            t0 = time.perf_counter()
            if expected is not None:delays.append(max(0,t0-expected)*1000)
            fraction = ((index%12)/11 if index//12%2==0 else 1-(index%12)/11)
            if pattern=='down':fraction = (index%24)/23
            if pattern=='up':fraction = 1-(index%24)/23
            move(fraction)
            if pattern=='horizontal':
                if kind=='current':table.viewport.xview_moveto(fraction)
                else:table.xview('moveto',fraction); table.render()
            commands.append((time.perf_counter()-t0)*1000)
            def completed():
                idle.append((time.perf_counter()-t0)*1000)
            root.after_idle(completed)
            if index+1<count:root.after(8,tick,index+1,time.perf_counter()+.008)
            else:root.after_idle(lambda:done.set(True))
        watchdog = root.after(10000,lambda:done.set(True))
        root.after(0,tick)
        root.wait_variable(done)
        root.after_cancel(watchdog)
        wall,cpu = time.perf_counter()-wall0,time.process_time()-cpu0
        stop.set()
        if worker:
            worker.join(2)
            if worker.is_alive():raise AssertionError('Capturador no terminó')
        if len(commands)!=count or errors:raise AssertionError((len(commands),errors))
        if capture:
            for i,picture in enumerate(pictures):picture.save(output/f'{kind}-{scale}-{pattern}-{i}.png')
        return {'command_ms':summary(commands),'event_to_idle_ms':summary(idle),'queue_delay_ms':summary(delays),
                'cpu_ms':cpu*1000,'wall_ms':wall*1000,'cpu_percent_one_core':100*cpu/wall,
                'captures':len(pictures)}
    for _ in range(3):
        move(.5); pump(root,30)
        result['samples'].append(burst('reverse'))
    result['memory_after_stress_mib'] = memory()
    result['widgets_after_stress'] = widgets(root)
    if kind!='current':
        result['pool_rows'] = len(table.pool)
        result['canvas_items'] = len(table.canvas.find_all())
        result['row_widgets'] = len(table.canvas.winfo_children())
    for pattern in ('up','down','reverse','horizontal'):
        result['captures'][pattern] = burst(pattern,count=48,capture=True)['captures']
    for size in ('650x450','1100x740','800x550'):
        root.geometry(size+'+20+20'); pump(root,120)
        ImageGrab.grab(bbox=window_bounds(root)).save(output/f'{kind}-{scale}-resize-{size}.png')
    root.withdraw(); root.deiconify(); pump(root,120)
    ImageGrab.grab(bbox=window_bounds(root)).save(output/f'{kind}-{scale}-restored.png')
    result['errors'] = errors
    root.destroy()
    (output/f'{kind}-{scale}.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    if errors:raise AssertionError(errors)


class CanvasComparison(unittest.TestCase):
    def test_fresh_processes(self):
        output = Path(tempfile.mkdtemp(prefix='EnglishFlow-canvas-stage5-'))
        results = []
        for scale in (1.0,1.25,1.5):
            for kind in ('current','virtual10','virtual1000','nested'):
                child = subprocess.run([sys.executable,'-X','utf8','-B',__file__,'--case',kind,
                                        '--scale',str(scale),'--output',str(output)],capture_output=True,text=True,
                                       encoding='utf8',timeout=90)
                self.assertEqual(child.returncode,0,child.stdout+child.stderr)
                self.assertNotIn('invalid command',child.stderr.lower())
                results.append(json.loads((output/f'{kind}-{scale}.json').read_text(encoding='utf8')))
                print(f'CANVAS_CASE {kind} {scale}: completado',flush=True)
        (output/'results.json').write_text(json.dumps(results,indent=2),encoding='utf8')
        print(f'CANVAS_STAGE5_EVIDENCE {output}',flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--case',required=True,choices=('current','virtual10','virtual1000','nested'))
    parser.add_argument('--scale',type=float,default=1)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    from run_isolated import protect_project
    protect_project(Path(os.environ['ENGLISHFLOW_READONLY_ROOT']))
    run_case(args.case,args.scale,args.output)
