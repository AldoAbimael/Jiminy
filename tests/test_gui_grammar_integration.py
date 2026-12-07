"""Integración aislada de la interfaz de Gramática y el progreso persistente."""

from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
from threading import Event, get_ident
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from core import difficult_store, profile_store
from core.grammar import Ordering, Selection, SessionMode, SessionPlan, grade_answer
from core.learning import LearningStatus, grammar_content_id
from core.learning_integration import LearningIntegration, capture_grammar_answer
from core.learning_store import SQLiteLearningStore
from core.storage import write_json
import test_gui_grammar as grammar_desktop
import test_gui_dropdown_clicks as dropdown
import test_gui_smoke as desktop


class GrammarIntegrationDesktopTests(unittest.TestCase):
    setUpClass = classmethod(desktop.DesktopInteractionTests.setUpClass.__func__)
    setUp = desktop.DesktopInteractionTests.setUp
    close_app = desktop.DesktopInteractionTests.close_app
    until = desktop.DesktopInteractionTests.until
    click = desktop.DesktopInteractionTests.click
    open_grammar = grammar_desktop.GrammarDesktopTests.open_grammar
    reveal = dropdown.DropdownClickTests.reveal
    windows_click = dropdown.DropdownClickTests.windows_click

    @staticmethod
    def answer(view, *, correct=True):
        exercise = view.plan.exercises[view._index]
        answer = exercise.response
        widget = view.response_control
        if isinstance(answer, Selection):
            key = answer.correct_option_id if correct else next(
                item.id for item in answer.options if item.id != answer.correct_option_id
            )
            widget.buttons[key].invoke()
        elif isinstance(answer, Ordering):
            keys = answer.orders[0] if correct else answer.orders[0][::-1]
            for key in keys:
                widget.token_buttons[key].invoke()
            widget.submit_button.invoke()
        else:
            value = answer.answers[0] if correct else "respuesta de prueba"
            if hasattr(widget.entry, "_textbox"):
                widget.entry.insert("1.0", value)
            else:
                widget.entry.insert(0, value)
            widget.submit_button.invoke()

    def saved(self):
        self.until(lambda: not self.app.answers.has_unsaved and not self.app.answers.busy
                   and not self.app.answers.needs_delivery)
        self.assertFalse(self.app.answers.errors)

    def test_cancel_keeps_two_exact_responses_but_only_one_independent_achievement(self):
        view = self.open_grammar()
        choices = {exercise.id: exercise for topic in view.catalog.topics
                   for lesson in topic.lessons for exercise in lesson.exercises}
        exercises = tuple(choices[key] for key in ("exercise.pronouns-projector", "exercise.pronouns-you-plural"))
        self.assertEqual(exercises[0].concept_id, exercises[1].concept_id)
        database = self.app.answers.integration.database
        before = profile_store.load_profile()["stats"]["completed_exams"]
        view.start_session(SessionPlan(exercises, SessionMode.PRACTICE, None))
        view.response_control.buttons[exercises[0].response.correct_option_id].invoke()
        view.next_button.invoke()
        view.hint_button.invoke()
        view.response_control.buttons[exercises[1].response.correct_option_id].invoke()
        captured = tuple(view.attempts)
        with patch("gui.views.grammar_view.messagebox.askyesno", return_value=True):
            self.assertEqual(self.app._exit_exam_shortcut(), "break")
        self.app.update()
        self.assertTrue(self.app.sidebar.winfo_ismapped())
        self.saved()
        self.assertTrue(database.is_file(), "La cola debe guardar las respuestas aunque se cancele la sesión.")
        for _ in range(2):
            with SQLiteLearningStore(database, read_only=True) as store:
                self.assertEqual([attempt.event_id for attempt in store.attempts], [a.event_id for a in captured])
                self.assertEqual([attempt.answered_at for attempt in store.attempts], [a.captured_at for a in captured])
                self.assertEqual([attempt.assisted for attempt in store.attempts], [False, True])
                key = grammar_content_id(exercises[0].concept_id)
                self.assertEqual({attempt.content_id for attempt in store.attempts}, {key})
                self.assertEqual((store.state_for(key).attempts, store.state_for(key).correct), (1, 1))
                self.assertEqual((store.progress().assisted_attempts, store.progress().assisted_correct), (1, 1))
                for index, event in enumerate(captured):
                    snapshot = store.editorial_snapshot(event.event_id)
                    self.assertEqual(snapshot["exercise"]["id"], exercises[index].id)
                    self.assertEqual(snapshot["answer"], event.grade.answer)
                    self.assertEqual(snapshot["session_id"], event.session_id)
                self.assertEqual(store.pending_deliveries(), ())
        self.assertEqual(profile_store.load_profile()["stats"]["completed_exams"], before)

    def test_assessment_completion_is_separate_idempotent_and_off_the_ui_thread(self):
        view = self.open_grammar()
        plan = grammar_desktop.GrammarDesktopTests.plan(self, view, SessionMode.ASSESSMENT)
        owner = get_ident()
        caught = []
        original = self.app.answers.integration.save_grammar_exam

        def observe(exam):
            caught.append((exam, get_ident()))
            original(exam)

        with patch.object(self.app.answers.integration, "save_grammar_exam", side_effect=observe):
            view.start_session(plan)
            first, _, third = plan.exercises
            view.response_control.buttons[first.response.correct_option_id].invoke()
            view.next_button.invoke()
            view.skip_button.invoke()
            view.next_button.invoke()
            for key in third.response.orders[0]:
                view.response_control.token_buttons[key].invoke()
            view.response_control.submit_button.invoke()
            view.next_button.invoke()
            view._finish()
            self.saved()
            exam, thread = caught[0]
            self.assertNotEqual(thread, owner)
            self.assertEqual(len(caught), 1)
            self.app.answers.submit_grammar_exam(exam)
            self.saved()
        self.assertEqual(caught[0][0], caught[1][0])
        with SQLiteLearningStore(self.app.answers.integration.database, read_only=True) as store:
            self.assertEqual([entry.event_id for entry in store.attempts], [f"{exam.session_id}:0", f"{exam.session_id}:2"])
        saved, = profile_store.load_profile()["exam_history"]
        self.assertEqual((saved["module"], saved["correct"], saved["total"]), ("grammar", 2, 3))
        self.assertEqual(saved["completed_at"], exam.completed_at.isoformat())
        self.app.show_view("dashboard")
        self.assertIn("Gramática", self.app.views["dashboard"].latest_label.cget("text"))

    def test_normal_close_waits_and_retries_original_grammar_capture(self):
        view = self.open_grammar()
        plan = grammar_desktop.GrammarDesktopTests.plan(self, view, SessionMode.PRACTICE)
        event_started, release = Event(), Event()
        integration = self.app.answers.integration
        fixture = Path(__file__).parent / "fixtures" / "learning_schema_v1.sql"
        with closing(sqlite3.connect(integration.database)) as db, db:
            db.executescript(fixture.read_text(encoding="utf8"))
            db.execute("INSERT INTO policy VALUES (1, 1, '[1, 3, 7, 14]')")
        original = integration.save_evaluated
        captured = []

        def fail_once(result):
            captured.append(result)
            if len(captured) == 1:
                event_started.set()
                if not release.wait(4):
                    raise RuntimeError("La prueba no liberó el guardado.")
                raise OSError("fallo transitorio de prueba")
            original(result)

        self.addCleanup(release.set)
        with (patch.object(integration, "save_evaluated", side_effect=fail_once),
              patch("gui.views.grammar_view.messagebox.askyesno", return_value=True),
              patch("gui.app.messagebox.showerror") as warning):
            view.start_session(plan)
            view.response_control.buttons[plan.exercises[0].response.correct_option_id].invoke()
            self.until(event_started.is_set)
            self.app._close_app()
            self.assertFalse(self.app.closed)
            self.assertIs(self.app.answers.pending[captured[0].attempt.event_id], captured[0])
            release.set()
            self.until(lambda: self.app.closed or warning.called)
            if not self.app.closed:
                self.app._close_app()
                self.until(lambda: self.app.closed)
        self.assertEqual(len(captured), 2)
        self.assertIs(captured[0], captured[1])
        with SQLiteLearningStore(integration.database, read_only=True) as store:
            self.assertEqual(store.snapshot().schema_version, 2)
            self.assertEqual(store.attempts, (captured[0].attempt,))
            self.assertEqual(store.editorial_snapshot(captured[0].attempt.event_id), captured[0].question)

    @unittest.skipUnless(sys.platform == "win32", "Clic nativo de Windows.")
    def test_learning_shows_due_grammar_and_runs_a_native_recommended_practice(self):
        grammar = self.open_grammar()
        exercise = grammar_desktop.GrammarDesktopTests.plan(self, grammar, SessionMode.PRACTICE).exercises[0]
        now = datetime.now(timezone.utc)
        event = capture_grammar_answer(event_id="seed:0", session_id="seed", exercise=exercise,
                                       grade=grade_answer(exercise, exercise.response.correct_option_id),
                                       captured_at=now - timedelta(days=4))
        self.app.answers.submit(event)
        self.saved()
        self.app.show_view("learning", section="recommended")
        hub = self.app.views["learning"]
        learning = hub.practice
        self.until(lambda: learning.overview is not None)
        learning.category_menu.set("Gramática")
        learning._category_changed("Gramática")
        category = learning.overview.categories["grammar"]
        self.assertEqual(category.counts[LearningStatus.DUE], 1)
        self.assertEqual(category.recommended[0], event.attempt.content_id)
        self.assertEqual(learning.quantity.maximum, 28)
        learning.quantity.set(1)
        self.reveal(learning, learning.start_button)
        self.native_clicks = 0
        target = learning.start_button._canvas
        self.windows_click(target, 20, target.winfo_height() // 2)
        self.until(lambda: self.app.exam_view is grammar)
        self.assertEqual(grammar.plan.exercises[0].concept_id, exercise.concept_id)
        self.assertNotEqual(grammar.plan.exercises[0].id, exercise.id)
        self.answer(grammar)
        grammar.next_button.invoke()
        grammar.back_button.invoke()
        self.assertEqual(self.app.active_view, "learning")
        self.assertEqual(hub.section, "recommended")
        self.saved()
        self.until(lambda: learning.overview is not None and learning.overview.attempts == 2)
        self.assertEqual(learning.overview.grammar_practices, 2)
        self.assertEqual(profile_store.load_profile()["stats"]["completed_exams"], 0)

    def grammar_review(self):
        self.app.show_view("review")
        review = self.app.views["learning"].review
        review.module_menu.set("Gramática")
        review.refresh_data()
        self.until(lambda: not self.app.jobs.busy("review:grammar-errors"))
        return review

    def test_review_reconstructs_three_archived_formats_and_needs_two_independent_rounds(self):
        from gui import theme
        grammar = self.open_grammar()
        original = grammar_desktop.GrammarDesktopTests.plan(self, grammar, SessionMode.PRACTICE)
        archived = tuple(replace(item, id=item.id + "-archived", concept_id=item.concept_id + "-archived")
                         for item in original.exercises)
        grammar.start_session(replace(original, exercises=archived))
        for _ in archived:
            self.answer(grammar, correct=False)
            grammar.next_button.invoke()
        self.saved()
        review = self.grammar_review()
        self.assertEqual(len(review.items), 3)
        for palette, assisted, streak in zip(theme.PALETTES, (True, False, False), (0, 1, 2)):
            self.app.update_preferences(theme=palette)
            review.start_button.invoke()
            self.until(lambda: self.app.exam_view is grammar)
            self.assertFalse(self.app.sidebar.winfo_ismapped())
            self.assertEqual(set(grammar.plan.exercises), set(archived))
            for _ in archived:
                self.assertEqual(grammar.rule_button.cget("state"), "disabled")
                if assisted:
                    grammar.hint_button.invoke()
                self.answer(grammar)
                grammar.next_button.invoke()
            self.app.update()
            self.assertTrue(self.app.sidebar.winfo_ismapped())
            self.assertIn("Concepto", grammar.review_box.get("1.0", "end"))
            grammar.back_button.invoke()
            self.saved()
            self.until(lambda: not self.app.jobs.busy("review:grammar-errors"))
            vault = difficult_store.load_vault()
            self.assertEqual({item["correct_streak"] for item in vault["items"]}, {streak})
        self.assertEqual(review.items, [])
        with SQLiteLearningStore(self.app.answers.integration.database, read_only=True) as store:
            self.assertEqual(len(store.attempts), 12)
            self.assertEqual(sum(attempt.session_module == "review" for attempt in store.attempts), 9)
            self.assertEqual(store.progress().assisted_attempts, 3)
        self.assertFalse(profile_store.load_profile()["exam_history"])

    def test_incompatible_review_snapshot_is_reported_and_retained(self):
        grammar = self.open_grammar()
        plan = grammar_desktop.GrammarDesktopTests.plan(self, grammar, SessionMode.PRACTICE)
        grammar.start_session(replace(plan, exercises=plan.exercises[:1]))
        self.answer(grammar, correct=False)
        grammar.cancel_exam()
        self.saved()
        path = self.app.answers.integration.vault
        payload = difficult_store.load_vault(path)
        payload["items"][0]["question"]["schema_version"] = 99
        write_json(path, payload)
        before = path.read_bytes()
        review = self.grammar_review()
        review.start_button.invoke()
        self.until(lambda: "No se puede recuperar" in review.feedback.cget("text"))
        self.assertIsNone(self.app.exam_view)
        self.assertEqual(path.read_bytes(), before)

    def test_export_reopens_with_profile_editorial_snapshots_and_pending_delivery(self):
        grammar = self.open_grammar()
        plan = grammar_desktop.GrammarDesktopTests.plan(self, grammar, SessionMode.PRACTICE)
        plan = replace(plan, exercises=plan.exercises[:1])
        grammar.start_session(plan)
        self.answer(grammar, correct=False)
        grammar.cancel_exam()
        self.saved()
        integration = self.app.answers.integration
        with patch("core.difficult_store.record_grammar_answer", side_effect=ValueError("bóveda de prueba")):
            grammar.start_session(replace(plan, mode=SessionMode.ASSESSMENT))
            self.answer(grammar, correct=False)
            pending = grammar.attempts[0].event_id
            grammar.next_button.invoke()
            self.until(lambda: "deliver" in self.app.answers.errors)
            destination = integration.database.with_suffix(".zip")
            self.app.show_view("settings")
            settings = self.app.views["settings"]
            with patch("gui.views.settings_view.filedialog.asksaveasfilename", return_value=str(destination)):
                settings.export_button.invoke()
            self.until(lambda: destination.is_file() and not self.app.answers.jobs.busy("export_progress"))
        restored_db = integration.database.with_name("restored.sqlite3")
        restored_vault = integration.vault.with_name("restored.json")
        with ZipFile(destination) as bundle:
            self.assertIsNone(bundle.testzip())
            restored_db.write_bytes(bundle.read("data/learning.sqlite3"))
            restored_vault.write_bytes(bundle.read("data/difficult_words.json"))
            profile = json.loads(bundle.read("data/profile.json"))
        self.assertEqual(profile["exam_history"][0]["module"], "grammar")
        with SQLiteLearningStore(restored_db, read_only=True) as store:
            self.assertEqual(len(store.attempts), 2)
            self.assertEqual(store.editorial_snapshot(pending)["exercise"]["id"], plan.exercises[0].id)
            self.assertEqual([item.attempt.event_id for item in store.pending_deliveries()], [pending])
        self.assertEqual(LearningIntegration(restored_db, restored_vault).deliver(), 1)
        self.assertEqual(difficult_store.pending_errors("grammar", restored_vault)[0]["mistakes"], 2)
        before = (integration.database.read_bytes(), integration.vault.read_bytes())
        self.app.reset_progress()
        self.assertEqual(profile_store.load_profile()["stats"]["completed_exams"], 0)
        self.assertEqual((integration.database.read_bytes(), integration.vault.read_bytes()), before)
