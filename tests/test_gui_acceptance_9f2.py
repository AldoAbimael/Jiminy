"""Aceptación aislada de las rutas, persistencia y navegación de Mi aprendizaje."""

from datetime import datetime, timedelta, timezone
import json
import sys
from time import perf_counter
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import customtkinter as ctk

from core import config_store, difficult_store, profile_store
from core.exam_engine import build_verb_questions, build_vocabulary_questions
from core.grammar import ExerciseKind, build_session, grade_answer
from core.learning import LearningStatus, vocabulary_content_id
from core.learning_integration import capture_answer, capture_grammar_answer
from gui import theme
from gui.views import learning_view, review_view
import test_gui_acceptance_9e as acceptance
import test_gui_learning_view as desktop


class UnifiedLearningAcceptance(unittest.TestCase):
    setUpClass = classmethod(desktop.LearningViewTests.setUpClass.__func__)
    setUp = desktop.LearningViewTests.setUp
    close_app = desktop.LearningViewTests.close_app
    until = desktop.LearningViewTests.until
    windows_click = desktop.LearningViewTests.windows_click
    _open_app = acceptance.ReleaseAcceptanceTests._open_app
    _snapshot = acceptance.ReleaseAcceptanceTests._snapshot
    saved = acceptance.ReleaseAcceptanceTests.saved
    answer_grammar = staticmethod(acceptance.ReleaseAcceptanceTests.answer_grammar)

    def grammar_modes(self):
        self.app.sidebar.nav_buttons["grammar"].invoke()
        view = self.app.views["grammar"]
        self.until(lambda: view.begin_button is not None)
        view.begin_button.invoke()
        self.assertEqual(view.screen, "modes")
        return view

    def progress_action(self, hub, title):
        control, = (child for panel in hub.practice.progress_panel.winfo_children() for child in panel.winfo_children()
                    if isinstance(child, ctk.CTkButton) and child.cget("text") == title)
        control.invoke()

    def finish_classic(self, view):
        view._submit_answer(view.questions[0]["correct_answer"])
        view._advance_to_next_question()
        self.assertEqual(view.current_mode, "results")
        self.saved()
        view.cancel_exam()
        self.assertEqual(view.current_mode, "config")

    def test_recovers_errors_from_all_origins_and_reopens_exported_progress(self):
        grammar = self.grammar_modes()
        exercise, = build_session(grammar.catalog, kinds=(ExerciseKind.CHOICE,), count=1, seed=19).exercises
        words = build_vocabulary_questions(self.words, self.words, include_options=False)
        due, failed = sorted(words, key=lambda question: question["word"]["word"])
        verb, = build_verb_questions(self.verbs[:1], fields=("past_simple",), include_options=False)
        now = datetime.now(timezone.utc)
        past = now - timedelta(days=20)
        wrong = next(option.id for option in exercise.response.options if option.id != exercise.response.correct_option_id)
        for capture in (
            capture_answer("vocabulary", due, due["correct_answer"], True, "seed:0", clock=lambda: past),
            capture_answer("vocabulary", failed, "duda", False, "seed:1", clock=lambda: now),
            capture_answer("verbs", verb, "duda", False, "seed:2", clock=lambda: now),
            capture_grammar_answer(event_id="seed:3", session_id="seed-grammar", exercise=exercise,
                                   grade=grade_answer(exercise, wrong), captured_at=now),
        ):
            self.app.answers.submit(capture)
        self.saved()
        vault = self.app.answers.integration.vault
        self.app.sidebar.nav_buttons["learning"].invoke()
        hub = self.app.views["learning"]
        practice = hub.practice
        self.until(lambda: practice.overview is not None)
        begin = practice.overview
        category = begin.categories["vocabulary"]
        due_key = vocabulary_content_id(due["word"])
        self.assertEqual((begin.attempts, begin.correct, begin.assisted_attempts), (4, 1, 0))
        self.assertEqual(category.counts[LearningStatus.DUE], 1)
        self.assertEqual(category.recommended[0], due_key)
        self.assertEqual(hub.section, "progress")
        self.progress_action(hub, "Ver prácticas recomendadas")
        practice.quantity.set(1)
        practice.start_button.invoke()
        self.until(lambda: self.app.exam_view is practice)
        self.assertEqual(vocabulary_content_id(practice.questions[0]["word"]), due_key)
        self.finish_classic(practice)
        self.assertEqual(hub.section, "recommended")

        hub.tabs["progress"].invoke()
        self.progress_action(hub, "Repasar mis errores")
        review = hub.review
        self.assertEqual(hub.section, "errors")
        self.assertEqual({item["module"] for item in review.items}, {"vocabulary", "verbs", "grammar"})
        self.assertEqual(review.start_button.cget("state"), "disabled")
        review.select_origin("vocabulary")
        for streak in (1, 2):
            review.start_button.invoke()
            self.until(lambda: self.app.exam_view is review)
            self.assertEqual(review.questions[0]["term"], failed["term"])
            self.finish_classic(review)
            self.assertEqual(hub.section, "errors")
            pending = difficult_store.pending_errors("vocabulary", vault)
            self.assertEqual([item["correct_streak"] for item in pending], [1] if streak == 1 else [])

        self.grammar_modes().review_errors_button.invoke()
        self.until(lambda: not self.app.jobs.busy("review:grammar-errors"))
        self.assertIs(hub.review, review)
        self.assertEqual(review.module_menu.get(), "Gramática")
        for index, assisted in enumerate((True, False, False)):
            review.start_button.invoke()
            self.until(lambda: self.app.exam_view is grammar)
            self.assertEqual(grammar.plan.exercises, (exercise,))
            if assisted:
                grammar.rule_button.invoke()
            self.answer_grammar(grammar)
            self.assertEqual(grammar.attempts[0].grade.assisted, assisted)
            event_id = grammar.attempts[0].event_id
            if index == 2:
                with patch("gui.views.grammar_view.messagebox.askyesno", return_value=True) as confirm:
                    self.assertEqual(self.app._exit_exam_shortcut(), "break")
                    confirm.assert_called_once()
            else:
                grammar.next_button.invoke()
                self.assertEqual(grammar.current_mode, "results")
                grammar.back_button.invoke()
            self.saved()
            self.assertEqual((self.app.active_view, hub.section), ("learning", "errors"))
            self.until(lambda: not self.app.jobs.busy("review:grammar-errors"))
            pending = difficult_store.pending_errors("grammar", vault)
            self.assertEqual([item["correct_streak"] for item in pending], [index] if index < 2 else [])

        hub.tabs["progress"].invoke()
        self.until(lambda: practice.overview is not None)
        end = practice.overview
        self.assertEqual((end.attempts, end.correct, end.assisted_attempts, end.assisted_correct), (9, 6, 1, 1))
        self.assertEqual(end.categories["vocabulary"].counts[LearningStatus.DUE], 0)
        self.assertEqual(len(difficult_store.pending_errors("verbs", vault)), 1)
        expected = self._snapshot(self.database)
        state, _, editorial = expected
        self.assertEqual(len(state.attempts), 10)
        self.assertEqual(len({item.event_id for item in state.attempts}), 10)
        self.assertEqual(editorial[event_id]["exercise"]["id"], exercise.id)
        self.assertFalse(state.pending_deliveries)
        self.assertEqual(profile_store.load_profile()["stats"]["completed_exams"], 3)

        destination = self.database.parent / "progreso-9f2.zip"
        restored = self.database.parent / "restaurado"
        restored.mkdir()
        self.app.show_view("settings")
        with patch("gui.views.settings_view.filedialog.asksaveasfilename", return_value=str(destination)):
            self.app.views["settings"].export_button.invoke()
        self.until(lambda: destination.is_file() and not self.app.answers.jobs.busy("export_progress"))
        expected_profile, expected_vault = profile_store.load_profile(), difficult_store.load_vault()
        self.close_app()
        with ZipFile(destination) as bundle:
            self.assertIsNone(bundle.testzip())
            for name in ("profile.json", "config.json", "difficult_words.json", "learning.sqlite3"):
                (restored / name).write_bytes(bundle.read(f"data/{name}"))
        restored_db = restored / "learning.sqlite3"
        self.assertEqual(self._snapshot(restored_db), expected)
        with (patch.object(profile_store, "PROFILE_JSON", restored / "profile.json"),
              patch.object(difficult_store, "DIFFICULT_JSON", restored / "difficult_words.json"),
              patch.object(config_store, "CONFIG_JSON", restored / "config.json")):
            self._open_app(restored_db)
            self.saved()
            self.assertEqual(profile_store.load_profile(), expected_profile)
            self.assertEqual(difficult_store.load_vault(), expected_vault)
            self.app.show_view("learning")
            restored_practice = self.app.views["learning"].practice
            self.until(lambda: restored_practice.overview is not None)
            self.assertEqual(restored_practice.overview, end)
            self.close_app()
        self.assertEqual(self._snapshot(restored_db), expected)
        self.assertFalse(self.errors, self.errors)

    @unittest.skipUnless(sys.platform == "win32", "Clics nativos y restauración de Windows.")
    def test_native_shortcut_keyboard_and_cached_section_activation(self):
        grammar = self.grammar_modes()
        shortcut = grammar.review_errors_button
        canvas = shortcut._canvas
        self.app.geometry("1100x740+16+16")
        self.app.update()
        self.assertTrue(shortcut.winfo_viewable())
        began = perf_counter()
        self.windows_click(canvas, 20, canvas.winfo_height() // 2)
        hub = self.app.views["learning"]
        self.until(lambda: not self.app.jobs.busy("review:grammar-errors"))
        filtered_ms = (perf_counter() - began) * 1000
        self.assertEqual((self.app.active_view, self.app.sidebar.active_view, hub.section),
                         ("learning", "learning", "errors"))
        review = hub.review
        self.assertEqual(review.module_menu.get(), "Gramática")
        began = perf_counter()
        hub.tabs["progress"].invoke()
        self.until(lambda: hub.practice.overview is not None)
        overview_ms = (perf_counter() - began) * 1000
        hub.tabs["recommended"].invoke()
        self.app.update()
        controls = tuple(hub.practice.recommendation_panel.winfo_children())
        identity = tuple(hub.session_panels())
        bindings = self.app.bind("<MouseWheel>")
        samples = []
        with (patch.object(learning_view, "read_overview", wraps=learning_view.read_overview) as progress_read,
              patch.object(review_view, "pending_errors", wraps=review_view.pending_errors) as error_read):
            for palette, scale, size in zip(theme.PALETTES, (1, 1.25, 1.5), ("1260x820", "1130x740", "1000x700")):
                self.app.update_preferences(theme=palette)
                ctk.set_widget_scaling(scale)
                self.app.geometry(size)
                self.app.update()
                for section in ("progress", "errors", "recommended"):
                    tab = hub.tabs[section]
                    tab.focus_set()
                    self.app.update()
                    began = perf_counter()
                    tab._text_label.event_generate("<Return>")
                    self.app.update_idletasks()
                    samples.append({"section": section, "scale": scale, "ms": (perf_counter() - began) * 1000})
                    self.assertEqual(hub.section, section)
                    self.assertTrue(tab.winfo_viewable())
                    self.assertIs(self.app.focus_get(), tab._text_label)
                    self.assertEqual(tuple(hub.session_panels()), identity)
            progress_read.assert_not_called()
            error_read.assert_not_called()
        self.assertEqual(self.app.bind("<MouseWheel>"), bindings)
        self.assertEqual(tuple(hub.practice.recommendation_panel.winfo_children()), controls)
        hub.tabs["errors"].invoke()
        self.app.iconify()
        self.until(lambda: self.app.state() == "iconic" and not hub.visible)
        self.app.deiconify()
        self.until(lambda: hub.visible and review.winfo_viewable() and not self.app.jobs.busy("review:grammar-errors"))
        self.assertIs(hub.active_panel, review)
        self.assertEqual(review.module_menu.get(), "Gramática")
        self.assertFalse(hub.practice.winfo_viewable())
        self.assertFalse(self.errors, self.errors)
        print("METRICAS_9F2", json.dumps({"native_grammar_to_filtered_ms": filtered_ms,
              "initial_progress_ms": overview_ms, "warm_switches": samples}), flush=True)
