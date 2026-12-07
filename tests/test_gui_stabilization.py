"""Recorridos de persistencia de la demostración; ejecutar con run_isolated --gui."""
import gc
import unittest
from unittest.mock import Mock, patch

import customtkinter as ctk

from core import difficult_store, profile_store
from gui.app import ModernEnglishApp
import test_gui_smoke as desktop


class DemonstrationFlowTests(unittest.TestCase):
    setUpClass = classmethod(desktop.DesktopInteractionTests.setUpClass.__func__)
    setUp = desktop.DesktopInteractionTests.setUp
    close_app = desktop.DesktopInteractionTests.close_app
    click = desktop.DesktopInteractionTests.click
    until = desktop.DesktopInteractionTests.until

    def start_one_word(self):
        self.app.show_view('vocabulary'); self.app.update()
        view = self.app.views['vocabulary']
        view.quantity_control.variable.set('1')
        view.test_mode.set('Escritura Libre')
        self.click(view.start_button)
        self.until(lambda: view.current_mode == 'exam')
        self.assertEqual(len(view.questions), 1)
        return view

    def test_wrong_answer_two_reviews_and_restart_preserve_progress(self):
        before = profile_store.load_profile()['stats']['completed_exams']
        view = self.start_one_word()
        view.entry_field.insert(0, '__respuesta incorrecta de prueba__')
        self.click(view.submit_btn); self.click(view.next_btn)
        self.assertEqual(view.exam_score, 0)
        self.assertTrue(view.stats_saved)
        self.until(lambda: not self.app.answers.needs_delivery and not self.app.answers.pending)
        self.assertEqual(len(difficult_store.pending_errors()), 1)
        for mode in ('Escritura Libre', 'Opción Múltiple'):
            self.app.show_view('review'); self.app.update()
            review = self.app.views['learning'].review
            review.test_mode.set(mode)
            self.click(review.start_button)
            self.until(lambda: review.current_mode == 'exam')
            answer = review.questions[0]['correct_answer']
            if mode == 'Escritura Libre':
                review.entry_field.insert(0, answer); self.click(review.submit_btn)
            else:
                control = next(b for b, value in review.option_buttons if value == answer)
                self.click(control)
            self.click(review.next_btn)
            self.assertTrue(review.stats_saved)
            review.cancel_exam(); self.app.update()
            self.until(lambda: not self.app.answers.needs_delivery and not self.app.answers.pending)
        self.assertFalse(difficult_store.pending_errors())
        self.assertEqual(review.start_button.cget('state'), 'disabled')
        saved = profile_store.load_profile()
        self.assertEqual(saved['stats']['completed_exams'], before + 3)
        ids = [item['id'] for item in saved['exam_history']]
        self.assertEqual(len(ids), len(set(ids)))
        self.app._close_app()
        self.until(lambda: self.app.closed)
        self.assertTrue(self.app.closed)
        self.assertFalse(self.errors, self.errors)
        gc.collect()
        self.app = ModernEnglishApp()
        self.errors = []
        self.app.report_callback_exception = lambda *error: self.errors.append(error)
        self.app.speak = Mock()
        self.app.update()
        self.assertEqual(self.app.profile['stats'], saved['stats'])
        self.assertEqual([item['id'] for item in self.app.profile['exam_history']], ids)
        self.assertEqual(self.app.views['dashboard'].metric_labels['exams'].cget('text'), str(before + 3))
        self.assertFalse(difficult_store.pending_errors())

    def test_failed_result_save_keeps_window_and_retry_counts_once(self):
        view = self.start_one_word()
        before = profile_store.load_profile()['stats']['completed_exams']
        view.entry_field.insert(0, view.questions[0]['correct_answer'])
        self.click(view.submit_btn)
        with patch('gui.app.record_exam', side_effect=OSError('disco de prueba no disponible')):
            self.click(view.next_btn)
            self.assertEqual(view.current_mode, 'results')
            self.assertFalse(view.stats_saved)
            self.assertFalse(view.request_exit_exam())
            with patch('gui.app.messagebox.showerror') as message:
                self.app._close_app()
                message.assert_called_once()
            self.assertFalse(self.app.closed)
            self.assertEqual(profile_store.load_profile()['stats']['completed_exams'], before)
        view._persist_result(); view._persist_result()
        self.assertTrue(view.stats_saved)
        self.assertEqual(profile_store.load_profile()['stats']['completed_exams'], before + 1)
        self.assertFalse(self.errors, self.errors)

    def test_sidebar_width_is_restored_after_exam_at_each_scale(self):
        for scale in (1.0,1.25,1.5):
            ctk.set_widget_scaling(scale); self.app.update()
            before=self.app.sidebar.winfo_width()
            view=self.start_one_word()
            view.cancel_exam(); self.app.update()
            after=self.app.sidebar.winfo_width()
            print(f'SIDEBAR_GEOMETRY scale={scale} before={before} after={after}',flush=True)
            self.assertEqual(after,before)
            self.assertFalse(self.app.sidebar.grid_propagate())
