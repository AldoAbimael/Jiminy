"""Navegación de Mi aprendizaje y sesiones embebidas en Windows aislado."""

import sys
from threading import Event
import unittest
from unittest.mock import patch

import customtkinter as ctk

from core import difficult_store, profile_store
from core.exam_engine import build_vocabulary_questions
from core.learning import verb_content_id
from core.learning_store import SQLiteLearningStore
from gui import theme
from gui.views import learning_view, review_view
import test_gui_learning_view as desktop


class LearningHubTests(unittest.TestCase):
    setUpClass = classmethod(desktop.LearningViewTests.setUpClass.__func__)
    setUp = desktop.LearningViewTests.setUp
    close_app = desktop.LearningViewTests.close_app
    until = desktop.LearningViewTests.until
    reveal = desktop.LearningViewTests.reveal
    windows_click = desktop.LearningViewTests.windows_click

    @unittest.skipUnless(sys.platform == "win32", "Clics nativos de Windows.")
    def test_three_tabs_reuse_panels_routes_and_consultations(self):
        self.app.geometry("1100x740+16+16")
        self.app.update()
        self.assertEqual(tuple(self.app.sidebar.nav_buttons),
                         ("dashboard", "vocabulary", "verbs", "grammar", "learning", "settings"))
        with (patch.object(learning_view, "read_overview", wraps=learning_view.read_overview) as overview_read,
              patch.object(review_view, "pending_errors", wraps=review_view.pending_errors) as error_read):
            nav = self.app.sidebar.nav_buttons["learning"]._canvas
            self.windows_click(nav, 22, nav.winfo_height() // 2)
            hub = self.app.views["learning"]
            self.assertEqual(hub.section, "progress")
            self.assertEqual(self.app.sidebar.active_view, "learning")
            self.assertIsNone(hub.review)
            self.assertIsNone(hub.practice.recommendation_panel)
            self.until(lambda: hub.practice.overview is not None)
            bindings = self.app.bind("<MouseWheel>")

            recommended = hub.tabs["recommended"]._canvas
            self.windows_click(recommended, 20, recommended.winfo_height() // 2)
            self.assertEqual(hub.section, "recommended")
            practice = hub.practice
            practice.category_menu.set("Verbos regulares")
            practice._category_changed("Verbos regulares")
            practice.quantity.set(2)
            self.assertIs(self.app._active_table(), practice.preview_table)

            self.app.update()
            errors_tab = hub.tabs["errors"]
            errors = errors_tab._canvas
            self.windows_click(errors, 20, errors.winfo_height() // 2,
                               hover_ready=lambda: errors_tab._mouse_inside)
            self.until(lambda: hub.section == "errors")
            self.assertEqual(hub.section, "errors")
            review = hub.review
            self.assertIs(self.app._active_table(), review.preview_table)
            review.quantity_menu.set("20")

            for palette, scale in zip(theme.PALETTES, (1, 1.25, 1.5)):
                self.app.update_preferences(theme=palette)
                ctk.set_widget_scaling(scale)
                hub.tabs["recommended"].invoke()
                self.app.update()
                self.assertIs(self.app.focus_get(), hub.tabs["recommended"]._text_label)
                self.assertIs(self.app._active_table(), practice.preview_table)
                self.assertTrue(practice._parent_frame.winfo_ismapped())
                self.assertFalse(review._parent_frame.winfo_ismapped())
                self.assertFalse(review.winfo_viewable())
                self.assertEqual(practice.category_menu.get(), "Verbos regulares")
                self.assertEqual(practice.quantity.get(), 2)
                hub.tabs["errors"].invoke()
                self.app.update()
                self.assertIs(hub.review, review)
                self.assertTrue(review._parent_frame.winfo_ismapped())
                self.assertFalse(practice._parent_frame.winfo_ismapped())
                self.assertFalse(practice.winfo_viewable())
                self.assertEqual(review.quantity_menu.get(), "20")
                self.assertEqual(hub.tabs["errors"].cget("fg_color"), theme.ACCENT_BLUE)
            overview_read.assert_called_once()
            error_read.assert_called_once()
            self.assertEqual(self.app.bind("<MouseWheel>"), bindings)
            self.assertEqual(set(self.app._scroll_router.frames), set(self.app._session_views()))

            self.app.show_view("review", origin="grammar")
            self.until(lambda: not self.app.jobs.busy("review:grammar-errors"))
            self.assertEqual(review.module_menu.get(), "Gramática")
            self.assertIs(hub.review, review)
            self.assertNotIn("review", self.app.views)
            self.app.sidebar.nav_buttons["learning"].invoke()
            self.assertEqual(hub.section, "progress")
            self.assertIsNone(self.app._active_table())
            self.app.sidebar.nav_buttons["dashboard"].invoke()
            home = self.app.views["dashboard"]
            shortcut, = (control for panel in home.winfo_children() for control in panel.winfo_children()
                         if isinstance(control, ctk.CTkButton) and control.cget("text") == "Repasar mis errores")
            shortcut.invoke()
            self.assertEqual(self.app.active_view, "learning")
            self.assertEqual(hub.section, "errors")
            self.assertIs(hub.review, review)
            self.assertEqual(review.module_menu.get(), "Gramática")
        self.assertEqual(self.native_clicks, 3)
        self.assertFalse(self.errors, self.errors)

    def test_regular_verb_recommendation_discards_hidden_preparation_and_returns(self):
        self.app.show_view("learning", section="recommended")
        hub = self.app.views["learning"]
        view = hub.practice
        self.until(lambda: view.overview is not None)
        view.category_menu.set("Verbos regulares")
        view._category_changed("Verbos regulares")
        view.quantity.set(1)
        expected = view.overview.categories["regular"].recommended[0]
        enter, release = Event(), Event()
        prepare = learning_view.prepare_practice

        def hold(*args):
            enter.set()
            if not release.wait(4):
                raise RuntimeError("La prueba no liberó la preparación")
            return prepare(*args)

        try:
            with patch.object(learning_view, "prepare_practice", side_effect=hold):
                view.start_button.invoke()
                self.until(enter.is_set)
                hub.tabs["progress"].invoke()
                self.assertFalse(self.app.jobs.busy("learning:practice"))
                self.assertIsNone(self.app.exam_view)
        finally:
            release.set()

        hub.tabs["recommended"].invoke()
        view.start_button.invoke()
        self.until(lambda: view.current_mode == "exam")
        question, = view.questions
        self.assertEqual(verb_content_id(question["verb"], question["field"]), expected)
        self.app.update()
        self.assertFalse(hub.header.winfo_ismapped())
        self.assertFalse(self.app.sidebar.winfo_ismapped())
        view._submit_answer(question["correct_answer"])
        with patch("gui.views.exam_view.messagebox.askyesno", return_value=True):
            self.assertEqual(self.app._exit_exam_shortcut(), "break")
        self.until(lambda: not self.app.answers.has_unsaved and not self.app.answers.busy
                   and not self.app.answers.needs_delivery)
        self.assertEqual(hub.section, "recommended")
        self.assertTrue(hub.header.winfo_ismapped())
        self.assertTrue(self.app.sidebar.winfo_ismapped())
        self.assertEqual(profile_store.load_profile()["stats"]["completed_exams"], 0)
        with SQLiteLearningStore(self.database, read_only=True) as store:
            attempt, = store.attempts
            self.assertEqual(attempt.content_id, expected)
        self.assertFalse(self.errors, self.errors)

    def test_review_escape_keeps_origin_and_saves_one_independent_recovery(self):
        question, = build_vocabulary_questions(self.words[:1], self.words, include_options=False)
        self.app.record_answer("vocabulary", question, "falla de prueba", False, "seed:0")
        self.until(lambda: not self.app.answers.has_unsaved and not self.app.answers.busy
                   and not self.app.answers.needs_delivery)
        self.app.show_view("learning", section="errors", origin="vocabulary")
        hub = self.app.views["learning"]
        review = hub.review
        self.app.focus_force()
        self.app.update()
        review.start_button.invoke()
        self.until(lambda: review.current_mode == "exam")
        self.app.show_view("learning", section="progress")
        self.assertEqual(hub.section, "errors")
        review._submit_answer(review.questions[0]["correct_answer"])
        with patch("gui.views.exam_view.messagebox.askyesno", return_value=True):
            self.assertEqual(self.app._exit_exam_shortcut(), "break")
        self.until(lambda: not self.app.answers.has_unsaved and not self.app.answers.busy
                   and not self.app.answers.needs_delivery)
        self.assertEqual(hub.section, "errors")
        self.assertEqual(review.module_menu.get(), "Vocabulario")
        self.assertIs(self.app._active_table(), review.preview_table)
        self.assertTrue(hub.header.winfo_ismapped())
        self.assertTrue(self.app.sidebar.winfo_ismapped())
        self.assertIs(self.app.focus_get(), hub.tabs["errors"]._text_label)
        record, = difficult_store.pending_errors("vocabulary", self.app.answers.integration.vault)
        self.assertEqual(record["correct_streak"], 1)
        self.assertEqual(profile_store.load_profile()["stats"]["completed_exams"], 0)
        self.assertFalse(self.errors, self.errors)
