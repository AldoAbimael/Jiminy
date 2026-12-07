"""Mediciones optativas de estabilidad sin investigar ni modificar el scrolling."""
import json
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from gui.app import ModernEnglishApp
import test_gui_smoke as desktop
from diagnose_canvas_prototype import memory, widgets
import diagnose_gui as session_diagnostics


class StabilityDiagnostics(unittest.TestCase):
    def pump(self, seconds):
        done=tk.BooleanVar(self.app,False)
        self.app.after(round(seconds*1000),lambda:done.set(True))
        self.app.wait_variable(done)

    def navigate(self,name):
        start=time.perf_counter()
        cpu=time.process_time()
        self.app.show_view(name)
        end=time.perf_counter()
        done=tk.BooleanVar(self.app,False)
        self.app.after_idle(lambda:done.set(True))
        self.app.wait_variable(done)
        return {'callback_ms':(end-start)*1000,'to_idle_ms':(time.perf_counter()-start)*1000,
                'cpu_ms':(time.process_time()-cpu)*1000}

    def test_three_window_lifecycles_navigation_and_session_work(self):
        desktop.DesktopInteractionTests.setUpClass()
        output={'windows':[],'sessions':{}}
        for iteration in range(3):
            fixture=desktop.DesktopInteractionTests('runTest')
            stamp={}
            def create():
                stamp['start']=time.perf_counter()
                app=ModernEnglishApp()
                stamp['constructor_ms']=(time.perf_counter()-stamp['start'])*1000
                app.after_idle(lambda:stamp.update(first_idle_ms=(time.perf_counter()-stamp['start'])*1000))
                return app
            try:
                with patch.object(desktop,'ModernEnglishApp',side_effect=create):fixture.setUp()
                self.app=fixture.app
                initial=memory()
                row={'startup':stamp,'first':{},'warm':{name:[] for name in self.app.view_classes},'memory_start':initial}
                for name in self.app.view_classes:row['first'][name]=self.navigate(name)
                before=widgets(self.app)
                callbacks_before=len(self.app.tk.call('after','info'))
                for _ in range(3):
                    for name in self.app.view_classes:row['warm'][name].append(self.navigate(name))
                self.pump(.15)
                row.update(widgets_before=before,widgets_after=widgets(self.app),
                           callbacks_before=callbacks_before,callbacks_after=len(self.app.tk.call('after','info')),
                           memory_after_navigation=memory())
                self.assertEqual(before,row['widgets_after'])
                if iteration==0:
                    self.app.show_view('verbs');self.pump(.05)
                    view=self.app.views['verbs']
                    view.quantity_menu.set('Personalizado');view.quantity_control.set(1)
                    view.test_mode.set('Escritura Libre')
                    # Construcción inicial de la UI fuera de las muestras de sesión caliente.
                    output['warmup_session']=session_diagnostics.GuiDiagnostics.session_sample(self,view)
                    for count in (1,len(view.all_verbs)):
                        for mode in ('Escritura Libre','Opción Múltiple'):
                            samples=[]
                            for _ in range(3):
                                view.quantity_menu.set('Personalizado');view.quantity_control.set(count)
                                view.test_mode.set(mode)
                                samples.append(session_diagnostics.GuiDiagnostics.session_sample(self,view))
                            output['sessions'][f'{count} verbos · {mode}']=samples
                self.assertFalse(fixture.errors,fixture.errors)
                thread=self.app.jobs._thread
                start=time.perf_counter();self.app._close_app()
                row['close_ms']=(time.perf_counter()-start)*1000
                thread.join(1)  # Solo verificar en el banco; el cierre de producción no espera.
                row['task_thread_stopped']=not thread.is_alive()
                self.assertTrue(row['task_thread_stopped'])
                output['windows'].append(row)
            finally:fixture.doCleanups()
        path=Path(tempfile.mkdtemp(prefix='EnglishFlow-stability-'))/'results.json'
        path.write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf8')
        print('STABILITY_EVIDENCE '+str(path),flush=True)
        print('STABILITY_RESULTS '+json.dumps(output,ensure_ascii=False),flush=True)
