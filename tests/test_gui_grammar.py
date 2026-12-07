"""Recorridos aislados de teoría, práctica y evaluación de Gramática."""

from dataclasses import replace
import json
from pathlib import Path
import sys
from threading import Event, get_ident
from time import perf_counter
import unittest
from unittest.mock import patch

import customtkinter as ctk

from core import config_store, difficult_store, profile_store
from core.grammar import ExerciseKind, SessionMode, build_session, grade_answer
from core.learning_store import SQLiteLearningStore
from gui import theme
from gui.components.grammar_book import ComparisonGrid
from gui.views import grammar_view
import test_gui_dropdown_clicks as dropdown
import test_gui_smoke as desktop


class GrammarDesktopTests(unittest.TestCase):
    setUpClass = classmethod(desktop.DesktopInteractionTests.setUpClass.__func__)
    setUp = desktop.DesktopInteractionTests.setUp
    close_app = desktop.DesktopInteractionTests.close_app
    until = desktop.DesktopInteractionTests.until
    click = desktop.DesktopInteractionTests.click
    reveal = dropdown.DropdownClickTests.reveal
    windows_click = dropdown.DropdownClickTests.windows_click

    def open_grammar(self):
        self.click(self.app.sidebar.nav_buttons["grammar"])
        view = self.app.views["grammar"]
        self.until(lambda: view.catalog is not None)
        return view

    def plan(self, view, mode):
        source = build_session(view.catalog, topic_id="topic.pronouns")
        by_id = {exercise.id: exercise for exercise in source.exercises}
        ids = ("pronouns-projector", "pronouns-see-you", "pronouns-pack-our")
        return replace(source, mode=mode, exercises=tuple(by_id[f"exercise.{key}"] for key in ids))

    @staticmethod
    def open_topic(view, topic_id):
        view.begin_button.invoke()
        view.mode_buttons["Aprender"].invoke()
        view.topic_buttons[topic_id].invoke()

    def test_mixed_controls_theory_focus_grading_and_feedback_in_both_modes(self):
        view = self.open_grammar()
        self.open_topic(view, "topic.pronouns")
        view.pager.next.invoke()
        self.assertIn("Pronombres de sujeto", view.reading_page.page.title)
        while not view.reading_page.page.title.endswith("Ejemplos y errores frecuentes"):
            self.assertEqual(view.pager.next.cget("state"), "normal")
            view.pager.next.invoke()
        self.assertIn("They", " ".join(control.cget("text") for control in view.reading_page._text_labels))
        from gui.components.grammar_response import OrderingControl, SelectionControl, WritingControl
        transitions = []
        for mode in SessionMode:
            with self.subTest(mode=mode), patch("gui.views.grammar_view.grade_answer", wraps=grade_answer) as grade:
                plan = self.plan(view, mode)
                view.start_session(plan)
                self.app.update()
                self.assertFalse(self.app.sidebar.winfo_ismapped())
                for exercise, kind in zip(plan.exercises, (SelectionControl, WritingControl, OrderingControl)):
                    control = view.response_control
                    self.assertIsInstance(control, kind)
                    self.assertIs(self.app.focus_get(), control.focus_target)
                    if kind is SelectionControl:
                        answer = exercise.response.correct_option_id
                        control.buttons[answer].invoke()
                    elif kind is WritingControl:
                        answer = " I see you. "
                        self.assertFalse(any(
                            self.app.tk.splitlist(self.app.tk.call("after", "info", ident)[0])[0]
                            in (control.entry._tclCommands or ())
                            for ident in self.app.tk.splitlist(self.app.tk.call("after", "info"))
                        ))
                        control.entry.insert("1.0", answer)
                        control.submit_button.invoke()
                    else:
                        answer = exercise.response.orders[0]
                        for token in answer:
                            control.token_buttons[token].invoke()
                        control.submit_button.invoke()
                    self.app.update()
                    self.assertEqual(grade.call_args.args, (exercise, answer))
                    self.assertEqual(grade.call_args.kwargs["mode"], mode)
                    feedback = view.feedback.cget("text")
                    if mode is SessionMode.PRACTICE:
                        self.assertIn(exercise.explanation, feedback)
                        self.assertIn("Correcta", feedback)
                    else:
                        self.assertEqual(feedback, "Respuesta registrada.")
                        self.assertFalse(view.help_frame.winfo_ismapped())
                    self.assertIs(self.app.focus_get(), view.next_button._text_label)
                    start = perf_counter()
                    view.next_button.invoke()
                    self.app.update_idletasks()
                    transitions.append(dict(mode=mode, from_control=kind.__name__, ms=(perf_counter() - start) * 1000))
                    self.app.update()
                    self.assertFalse(control.winfo_exists())
                self.assertIn("Correctas: 3", view.summary.cget("text"))
                self.assertIn(plan.exercises[-1].explanation, view.review_box.get("1.0", "end"))
                self.assertTrue(self.app.sidebar.winfo_ismapped())
                view.cancel_exam()
        print("GRAMMAR_TRANSITIONS", json.dumps(transitions), flush=True)

    def test_recreated_grammar_buttons_do_not_own_named_tk_fonts(self):
        view = self.open_grammar()
        with patch.object(ctk.CTkFont, "__init__", autospec=True,
                          side_effect=ctk.CTkFont.__init__) as named_font:
            self.open_topic(view, "topic.pronouns")
            view.pager.next.invoke()
            view.start_session(self.plan(view, SessionMode.PRACTICE))

        self.assertEqual([call for call in named_font.call_args_list if "family" in call.kwargs], [])

    def test_filters_clamp_quantity_and_start_a_real_prepared_session(self):
        view = self.open_grammar()
        self.assertEqual(view.quantity.maximum, 120)
        self.open_topic(view, "topic.pronouns")
        while view.pager.next.cget("state") == "normal":
            view.pager.next.invoke()
        view.practice_topic_button.invoke()
        self.assertEqual(view.filter_topic.get(), view.book_topic.title)
        self.assertEqual(view.quantity.maximum, 20)
        view.quantity.set(20)
        for kind, control in view.format_checks.items():
            if kind is not ExerciseKind.ORDER:
                control.toggle()
        self.assertEqual(view.quantity.maximum, 3)
        self.assertEqual(view.quantity.get(), 3)
        view.format_checks[ExerciseKind.ORDER].toggle()
        self.assertEqual(view.start_button.cget("state"), "disabled")
        self.assertIn("No hay ejercicios", view.status.cget("text"))
        view.format_checks[ExerciseKind.ORDER].toggle()
        view.quantity.set(2)
        main_thread = get_ident()
        worker = []

        def prepare(*args, **kwargs):
            worker.append(get_ident())
            return build_session(*args, **kwargs)

        with patch.object(grammar_view, "build_session", side_effect=prepare):
            view.start_button.invoke()
            self.until(lambda: view.current_mode == "exam")
        self.assertEqual(len(worker), 1)
        self.assertNotEqual(worker[0], main_thread)
        self.assertEqual({exercise.kind for exercise in view.plan.exercises}, {ExerciseKind.ORDER})
        self.assertEqual(len(view.plan.exercises), 2)
        self.assertIsNone(view.plan.timer_seconds)
        view.cancel_exam()
        view.return_button.invoke()
        view.mode_buttons["Evaluaciones"].invoke()
        view.timer_menu.set("5 minutos")
        view.start_button.invoke()
        self.until(lambda: view.current_mode == "exam")
        self.assertIs(view.plan.mode, SessionMode.ASSESSMENT)
        self.assertEqual(view.plan.timer_seconds, 300)

    def test_help_survives_focus_and_persists_without_changing_profile_or_vault(self):
        view = self.open_grammar()
        files = (profile_store.PROFILE_JSON, difficult_store.DIFFICULT_JSON, config_store.CONFIG_JSON)
        before = {path: Path(path).read_bytes() for path in files}
        database = self.app.answers.integration.database
        plan = replace(self.plan(view, SessionMode.PRACTICE), exercises=self.plan(view, SessionMode.PRACTICE).exercises[:1])
        with (patch.object(self.app, "record_answer") as record,
              patch.object(self.app, "finish_exam") as finish, patch.object(self.app, "checkpoint_study") as study):
            view.start_session(plan)
            self.app.update()
            view.hint_button.invoke()
            self.app.update()
            self.assertTrue(view.help_box.winfo_ismapped())
            view.rule_button.invoke()
            self.assertIn("Sujeto + verbo", view.help_box.get("1.0", "end"))
            view.rule_button.invoke()
            control = view.response_control
            key = plan.exercises[0].response.correct_option_id
            control.buttons[key].invoke()
            control.buttons[key].invoke()
            self.assertEqual(len(view.attempts), 1)
            attempt, = view.attempts
            self.assertTrue(attempt.grade.assisted)
            self.assertEqual(attempt.session_id, view.session_id)
            self.assertEqual(attempt.event_id, view.session_id + ":0")
            self.assertEqual(attempt.captured_at.utcoffset().total_seconds(), 0)
            view.next_button.invoke()
            self.assertIn("Con ayuda: 1", view.summary.cget("text"))
            view.back_button.invoke()
            self.assertEqual(view.attempts, [])
            self.assertIsNone(view.session_id)
            for spy in (record, finish, study):
                spy.assert_not_called()
        self.assertEqual({path: Path(path).read_bytes() for path in files}, before)
        self.until(lambda: not self.app.answers.pending and not self.app.answers.busy
                   and not self.app.answers.needs_delivery)
        with SQLiteLearningStore(database, read_only=True) as store:
            stored, = store.attempts
            self.assertEqual(stored.event_id, attempt.event_id)
            self.assertEqual(stored.answered_at, attempt.captured_at)
            self.assertTrue(stored.assisted)
            self.assertEqual(store.states, {})

    def test_timed_assessment_keeps_skips_and_ignores_a_late_answer(self):
        view = self.open_grammar()
        plan = replace(self.plan(view, SessionMode.ASSESSMENT), timer_seconds=120)
        with patch.object(grammar_view, "monotonic", return_value=100) as clock:
            view.start_session(plan)
            self.app.update()
            self.assertIn("02:00", view.clock_label.cget("text"))
            self.assertIsNotNone(view.timer_id)
            view.skip_button.invoke()
            self.assertEqual(view.feedback.cget("text"), "Pregunta omitida.")
            view.next_button.invoke()
            view.response_control.entry.insert("1.0", "I see you.")
            clock.return_value = 220
            view.response_control.submit_button.invoke()
            self.app.update()
            self.assertEqual(view.current_mode, "results")
            self.assertTrue(self.app.sidebar.winfo_ismapped())
            self.assertIsNone(view.timer_id)
            self.assertEqual([attempt.reason for attempt in view.attempts], ["omitted", "timeout", "timeout"])
            self.assertEqual(len({attempt.event_id for attempt in view.attempts}), 3)
            self.assertIn("Sin responder: 3", view.summary.cget("text"))
            self.assertIn("Tiempo agotado", view.summary.cget("text"))
            self.assertIn(plan.exercises[1].explanation, view.review_box.get("1.0", "end"))

    def test_repeated_keys_token_ids_and_escape_release_the_exam(self):
        view = self.open_grammar()
        catalog_plan = build_session(view.catalog, kinds=[ExerciseKind.ORDER], topic_id="topic.be")
        ordered = next(item for item in catalog_plan.exercises if item.id == "exercise.be-mechanic-location")
        token_ids = ordered.response.orders[0]
        the, other_the = [token.id for token in ordered.response.tokens if token.text.lower() == "the"]
        plan = replace(catalog_plan, exercises=(ordered,))
        view.start_session(plan)
        self.app.update()
        first = view.response_control.focus_target
        for _ in range(5):
            first.event_generate("<KeyPress-Return>")
        self.assertEqual(view.response_control.sequence, [])
        first.event_generate("<KeyRelease-Return>")
        self.assertEqual(len(view.response_control.sequence), 1)
        control = view.response_control
        control.clear_button.invoke()
        control.token_buttons[the].invoke()
        control.token_buttons[other_the].invoke()
        self.assertEqual(control.sequence, [the, other_the])
        control.chosen_buttons[the].invoke()
        self.assertEqual(control.sequence, [other_the])
        control.clear_button.invoke()
        for token in token_ids:
            control.token_buttons[token].invoke()
        with patch.object(grammar_view.messagebox, "askyesno", side_effect=[False, True]) as confirm:
            control.submit_button._text_label.event_generate("<Escape>")
            self.assertEqual(view.current_mode, "exam")
            self.app.show_view("dashboard")
            self.assertEqual(self.app.active_view, "grammar")
            control.submit_button._text_label.event_generate("<Escape>")
            self.app.update()
            self.assertIn("descartarán", confirm.call_args.args[1])
        self.assertTrue(self.app.sidebar.winfo_ismapped())
        self.assertIsNone(view.timer_id)
        self.assertFalse(control.winfo_exists())
        self.assertEqual(view.attempts, [])

    def test_inactive_load_is_discarded_and_repeated_navigation_keeps_all_palettes(self):
        started, release = Event(), Event()
        original = grammar_view.load_catalog

        def blocked(path):
            started.set()
            release.wait(4)
            return original(path)

        with patch.object(grammar_view, "load_catalog", side_effect=blocked):
            self.addCleanup(release.set)
            self.app.show_view("grammar")
            view = self.app.views["grammar"]
            self.until(started.is_set)
            self.app.show_view("dashboard")
            release.set()
            self.assertFalse(self.app.jobs.busy("grammar:catalog"))
        self.assertIsNone(view.catalog)
        times = []
        for palette, scale in zip(theme.PALETTES, (1.0, 1.25, 1.5)):
            ctk.set_widget_scaling(scale)
            self.app.update_preferences(theme=palette)
            start = perf_counter()
            self.app.sidebar.nav_buttons["grammar"].invoke()
            self.until(lambda: view.catalog is not None)
            self.open_topic(view, "topic.present-simple")
            while view.reading_page.page.title != "Conjugación de tercera persona":
                self.assertEqual(view.pager.next.cget("state"), "normal")
                view.pager.next.invoke()
            if scale == 1.5:
                self.app.minsize(850, 510)
                self.app.geometry("1000x510")
            else:
                self.app.geometry("1000x700")
            self.app.update_idletasks()
            times.append((perf_counter() - start) * 1000)
            table = next(child for child in view.reading_page.winfo_children() if isinstance(child, ComparisonGrid))
            self.assertEqual(table._cells[0][0].cget("bg"), theme.BG_INNER)
            self.assertEqual(table._cells[0][0].cget("fg"), theme.TEXT_INNER)
            if scale == 1.5:
                self.assertGreater(view._extent()[1], 0)
            view._manual_scroll("moveto", 1)
            if view._extent()[1] > 0:
                self.assertGreater(view._parent_canvas.yview()[0], 0)
            self.assertTrue(view.pager.next.winfo_viewable())
            self.app.show_view("settings")
            self.app.update()
            self.assertFalse(view.winfo_ismapped())
        print("GRAMMAR_NAVIGATION_MS", json.dumps(times), flush=True)
        self.assertFalse(self.errors, self.errors)

    @unittest.skipUnless(sys.platform == "win32", "Clics nativos de Windows.")
    def test_native_navigation_and_option_selection(self):
        self.native_clicks = 0
        nav = self.app.sidebar.nav_buttons["grammar"]._canvas
        self.windows_click(nav, 20, nav.winfo_height() // 2)
        view = self.app.views["grammar"]
        self.until(lambda: view.catalog is not None)
        plan = self.plan(view, SessionMode.PRACTICE)
        view.start_session(replace(plan, exercises=plan.exercises[:1]))
        choice = view.response_control.buttons[plan.exercises[0].response.correct_option_id]
        self.reveal(view, choice)
        target = choice._canvas
        self.windows_click(target, 20, target.winfo_height() // 2)
        self.assertEqual(len(view.attempts), 1)
        self.assertTrue(view.attempts[0].grade.correct)
        self.assertEqual(self.native_clicks, 2)
