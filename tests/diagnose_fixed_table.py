"""Etapa 5B: páginas equivalentes y movimiento exterior idéntico A/B/C.

run_isolated.py --gui --pattern diagnose_fixed_table.py
PrintWindow es una ruta diferente a ImageGrab; NO observa directamente el monitor.
"""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest

import customtkinter as ctk
from PIL import Image, ImageGrab
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from canvas_table_prototype import CanvasTablePrototype
from fixed_table_prototype import FixedPagedTable, records_for_comparison
from diagnose_canvas_prototype import memory, pump, summary, widgets
from diagnose_rendering import window_bounds
from gui.components.table import PagedTable
from gui.scrolling import SmoothScrollableFrame


def print_client(hwnd,width,height):
    """Captura Win32 explícita del cliente. Recursos GDI siempre liberados."""
    from ctypes import wintypes as w
    user=ctypes.WinDLL('user32',use_last_error=True)
    gdi=ctypes.WinDLL('gdi32',use_last_error=True)
    user.GetDC.argtypes=(w.HWND,);user.GetDC.restype=w.HDC
    user.ReleaseDC.argtypes=(w.HWND,w.HDC)
    user.PrintWindow.argtypes=(w.HWND,w.HDC,w.UINT)
    gdi.CreateCompatibleDC.argtypes=(w.HDC,);gdi.CreateCompatibleDC.restype=w.HDC
    gdi.SelectObject.argtypes=(w.HDC,w.HANDLE);gdi.SelectObject.restype=w.HANDLE
    gdi.DeleteObject.argtypes=(w.HANDLE,);gdi.DeleteDC.argtypes=(w.HDC,)
    class Header(ctypes.Structure):
        _fields_=[('size',w.DWORD),('width',w.LONG),('height',w.LONG),('planes',w.WORD),
                  ('bits',w.WORD),('compression',w.DWORD),('image_size',w.DWORD),
                  ('xppm',w.LONG),('yppm',w.LONG),('used',w.DWORD),('important',w.DWORD)]
    header=Header(ctypes.sizeof(Header),width,-height,1,32,0,0,0,0,0,0)
    bits=ctypes.c_void_p()
    gdi.CreateDIBSection.argtypes=(w.HDC,ctypes.POINTER(Header),w.UINT,ctypes.POINTER(ctypes.c_void_p),w.HANDLE,w.DWORD)
    gdi.CreateDIBSection.restype=w.HANDLE
    dc=user.GetDC(hwnd);target=gdi.CreateCompatibleDC(dc)
    bitmap=gdi.CreateDIBSection(dc,ctypes.byref(header),0,ctypes.byref(bits),None,0)
    previous=None
    try:
        if not (dc and target and bitmap):raise ctypes.WinError(ctypes.get_last_error())
        previous=gdi.SelectObject(target,bitmap)
        ok=bool(user.PrintWindow(hwnd,target,1))
        image=Image.frombytes('RGB',(width,height),ctypes.string_at(bits,width*height*4),'raw','BGRX')
        return image,{'returned_success':ok,'extrema':image.getextrema()}
    finally:
        if previous:gdi.SelectObject(target,previous)
        if bitmap:gdi.DeleteObject(bitmap)
        if target:gdi.DeleteDC(target)
        if dc:user.ReleaseDC(hwnd,dc)


