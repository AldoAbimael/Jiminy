"""Recorrido aislado de SQLite v1 a una restauración real del progreso."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import perf_counter
import json
import sqlite3
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from core import config_store, difficult_store, profile_store
from core.grammar import ExerciseKind, SessionMode, SessionPlan, build_session
from core.learning import LearningStatus, grammar_content_id, vocabulary_content_id
from core.learning_store import SQLiteLearningStore
from gui.app import ModernEnglishApp
from gui.views import learning_view
import test_gui_grammar_integration as grammar_checks
import test_gui_smoke as desktop
from test_learning import WORD, answer
from test_learning_presentation import word


class ReleaseAcceptanceTests(unittest.TestCase):
    setUpClass = classmethod(desktop.DesktopInteractionTests.setUpClass.__func__)
    setUp = desktop.DesktopInteractionTests.setUp
    close_app = desktop.DesktopInteractionTests.close_app
    until = desktop.DesktopInteractionTests.until
    saved = grammar_checks.GrammarIntegrationDesktopTests.saved
    grammar_review = grammar_checks.GrammarIntegrationDesktopTests.grammar_review
    answer_grammar = staticmethod(grammar_checks.GrammarIntegrationDesktopTests.answer)

    def _open_app(self, database):
        self.app = ModernEnglishApp(learning_path=database)
        self.app.report_callback_exception = lambda *error: self.errors.append(error)
        self.app.speak = Mock()
        self.app.update()
        self.assertEqual(self.app.active_view, "dashboard")

    def _snapshot(self, database):
        with SQLiteLearningStore(database, read_only=True) as store:
            state = store.snapshot()
            editorial = {attempt.event_id: store.editorial_snapshot(attempt.event_id)
                         for attempt in state.attempts if attempt.source_module == "grammar"}
            return state, store.progress(), editorial

    def _finish_practice(self, grammar):
        grammar.next_button.invoke()
        self.assertEqual(grammar.current_mode, "results")
        self.saved()
        grammar.back_button.invoke()

    def test_v1_vocabulary_grammar_export_and_restore_in_one_run(self):
        database = self.app.answers.integration.database
        vault = self.app.answers.integration.vault
        self.close_app()
        fixture = Path(__file__).parent / "fixtures" / "learning_schema_v1.sql"
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.executescript(fixture.read_text(encoding="utf8"))
            connection.execute("INSERT INTO policy VALUES (1, 1, '[1, 3, 7, 14]')")
        due_id = vocabulary_content_id(WORD)
        seed = answer(when=datetime.now(timezone.utc) - timedelta(days=15), event_id="seed-vocab:0")
        with SQLiteLearningStore(database) as store:
            store.record_once(seed)
            store.confirm_delivery(seed.event_id)
        original = database.read_bytes()

        started = perf_counter()
        self._open_app(database)
        startup_ms = (perf_counter() - started) * 1000
        with patch.object(learning_view, "load_vocabulary", return_value=[WORD, word("desk", "escritorio")]):
            started = perf_counter()
            self.app.show_view("learning")
            hub = self.app.views["learning"]
            learning = hub.practice
            self.until(lambda: learning.overview is not None)
            overview_ms = (perf_counter() - started) * 1000
            self.assertEqual(database.read_bytes(), original)
            self.assertEqual(self._snapshot(database)[0].schema_version, 1)
            category = learning.overview.categories["vocabulary"]
            self.assertEqual(category.counts[LearningStatus.DUE], 1)
            self.assertEqual(category.recommended[0], due_id)
            hub.tabs["recommended"].invoke()
            learning.quantity.set(1)
            learning.start_button.invoke()
            self.until(lambda: learning.current_mode == "exam")
            question, = learning.questions
            self.assertEqual(vocabulary_content_id(question["word"]), due_id)
            self.assertFalse(self.app.sidebar.winfo_ismapped())
            learning.entry_field.insert(0, question["correct_answer"])
            learning.entry_field._entry.event_generate("<Return>")
            self.until(lambda: not learning.is_answering)
            learning._advance_to_next_question()
            self.app.update()
            self.assertEqual(learning.current_mode, "results")
            self.assertTrue(self.app.sidebar.winfo_ismapped())
            learning.cancel_exam()
            self.saved()
        classic, _, _ = self._snapshot(database)
        self.assertEqual(classic.schema_version, 1)
        self.assertEqual([entry.content_id for entry in classic.attempts], [due_id, due_id])
        self.assertGreater(classic.states[due_id].due_at, seed.answered_at)
        initial_exams = profile_store.load_profile()["stats"]["completed_exams"]

        self.app.sidebar.nav_buttons["grammar"].invoke()
        grammar = self.app.views["grammar"]
        self.until(lambda: grammar.begin_button is not None)
        self.assertEqual(grammar.screen, "welcome")
        grammar.begin_button.invoke()
        self.assertEqual(grammar.screen, "modes")
        grammar.mode_buttons["Practicar"].invoke()
        for kind, control in grammar.format_checks.items():
            if kind is not ExerciseKind.CHOICE:
                control.toggle()
        grammar.quantity.set(1)
        grammar.return_button.invoke()
        grammar.mode_buttons["Aprender"].invoke()
        self.assertEqual(grammar.screen, "topics")
        grammar.topic_buttons["topic.pronouns"].invoke()
        count = 1
        while grammar.pager.next.cget("state") == "normal":
            grammar.pager.next.invoke()
            count += 1
        self.assertEqual(count, len(grammar.book.pages))
        self.assertGreater(count, 2)
        grammar.practice_topic_button.invoke()
        self.assertEqual(grammar._filters()["topic_id"], "topic.pronouns")
        self.assertEqual(grammar._filters()["kinds"], (ExerciseKind.CHOICE,))
        self.assertEqual(grammar.quantity.get(), 1)
        grammar.start_button.invoke()
        self.until(lambda: grammar.current_mode == "exam")
        exercise, = grammar.plan.exercises
        self.answer_grammar(grammar, correct=False)
        error_event = grammar.attempts[0].event_id
        self.assertIn("Incorrecta", grammar.feedback.cget("text"))
        self._finish_practice(grammar)
        migrated, progress, editorial = self._snapshot(database)
        self.assertEqual(migrated.schema_version, 2)
        self.assertEqual(migrated.attempts[:2], classic.attempts)
        self.assertEqual(migrated.states[due_id], classic.states[due_id])
        self.assertEqual(editorial[error_event]["exercise"]["id"], exercise.id)
        concept = grammar_content_id(exercise.concept_id)
        before_review = migrated.states[concept]

        review = self.grammar_review()
        for index, assisted in enumerate((True, False, False)):
            review.start_button.invoke()
            self.until(lambda: self.app.exam_view is grammar)
            self.assertEqual(grammar.plan.exercises, (exercise,))
            if assisted:
                grammar.rule_button.invoke()
            self.answer_grammar(grammar)
            self.assertEqual(grammar.attempts[0].grade.assisted, assisted)
            self._finish_practice(grammar)
            self.assertEqual(self.app.active_view, "learning")
            self.assertEqual(hub.section, "errors")
            self.until(lambda: not self.app.jobs.busy("review:grammar-errors"))
            pending = difficult_store.pending_errors("grammar", vault)
            if index < 2:
                self.assertEqual([row["correct_streak"] for row in pending], [index])
            else:
                self.assertEqual(pending, [])
            if assisted:
                state, activity, _ = self._snapshot(database)
                self.assertEqual(state.states[concept], before_review)
                self.assertEqual(activity.assisted_attempts, progress.assisted_attempts + 1)
        self.assertEqual(profile_store.load_profile()["stats"]["completed_exams"], initial_exams)

        self.app.sidebar.nav_buttons["grammar"].invoke()
        grammar.begin_button.invoke()
        grammar.mode_buttons["Evaluaciones"].invoke()
        grammar.quantity.set(2)
        grammar.timer_menu.set("2 minutos")
        grammar.start_button.invoke()
        self.until(lambda: grammar.current_mode == "exam")
        self.app.update()
        self.assertFalse(grammar.help_frame.winfo_ismapped())
        self.answer_grammar(grammar)
        self.assertEqual(grammar.feedback.cget("text"), "Respuesta registrada.")
        grammar.next_button.invoke()
        grammar.skip_button.invoke()
        submission = grammar.session_id
        grammar.next_button.invoke()
        grammar._finish()
        self.saved()
        self.assertIn("Sin responder: 1", grammar.summary.cget("text"))
        profile = profile_store.load_profile()
        recorded = [item for item in profile["exam_history"] if item["module"] == "grammar"]
        self.assertEqual([(item["correct"], item["total"]) for item in recorded], [(1, 2)])
        self.assertEqual(profile["stats"]["completed_exams"], initial_exams + 1)
        expected = self._snapshot(database)
        state, activity, _ = expected
        self.assertEqual([attempt.event_id for attempt in state.attempts if attempt.event_id.startswith(submission)],
                         [f"{submission}:0"])
        self.assertEqual((len(state.attempts), activity.assisted_attempts), (7, 1))
        self.assertFalse(state.pending_deliveries)

        self.app.show_view("settings")
        settings = self.app.views["settings"]
        destination = database.parent / "acceptance.zip"
        with patch("gui.views.settings_view.filedialog.asksaveasfilename", return_value=str(destination)):
            settings.export_button.invoke()
        self.until(lambda: destination.is_file() and not self.app.answers.jobs.busy("export_progress"))
        expected_profile = profile_store.load_profile()
        expected_vault = difficult_store.load_vault()
        self.close_app()

        restored = database.parent / "restored"
        restored.mkdir()
        with ZipFile(destination) as bundle:
            self.assertIsNone(bundle.testzip())
            for name in ("profile.json", "config.json", "difficult_words.json", "learning.sqlite3"):
                (restored / name).write_bytes(bundle.read(f"data/{name}"))
        restored_db = restored / "learning.sqlite3"
        self.assertEqual(self._snapshot(restored_db), expected)
        self.assertEqual(profile_store.load_profile(restored / "profile.json"), expected_profile)
        self.assertEqual(difficult_store.load_vault(restored / "difficult_words.json"), expected_vault)
        with (patch.object(profile_store, "PROFILE_JSON", restored / "profile.json"),
              patch.object(difficult_store, "DIFFICULT_JSON", restored / "difficult_words.json"),
              patch.object(config_store, "CONFIG_JSON", restored / "config.json"),
              patch.object(learning_view, "load_vocabulary", return_value=[WORD, word("desk", "escritorio")])):
            self._open_app(restored_db)
            self.saved()
            self.app.show_view("learning")
            restored_view = self.app.views["learning"].practice
            self.until(lambda: restored_view.overview is not None)
            self.assertEqual(restored_view.overview.assisted_attempts, 1)
            self.assertEqual(restored_view.overview.attempts, 6)
            self.close_app()
        self.assertEqual(self._snapshot(restored_db), expected)
        self.assertFalse(self.errors, self.errors)
        print("ACCEPTANCE_9E", json.dumps({"schema_before": 1, "schema_restored": 2, "attempts": 7,
              "assisted": 1, "grammar_exams": 1, "pending": 0, "startup_ms": startup_ms,
              "learning_view_ms": overview_ms}), flush=True)

    def test_every_grammar_format_uses_its_real_response_control(self):
        self.app.sidebar.nav_buttons["grammar"].invoke()
        grammar = self.app.views["grammar"]
        self.until(lambda: grammar.catalog is not None)
        exercises = tuple(build_session(grammar.catalog, kinds=(kind,), count=1, seed=19).exercises[0]
                          for kind in ExerciseKind)
        grammar.start_session(SessionPlan(exercises, SessionMode.PRACTICE, None))
        for exercise in exercises:
            self.assertEqual(grammar.plan.exercises[grammar._index], exercise)
            self.answer_grammar(grammar)
            self.assertTrue(grammar.attempts[-1].grade.correct)
            self.assertIn("Correcta", grammar.feedback.cget("text"))
            grammar.next_button.invoke()
        self.saved()
        self.assertEqual(grammar.current_mode, "results")
        state, _, editorial = self._snapshot(self.app.answers.integration.database)
        self.assertEqual(len(state.attempts), 7)
        self.assertEqual({value["exercise"]["id"] for value in editorial.values()},
                         {exercise.id for exercise in exercises})
        self.assertFalse(profile_store.load_profile()["exam_history"])
