"""Ejercicios y cierre con almacenamiento adaptativo aislado."""
from contextlib import closing
import sqlite3
from time import monotonic, perf_counter
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from core import difficult_store, exam_engine, pdf_parser, profile_store
from core.learning import verb_content_id
from core.learning_store import SQLiteLearningStore
from gui.app import ModernEnglishApp
import test_gui_smoke as desktop


class LearningDesktopTests(unittest.TestCase):
    setUpClass = classmethod(desktop.DesktopInteractionTests.setUpClass.__func__)
    setUp = desktop.DesktopInteractionTests.setUp
    close_app = desktop.DesktopInteractionTests.close_app
    until = desktop.DesktopInteractionTests.until
    click = desktop.DesktopInteractionTests.click

    def saved(self):
        self.until(lambda: not self.app.answers.pending and not self.app.answers.needs_delivery)

    def start_vocab(self):
        words = pdf_parser.load_vocabulary()
        question, = exam_engine.build_vocabulary_questions(words[:1], words, include_options=False)
        self.app.show_view("vocabulary")
        view = self.app.views["vocabulary"]
        view.start_session([question], "Escritura Libre")
        self.app.update()
        return view

    def test_timeout_and_deferred_close_remain_responsive_under_sqlite_lock(self):
        view = self.start_vocab()
        path = self.app.answers.integration.database
        event_id = f"{view.session_id}:0"
        baseline = profile_store.load_profile()["stats"]["completed_exams"]
        with SQLiteLearningStore(path):
            pass
        with closing(sqlite3.connect(path, isolation_level=None)) as locker:
            locker.execute("BEGIN IMMEDIATE")
            view.timer_deadline = monotonic() - 1
            started = perf_counter()
            view._tick_timer()
            enqueue_ms = (perf_counter() - started) * 1000
            view._submit_answer(view.questions[0]["correct_answer"])
            self.assertEqual(len(view.exam_history), 1)
            self.assertTrue(view.exam_history[0]["timed_out"])
            self.assertEqual(view.next_btn.cget("state"), "normal")
            view.cancel_exam()
            self.app._close_app()
            self.assertFalse(self.app.closed)
            pulse = []
            pulse_start = perf_counter()
            self.app.after(20, lambda: pulse.append((perf_counter() - pulse_start) * 1000))
            self.until(lambda: bool(pulse))
            self.assertIn(event_id, self.app.answers.pending)
            self.assertTrue(self.app.answers.busy)
            self.assertFalse(self.app.closed)
            print(f"LEARNING_LOCK enqueue_ms={enqueue_ms:.3f} heartbeat_ms={pulse[0]:.3f}", flush=True)
            locker.rollback()
        self.until(lambda: self.app.closed)
        with SQLiteLearningStore(path) as store:
            attempt, = store.attempts
            self.assertEqual(attempt.event_id, event_id)
            self.assertTrue(attempt.timed_out)
            self.assertFalse(attempt.correct)
            self.assertEqual(store.pending_deliveries(), ())
        self.assertEqual(profile_store.load_profile()["stats"]["completed_exams"], baseline)
        self.assertEqual(difficult_store.pending_errors()[0]["mistakes"], 1)
        self.assertFalse(self.app.tk.call("after", "info"))
        self.assertFalse(self.errors, self.errors)

    def test_pending_vault_effect_is_recovered_by_next_application(self):
        view = self.start_vocab()
        path = self.app.answers.integration.database
        with patch("core.difficult_store.record_answer", side_effect=OSError("bóveda no escribible")):
            view._submit_answer("incorrecta de prueba")
            self.until(lambda: "deliver" in self.app.answers.errors)
            self.assertFalse(self.app.answers.pending)
            view.cancel_exam()
            self.app._close_app()
            self.until(lambda: self.app.closed)
        with SQLiteLearningStore(path) as store:
            original, = store.attempts
            self.assertEqual(len(store.pending_deliveries()), 1)
        self.assertFalse(difficult_store.pending_errors())

        self.app = ModernEnglishApp(learning_path=path)
        self.app.report_callback_exception = lambda *error: self.errors.append(error)
        self.app.speak = Mock()
        self.saved()
        with SQLiteLearningStore(path) as store:
            self.assertEqual(store.attempts, (original,))
            self.assertEqual(store.pending_deliveries(), ())
        entry, = difficult_store.pending_errors()
        self.assertEqual(entry["mistakes"], 1)
        self.assertEqual(entry["last_seen"], original.answered_at.isoformat())
        self.assertFalse(self.errors, self.errors)

    def test_close_failure_keeps_window_and_retries_same_capture(self):
        view = self.start_vocab()
        event_id = f"{view.session_id}:0"
        with patch.object(SQLiteLearningStore, "record_once", side_effect=OSError("SQLite no escribible")), \
             patch("gui.app.messagebox.showerror") as warning:
            view._submit_answer("incorrecta de prueba")
            captured = self.app.answers.pending[event_id]
            view.cancel_exam()
            self.app._close_app()
            self.until(lambda: warning.called)
            self.assertFalse(self.app.closed)
            self.assertIs(self.app.answers.pending[event_id], captured)
            self.assertFalse(difficult_store.pending_errors())
        self.app._close_app()
        self.until(lambda: self.app.closed)
        with SQLiteLearningStore(self.app.answers.integration.database) as store:
            self.assertEqual(store.attempts, (captured.attempt,))
            self.assertEqual(store.pending_deliveries(), ())
        self.assertFalse(self.errors, self.errors)

    def test_completed_verb_fields_two_reviews_and_export_keep_separate_counts(self):
        verb = pdf_parser.load_verbs()[0]
        fields = ("past_simple", "past_participle")
        questions = exam_engine.build_verb_questions([verb], fields=fields, include_options=False)
        self.app.show_view("verbs")
        view = self.app.views["verbs"]
        baseline = profile_store.load_profile()["stats"]["completed_exams"]
        view.start_session(questions, "Escritura Libre")
        for question in questions:
            answer = question["correct_answer"] if question["field"] == fields[0] else "incorrecta de prueba"
            view._submit_answer(answer)
            view._advance_to_next_question()
        self.assertTrue(view.stats_saved)
        self.saved()
        self.app.show_view("review")
        review = self.app.views["learning"].review
        for _ in range(2):
            review.start_exam()
            self.until(lambda: review.current_mode == "exam")
            review._submit_answer(review.questions[0]["correct_answer"])
            review._advance_to_next_question()
            self.assertTrue(review.stats_saved)
            review.cancel_exam()
            self.saved()
        self.assertFalse(difficult_store.pending_errors())
        self.assertEqual(profile_store.load_profile()["stats"]["completed_exams"], baseline + 3)

        self.app.show_view("settings")
        target = profile_store.PROFILE_JSON.with_suffix(".zip")
        self.app.update()
        with patch("gui.views.settings_view.filedialog.asksaveasfilename", return_value=str(target)) as dialog:
            self.app.views["settings"].export_button.invoke()
            dialog.assert_called_once()
        self.until(lambda: target.exists() and not self.app.answers.jobs.busy("export_progress"))
        restored = target.with_suffix(".sqlite3")
        with ZipFile(target) as bundle:
            restored.write_bytes(bundle.read("data/learning.sqlite3"))
        with SQLiteLearningStore(restored) as store:
            self.assertEqual(len(store.attempts), 4)
            self.assertEqual(store.state_for(verb_content_id(verb, fields[0])).attempts, 1)
            self.assertEqual(store.state_for(verb_content_id(verb, fields[1])).attempts, 3)
            self.assertEqual(store.pending_deliveries(), ())
        self.app.reset_progress()
        self.assertEqual(profile_store.load_profile()["stats"]["completed_exams"], 0)
        with SQLiteLearningStore(self.app.answers.integration.database) as store:
            self.assertEqual(len(store.attempts), 4)
        self.assertFalse(self.errors, self.errors)