def case(kind,host,scale,out):
    root=ctk.CTk();root.geometry('960x650+20+20')
    root.title(f'5B {kind} {host} {scale}');root.attributes('-topmost',True)
    ctk.set_widget_scaling(scale);root.preferences={'reduce_motion':True}
    root.update()
    errors=[];root.report_callback_exception=lambda *e:errors.append(str(e))
    events={'Expose':0,'Configure':0}
    for name in events:
        def count(event,name=name):events[name]+=1
        root.bind('<'+name+'>',count,add='+')
    effective=ctk.ScalingTracker.get_widget_scaling(root)
    if host=='outer':
        outer=SmoothScrollableFrame(root,fg_color='#0f172a');outer.pack(fill='both',expand=True)
        mount=tk.Frame(outer,height=1600,bg='#0f172a');mount.pack(fill='x')
        mount.pack_propagate(False)
    else:
        outer=None;mount=tk.Frame(root,bg='#0f172a');mount.pack(fill='both',expand=True)
    records=records_for_comparison()
    before=memory();start=time.perf_counter()
    if kind=='A':
        table=PagedTable(mount,'Tabla sintética',list(('Infinitivo','Pasado','Participio','Gerundio','Significado','Tipo / bloque')),
                         expanded=True,speak=lambda text:None,audio_columns=(0,1,2,3),
                         column_widths=[190,170,180,180,250,170])
        table.pack(fill='x');table.set_rows([r.cells for r in records],audio_texts=[r.audio for r in records])
    elif kind=='B':
        table=CanvasTablePrototype(mount,records,page_size=10,scale=effective)
        table.font.configure(size=-round(13*effective));table._rebuild()
        table.pack(fill='both',expand=True)
    else:
        table=FixedPagedTable(mount,records,scale=effective)
        table.pack(fill='both',expand=True)
    pump(root,120)
    result={'kind':kind,'host':host,'scale':scale,'effective_scale':effective,'tk':root.tk.call('info','patchlevel'),
            'python':sys.version,'ctk':ctk.__version__,'widgets':widgets(root),'memory_before':before,'memory_built':memory(),
            'build_wait_inclusive_ms':(time.perf_counter()-start)*1000,'samples':{},'capture_metadata':[]}
    state=(-1,0)
    def set_page(page):
        nonlocal state
        if page==table.page:return
        if kind=='A':table.page=page;table.render()
        elif kind=='B':table.page=page;table._reset_page();table.render()
        else:table.change_page(page-table.page)
        state=(state[0]+1,page)
    def position(fraction):
        if outer:
            height,limit=outer._extent()
            if limit<=0:raise AssertionError('Sin recorrido exterior')
            outer._parent_canvas.yview_moveto(fraction*limit/height)
        elif kind=='B':
            table.offset_y=fraction*max(0,table.heights[-1]-table.canvas.winfo_height());table.render()
        # A y C sin contenedor no tienen recorrido vertical propio: no se mide como mejora.
    bounds=window_bounds(root)
    def sample(operation,captures=False):
        commands=[];latencies=[];delays=[];pictures=[]
        initial_events=events.copy();initial_widgets=widgets(root)
        initial_writes=getattr(table,'data_writes',0);initial_renders=getattr(table,'render_count',0)
        stop=threading.Event();done=tk.BooleanVar(root,False)
        def grab():
            for _ in range(6):
                if stop.wait(.035):break
                old=state;t0=time.perf_counter()
                try:pictures.append((ImageGrab.grab(bbox=bounds),{'before':old,'after':state,'ms':(time.perf_counter()-t0)*1000}))
                except Exception as error:errors.append(repr(error))
        worker=threading.Thread(target=grab,daemon=True) if captures else None
        if worker:worker.start()
        start=time.perf_counter();cpu=time.process_time()
        def tick(i=0,due=None):
            t0=time.perf_counter()
            if due is not None:delays.append(max(0,t0-due)*1000)
            f=(i%12)/11 if i//12%2==0 else 1-(i%12)/11
            if operation=='pages':set_page(i%10)
            else:position(i/35 if operation=='down' else 1-i/35 if operation=='up' else f)
            commands.append((time.perf_counter()-t0)*1000)
            root.after_idle(lambda:latencies.append((time.perf_counter()-t0)*1000))
            if i<35:root.after(16,tick,i+1,time.perf_counter()+.016)
            else:root.after_idle(lambda:done.set(True))
        timeout=root.after(8000,lambda:done.set(True));root.after(0,tick)
        root.wait_variable(done);root.after_cancel(timeout)
        elapsed=time.perf_counter()-start;cpu=time.process_time()-cpu
        stop.set()
        if worker:
            worker.join(2)
            if worker.is_alive():raise AssertionError('Captura pendiente')
        if len(commands)!=36 or errors:raise AssertionError((commands,errors))
        for i,(picture,metadata) in enumerate(pictures):
            filename=f'{kind}-{host}-{scale}-{operation}-{i}.png'
            picture.save(out/filename)
            result['capture_metadata'].append({'file':filename,**metadata})
        return {'command_ms':summary(commands),'to_idle_ms':summary(latencies),'queue_ms':summary(delays),
                'cpu_ms':cpu*1000,'wall_ms':elapsed*1000,'events':{n:events[n]-initial_events[n] for n in events},
                'widgets_delta':widgets(root)-initial_widgets,'data_writes':getattr(table,'data_writes',0)-initial_writes,
                'canvas_renders':getattr(table,'render_count',0)-initial_renders}
    operations=['pages']+(['reverse'] if outer or kind=='B' else [])
    for operation in operations:
        result['samples'][operation]=[sample(operation) for _ in range(3)]
    if host=='fixed' and kind=='C':
        result['overflow']=table.inspect_overflow()
    result['memory_after']=memory()
    for operation in ['pages']+(['up','down','reverse'] if outer or kind=='B' else []):
        sample(operation,captures=True)
    # Comparación de reposo: mismos datos al terminar, dos observaciones sin mutación.
    set_page(3);position(0)
    pump(root,200)
    base=f'{kind}-{host}-{scale}'
    ImageGrab.grab(bbox=bounds).save(out/f'{base}-rest-200.png')
    pump(root,400)
    ImageGrab.grab(bbox=bounds).save(out/f'{base}-rest-600.png')
    # PrintWindow sólo en reposo y desde un trabajador. Tk atiende WM_PRINT;
    # el bucle no espera mediante join bloqueante. No mide la composición real.
    # El ensayo inicial mostró captura incompleta y bloqueo con ventanas hijas.
    # Se conserva la función reproducible, pero no se vuelve a ejecutar esta vía
    # ni se utiliza para medir rendimiento o declarar ausencia de artefactos.
    result['printwindow']={'not_run':'Descartado del ensayo principal: imagen incompleta / timeout en ensayo inicial.'}
    # Geometría y escala dinámica, sin cambiar ajustes de Windows.
    for index,(size,factor) in enumerate((('650x450',1.5),('1100x740',1.0),('800x550',1.25))):
        root.geometry(size+'+20+20');ctk.set_widget_scaling(factor)
        if kind in ('B','C'):
            table.set_scale(ctk.ScalingTracker.get_widget_scaling(root))
            if kind=='B':
                table.font.configure(size=-round(13*ctk.ScalingTracker.get_widget_scaling(root)));table._rebuild()
        pump(root,150)
        ImageGrab.grab(bbox=window_bounds(root)).save(out/f'{base}-resize-{index}.png')
    for _ in range(3):
        mount.pack_forget();pump(root,20)
        mount.pack(fill='x' if outer else 'both',expand=not bool(outer));pump(root,20)
    ImageGrab.grab(bbox=window_bounds(root)).save(out/f'{base}-remapped.png')
    result['errors']=errors
    root.destroy()
    (out/f'{base}.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    if errors:raise AssertionError(errors)


class FixedComparison(unittest.TestCase):
    def test_three_strategies(self):
        out=Path(tempfile.mkdtemp(prefix='EnglishFlow-stage5b-'))
        print(f'STAGE5B_EVIDENCE {out}',flush=True)
        results=[]
        for scale in (1.0,1.5):
            for host in ('fixed','outer'):
                for kind in ('A','B','C'):
                    process=subprocess.run([sys.executable,'-X','utf8','-B',__file__,kind,host,str(scale),str(out)],
                                           capture_output=True,text=True,encoding='utf8',timeout=90)
                    self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                    self.assertNotIn('invalid command',process.stderr.lower())
                    results.append(json.loads((out/f'{kind}-{host}-{scale}.json').read_text(encoding='utf8')))
                    print(f'STAGE5B_CASE {kind} {host} {scale}: completado',flush=True)
        (out/'results.json').write_text(json.dumps(results,indent=2),encoding='utf8')


if __name__=='__main__':
    from run_isolated import protect_project
    protect_project(Path(os.environ['ENGLISHFLOW_READONLY_ROOT']))
    case(sys.argv[1],sys.argv[2],float(sys.argv[3]),Path(sys.argv[4]))
