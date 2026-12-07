"""Interacción aislada con Mi aprendizaje, incluidos clics Win32."""

from dataclasses import replace
import sys
from threading import Event, get_ident
import unittest
from unittest.mock import patch

import customtkinter as ctk

from core import profile_store
from core.learning import LearningStatus, verb_content_id, vocabulary_content_id
from core.learning_store import SQLiteLearningStore
from gui import theme
from gui.views import learning_view
import test_gui_smoke as desktop
import test_gui_dropdown_clicks as dropdown
from test_learning import WORD, answer, day
from test_learning_presentation import verb, word


class LearningViewTests(unittest.TestCase):
    setUpClass = classmethod(desktop.DesktopInteractionTests.setUpClass.__func__)
    close_app = desktop.DesktopInteractionTests.close_app
    until = desktop.DesktopInteractionTests.until
    windows_click = dropdown.DropdownClickTests.windows_click
    reveal = dropdown.DropdownClickTests.reveal

    def setUp(self):
        desktop.DesktopInteractionTests.setUp(self)
        self.native_clicks = 0
        self.words = [WORD, word("tree", "árbol")]
        self.verbs = [verb(), verb("walk", "Regular")]
        self.patches.enter_context(patch.object(learning_view, "load_vocabulary", return_value=self.words))
        self.patches.enter_context(patch.object(learning_view, "load_verbs", return_value=self.verbs))
        self.database = self.app.answers.integration.database

    def learning(self):
        self.app.show_view("learning", section="recommended")
        return self.app.views["learning"].practice

    def settle(self, view):
        self.until(lambda: view.overview is not None)

    def seed_due(self, key):
        with SQLiteLearningStore(self.database) as store:
            attempt = answer(when=day(-10), content_id=key)
            store.record_once(attempt)
            store.confirm_delivery(attempt.event_id)

    @unittest.skipUnless(sys.platform == "win32", "Clics nativos de Windows.")
    def test_native_vocabulary_practice_uses_due_unit_and_updates_history(self):
        self.seed_due(vocabulary_content_id(WORD))
        self.app.update_preferences(theme="Tema Morado")
        self.app.update()
        nav = self.app.sidebar.nav_buttons["learning"]._canvas
        self.windows_click(nav, 20, nav.winfo_height() // 2)
        hub = self.app.views["learning"]
        view = hub.practice
        self.settle(view)
        self.assertEqual(view.metrics[LearningStatus.DUE].cget("text"), "1")
        hub.tabs["recommended"].invoke()
        view.quantity.set(1)
        self.reveal(view, view.start_button)
        canvas = view.start_button._canvas
        self.windows_click(canvas, 20, canvas.winfo_height() // 2)
        self.until(lambda: view.current_mode == "exam")
        self.assertFalse(self.app.sidebar.winfo_ismapped())
        self.app.show_view("review")
        self.assertEqual(self.app.active_view, "learning")
        self.assertEqual(hub.section, "recommended")
        question, = view.questions
        self.assertEqual(vocabulary_content_id(question["word"]), vocabulary_content_id(WORD))
        self.assertIs(self.app.focus_get(), view.entry_field._entry)
        view.entry_field.insert(0, question["correct_answer"])
        view.entry_field._entry.event_generate("<Return>")
        self.until(lambda: not view.is_answering)
        view._advance_to_next_question()
        self.app.update()
        self.assertEqual(view.current_mode, "results")
        self.assertTrue(self.app.sidebar.winfo_ismapped())
        self.assertEqual(profile_store.load_profile()["stats"]["completed_exams"], 1)
        view.cancel_exam()
        self.assertEqual(hub.section, "recommended")
        self.until(lambda: view.overview is not None and view.overview.attempts == 2)
        with SQLiteLearningStore(self.database) as store:
            self.assertEqual(store.attempts[-1].content_id, vocabulary_content_id(WORD))
        self.assertEqual(self.native_clicks, 2)

    def test_verb_cancel_keeps_exact_field_refreshes_after_commit_and_restores_sidebar(self):
        field = "past_participle"
        key = verb_content_id(self.verbs[0], field)
        with SQLiteLearningStore(self.database) as store:
            attempt = replace(answer(when=day(-10), content_id=key), field=field,
                              session_module="verbs", source_module="verbs")
            store.record_once(attempt)
            store.confirm_delivery(attempt.event_id)
        view = self.learning()
        self.settle(view)
        view.category_menu.set("Verbos irregulares")
        view._category_changed("Verbos irregulares")
        view.quantity.set(1)
        view.timer_switch.select()
        view.start_button.invoke()
        self.until(lambda: view.current_mode == "exam")
        self.assertEqual(view.questions[0]["field"], field)
        self.assertTrue(view.timer_enabled)
        self.assertIsNotNone(view.timer_id)

        entered, release = Event(), Event()
        save = self.app.answers.integration.save_evaluated

        def hold(result):
            entered.set()
            if not release.wait(4):
                raise RuntimeError("La prueba no liberó el escritor")
            save(result)

        try:
            with patch.object(self.app.answers.integration, "save_evaluated", side_effect=hold):
                view._submit_answer(view.questions[0]["correct_answer"])
                self.until(entered.is_set)
                with patch("gui.views.exam_view.messagebox.askyesno", return_value=True):
                    self.assertEqual(self.app._exit_exam_shortcut(), "break")
                self.settle(view)
                self.assertEqual(view.overview.attempts, 1)
                self.assertEqual(view.start_button.cget("state"), "disabled")
                self.assertTrue(self.app.sidebar.winfo_ismapped())
                self.assertIsNone(view.timer_id)
                self.assertIsNone(view.study_job)
                release.set()
                self.until(lambda: view.overview is not None and view.overview.attempts == 2)
        finally:
            release.set()
        with SQLiteLearningStore(self.database) as store:
            self.assertEqual(store.attempts[-1].content_id, key)
            self.assertTrue(store.attempts[-1].correct)
        self.assertEqual(profile_store.load_profile()["stats"]["completed_exams"], 0)
        self.app.update_preferences(theme="Tema Oscuro Alternativo")
        self.app.update()
        self.assertEqual(view.cget("fg_color"), theme.BG_MAIN)

    def test_read_error_recovers_and_navigation_discards_blocked_load(self):
        with patch.object(learning_view, "read_overview", side_effect=PermissionError("lectura de prueba")):
            view = self.learning()
            self.until(lambda: "lectura de prueba" in view.feedback.cget("text"))
        self.assertEqual(view.start_button.cget("state"), "disabled")
        self.assertFalse(self.database.exists())

        read = learning_view.read_overview
        entered, release = Event(), Event()
        owner = get_ident()
        threads = []

        def hold(path):
            threads.append(get_ident())
            entered.set()
            if not release.wait(4):
                raise RuntimeError("La prueba no liberó el lector")
            return read(path)

        try:
            with patch.object(learning_view, "read_overview", side_effect=hold):
                view.refresh_button.invoke()
                self.until(entered.is_set)
                self.app.update_preferences(theme="Tema Morado")
                self.app.show_view("settings")
                self.assertFalse(self.app.jobs.busy("learning:overview"))
                release.set()
                self.app.update()
                self.assertIsNone(view.overview)
        finally:
            release.set()
        self.assertTrue(all(thread != owner for thread in threads))
        self.app.show_view("learning")
        self.settle(view)
        self.assertEqual(view.overview.attempts, 0)
        self.assertEqual(view.cget("fg_color"), theme.BG_MAIN)
        self.assertFalse(self.database.exists())

    def test_lifecycle_palettes_scroll_dpi_and_keyboard_focus(self):
        view = self.learning()
        self.settle(view)
        bindings = self.app.bind("<MouseWheel>")
        for palette, scale in zip(theme.PALETTES, (1.0, 1.25, 1.5)):
            for destination in ("dashboard", "vocabulary", "verbs", "grammar", "learning", "review", "settings"):
                self.app.show_view(destination)
            self.app.update_preferences(theme=palette)
            self.app.show_view("learning", section="recommended")
            ctk.set_widget_scaling(scale)
            self.app.update()
            self.settle(view)
            self.assertEqual(view.cget("fg_color"), theme.BG_MAIN)
            self.assertEqual(view.metrics[LearningStatus.NEW].master.cget("fg_color"), theme.BG_INNER)
            self.assertIs(self.app.views["learning"].practice, view)
            view._manual_scroll("moveto", 1.0)
            self.app.update()
            self.assertGreater(view._parent_canvas.yview()[0], 0)
        self.assertEqual(self.app.bind("<MouseWheel>"), bindings)
        self.reveal(view, view.start_button)
        self.app.focus_force()
        view.start_button.focus_set()
        self.app.update()
        focused = self.app.focus_get()
        self.assertIs(focused, view.start_button._text_label)
        view.quantity.set(1)
        focused.event_generate("<Return>")
        self.until(lambda: view.current_mode == "exam")
        with patch("gui.views.exam_view.messagebox.askyesno", return_value=True):
            self.app._exit_exam_shortcut()
        self.app.update()
        self.assertTrue(self.app.sidebar.winfo_ismapped())
        self.app._close_app()
        self.until(lambda: self.app.closed)
        self.assertFalse(self.app.tk.call("after", "info"))
        self.assertFalse(self.errors, self.errors)
