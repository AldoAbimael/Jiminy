"""Diagnostico opcional del timeout de la prueba grafica existente, aislado."""
import json
import os
from pathlib import Path
import types
import unittest
from unittest.mock import patch
import zipfile
import faulthandler
import time
from core import exam_engine

import test_gui_smoke as desktop
from gui.components import common


class SessionTimeoutDiagnostic(unittest.TestCase):
    setUpClass = classmethod(desktop.DesktopInteractionTests.setUpClass.__func__)
    setUp = desktop.DesktopInteractionTests.setUp
    close_app = desktop.DesktopInteractionTests.close_app

    def until(self, predicate):
        try:
            return desktop.DesktopInteractionTests.until(self, predicate)
        except AssertionError:
            view = self.app.views.get('verbs')
            print('SESSION_TIMEOUT_STATE ' + json.dumps({
                'active_view': self.app.active_view, 'mode': view.current_mode,
                'preparing': view._preparing, 'response': getattr(view, 'answer_mode', None),
                'selected_response': view.test_mode.get(), 'questions': len(view.questions),
                'quantity_preset': view.quantity_menu.get(),
                'quantity': view.quantity_control.variable.get(),
                'feedback': view.verb_feedback.cget('text'),
                'worker_alive': self.app.jobs._thread.is_alive(),
                'pending_jobs': list(self.app.jobs._pending),
                'queued_work': self.app.jobs._tasks.qsize(),
                'queued_results': self.app.jobs._results.qsize(),
                'gui_errors': [str(error) for error in self.errors]}), flush=True)
            faulthandler.dump_traceback()
            raise

    def run_large_session(self):
        original = exam_engine.build_verb_questions
        def timed(*args, **kwargs):
            started, cpu = time.perf_counter(), time.process_time()
            try:
                return original(*args, **kwargs)
            finally:
                print('SESSION_WORK_FINISHED ' + json.dumps({
                    'seconds':time.perf_counter()-started, 'cpu':time.process_time()-cpu,
                    'options':kwargs.get('include_options',True)}), flush=True)
        with patch.object(exam_engine, 'build_verb_questions', side_effect=timed):
            desktop.DesktopInteractionTests.test_large_verb_preparation_keeps_gui_alive_and_reports_session_latency(self)

    def test_current_selector(self):
        self.run_large_session()

    def test_selector_from_initial_backup(self):
        root = Path(os.environ['ENGLISHFLOW_READONLY_ROOT'])
        archives = sorted(root.glob('backups/correccion-desplegables-*/antes-de-corregir.zip'))
        if not archives:
            self.skipTest('No hay respaldo previo para esta comparacion opcional.')
        archive = archives[-1]
        with zipfile.ZipFile(archive) as z:
            code = z.read('gui/components/option_menu.py').decode('utf-8')
        legacy = types.ModuleType('initial_option_menu_diagnostic')
        exec(compile(code, 'initial_option_menu_diagnostic.py', 'exec'), legacy.__dict__)
        with patch.object(common, 'WidthMatchedOptionMenu', legacy.WidthMatchedOptionMenu):
            self.run_large_session()
