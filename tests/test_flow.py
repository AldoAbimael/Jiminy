"""Pruebas de controladores sin pantalla. No sustituyen una prueba visual de Tk."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core import profile_store
from core.profile_store import load_profile
from gui.app import ModernEnglishApp
from gui.views.exam_view import ExamView
from gui.views.vocabulary_view import VocabularyView
from gui.widgets import PagedTable


class Widget:
    def __init__(self, value=''):
        self.value = value
        self.options = {}
        self.visible = False

    def get(self): return self.value
    def set(self, value): self.value = value
    def configure(self, **kwargs): self.options.update(kwargs)
    def pack(self, **kwargs): self.visible = True
    def pack_forget(self): self.visible = False
    def bind(self, *args, **kwargs): pass
    def unbind(self, *args, **kwargs): pass
    def focus_set(self): pass
    def winfo_children(self): return []


class FlowTests(unittest.TestCase):
    def test_general_menu_resets_specific_filter(self):
        applied = []
        view = SimpleNamespace(specific_menu=Widget('Solo Lección 1'),
                               _apply_filters=lambda: applied.append(True))
        VocabularyView._on_range_changed(view, 'Lecciones 11-20')
        self.assertEqual(view.specific_menu.get(), 'Todas del bloque (11-20)')
        self.assertIn('Solo Lección 20', view.specific_menu.options['values'])
        self.assertNotIn('Solo Lección 1', view.specific_menu.options['values'])
        self.assertEqual(len(applied), 1)

    def test_vocabulary_sampling_reaches_entire_filter(self):
        rows = [{'word': str(i), 'translation': str(i), 'lesson': 1} for i in range(100)]
        exams = []
        view = SimpleNamespace(filtered_words=rows, all_words=rows, _selected_count=lambda: 3, _apply_filters=lambda: None,
                               test_mode=Widget('Escritura Libre'),
                               prepare_exam=lambda work, mode: exams.append(work()))
        with patch('gui.views.vocabulary_view.random.sample', return_value=rows[-3:]):
            VocabularyView.start_exam(view)
        self.assertEqual({q['term'] for q in exams[0]}, {'97', '98', '99'})

    def test_pagination_never_creates_more_than_ten_rows(self):
        pool = [{"frame": Widget(), "cells": [Widget()], "audios": {}, "signature": None} for _ in range(10)]
        table = SimpleNamespace(PAGE_SIZE=10, page=0, rows=[(i,) for i in range(23)], row_colors=[],
                                title='Test', title_label=Widget(), page_label=Widget(),
                                previous_button=Widget(), next_button=Widget(),
                                row_pool=pool, empty_label=Widget(), page_var=Widget(),
                                page_entry=Widget(), page_feedback=Widget(), badge_column=None, header={"height": 48},
                                viewport=Widget(), _total_width=600, audio_columns=(),
                                _row_height=lambda values: 64, _paint_row=lambda row: None)
        original_ids = [id(row) for row in pool]
        def visible_values():
            return [row['cells'][0].options['text'] for row in pool if row['frame'].visible]
        PagedTable.render(table)
        self.assertEqual(visible_values(), [str(i) for i in range(10)])
        self.assertEqual(table.previous_button.options['state'], 'disabled')
        table.page = 1; PagedTable.render(table)
        self.assertEqual(visible_values(), [str(i) for i in range(10,20)])
        table.page = 999; PagedTable.render(table)
        self.assertEqual(visible_values(), ['20','21','22'])
        self.assertEqual(table.page, 2)
        self.assertEqual(table.next_button.options['state'], 'disabled')
        self.assertEqual(original_ids, [id(row) for row in table.row_pool])

    def test_table_collapse_keeps_page(self):
        table = SimpleNamespace(expanded=True, toggle_button=Widget(), body=Widget(),
                                page=2, render=lambda: None)
        PagedTable.toggle(table)
        self.assertFalse(table.expanded)
        self.assertFalse(table.body.visible)
        PagedTable.toggle(table)
        self.assertTrue(table.body.visible)
        self.assertEqual(table.page, 2)

    def make_session(self, answer_mode='Escritura Libre'):
        return SimpleNamespace(
            current_mode='exam', is_answering=True, visible=True, current_q_idx=0,
            questions=[{'term':'tree','prompt':'Significado','correct_answer':'árbol'}],
            _pause_timer=lambda: None, exam_score=0, exam_history=[], option_buttons=[],
            answer_mode=answer_mode, entry_field=Widget(), submit_btn=Widget(),
            feedback_container=Widget(), sudden_death=False,
            _advance_to_next_question=lambda: None, _next_event=lambda: None,
            writing_strictness='Tolerante', app=SimpleNamespace(record_answer=lambda *a, **k: None),
            module='vocabulary', session_id='test', feedback_label=Widget(), score_label=Widget(),
            next_btn=Widget(), refresh_data=lambda: None)

    def test_double_submission_counts_once_and_accepts_accents(self):
        view = self.make_session()
        with patch('gui.views.exam_view.label', return_value=Widget()), patch('gui.views.exam_view.button', return_value=Widget()):
            ExamView._submit_answer(view, '  ARBOL  ')
            ExamView._submit_answer(view, 'incorrecto')
        self.assertEqual(view.exam_score, 1)
        self.assertEqual(len(view.exam_history), 1)
        self.assertEqual(view.entry_field.options['state'], 'disabled')

    def test_hidden_view_cannot_answer_or_advance(self):
        view = self.make_session(); view.visible = False
        ExamView._submit_answer(view, 'arbol')
        self.assertEqual(view.exam_history, [])
        view.is_answering = False
        ExamView._advance_to_next_question(view)
        self.assertEqual(view.current_q_idx, 0)

    def test_timeout_is_an_error(self):
        view = self.make_session()
        with patch('gui.views.exam_view.label', return_value=Widget()), patch('gui.views.exam_view.button', return_value=Widget()):
            ExamView._submit_answer(view, 'arbol', timed_out=True)
        self.assertEqual(view.exam_score, 0)
        self.assertTrue(view.exam_history[0]['timed_out'])

    def test_cancel_does_not_persist_result(self):
        modes = []
        view = self.make_session()
        view._pause_clock = lambda: None
        view.session_id = 'session'
        view._switch_mode = modes.append
        ExamView.cancel_exam(view)
        self.assertIsNone(view.session_id)
        self.assertEqual(modes, ['config'])
        self.assertFalse(view.is_answering)

    def test_timer_pauses_at_remaining_time(self):
        cancelled = []
        view = SimpleNamespace(timer_id='timer', timer_deadline=110.0, timer_remaining=10.0,
                               after_cancel=cancelled.append)
        with patch('gui.views.exam_view.time.monotonic', return_value=104.5):
            ExamView._pause_timer(view)
        self.assertEqual(view.timer_remaining, 5.5)
        self.assertIsNone(view.timer_deadline)
        self.assertEqual(cancelled, ['timer'])

    def test_finished_exam_updates_persistent_profile_and_consumers(self):
        refreshed = []
        app = SimpleNamespace(refresh_profile_views=refreshed.append, flush_pending=lambda: None)
        with tempfile.TemporaryDirectory() as directory, patch.object(profile_store, 'PROFILE_JSON', Path(directory)/'profile.json'):
            ModernEnglishApp.finish_exam(app, 'session-a', 'verbs', 3, 4, 10)
            self.assertEqual(refreshed[-1]['stats']['completed_exams'], 1)
            self.assertEqual(load_profile()['stats']['global_accuracy'], 75.0)
            ModernEnglishApp.finish_exam(app, 'session-a', 'verbs', 3, 4, 10)
            self.assertEqual(load_profile()['stats']['completed_exams'], 1)

    def test_failed_save_can_retry_without_losing_result(self):
        saved = []
        view = SimpleNamespace(stats_saved=False, session_id='retry', module='vocabulary',
                               exam_score=1, exam_history=[{}], elapsed_seconds=5,
                               save_label=Widget(), retry_save_button=Widget(),
                               app=SimpleNamespace(finish_exam=lambda *args: (_ for _ in ()).throw(OSError('test'))))
        ExamView._persist_result(view)
        self.assertFalse(view.stats_saved)
        self.assertTrue(view.retry_save_button.visible)
        view.app.finish_exam = lambda *args: saved.append(args)
        ExamView._persist_result(view)
        self.assertTrue(view.stats_saved)
        self.assertFalse(view.retry_save_button.visible)
        ExamView._persist_result(view)
        self.assertEqual(len(saved), 1)


if __name__ == '__main__':
    unittest.main()
