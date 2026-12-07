"""Regresiones del avance visual en la barra de los exámenes compartidos."""

import unittest
from unittest.mock import patch

import customtkinter as ctk

from core.exam_engine import build_vocabulary_questions
from gui import theme
from gui.animations import AnimatedExamProgress
import test_gui_smoke as desktop


class ExamProgressTests(unittest.TestCase):
    setUpClass = classmethod(desktop.DesktopInteractionTests.setUpClass.__func__)
    setUp = desktop.DesktopInteractionTests.setUp
    close_app = desktop.DesktopInteractionTests.close_app
    until = desktop.DesktopInteractionTests.until

    def test_progress_retargets_without_delaying_exam_or_leaving_a_callback_on_escape(self):
        self.app.show_view("vocabulary")
        view = self.app.views["vocabulary"]
        words = view.filtered_words
        questions = build_vocabulary_questions(words[:6], words, include_options=False)
        view.start_session(questions, "Escritura Libre", timer=True)
        self.app.update()
        progress = view.progress
        self.app.update_preferences(reduce_motion=False)

        def next_question():
            view._submit_answer(view.questions[view.current_q_idx]["correct_answer"])
            self.assertEqual(view._next_event(), "break")
            return progress._progress_job

        with patch("gui.animations.monotonic", return_value=10.0) as clock:
            self.assertEqual(progress.get(), 0)
            self.assertIsNotNone(next_question())
            clock.return_value = 10.050
            self.until(lambda: 0 < progress.get() < 1 / 6)
            pending = progress._progress_job
            self.assertIsNotNone(next_question())
            self.assertNotIn(pending, self.app.tk.splitlist(self.app.tk.call("after", "info")))
            self.assertEqual(view.current_q_idx, 2)
            self.assertEqual(view._next_event(), "break")
            self.assertEqual(view.current_q_idx, 2)
            self.assertEqual(len(view.exam_history), 2)
            self.assertIsNotNone(view.timer_id)
            self.assertFalse(self.app.sidebar.winfo_viewable())

            for palette, scale in zip(theme.PALETTES, (1, 1.25, 1.5)):
                self.app.update_preferences(theme=palette)
                ctk.set_widget_scaling(scale)
                self.app.geometry("1000x700")
                self.app.update()
                self.assertEqual(progress.cget("progress_color"), theme.ACCENT_BLUE)
            clock.return_value = 10.250
            self.until(lambda: progress._progress_job is None)
            self.assertEqual(progress.get(), 2 / 6)

            self.assertIsNotNone(next_question())
            self.app.update_preferences(reduce_motion=True)
            self.assertIsNone(progress._progress_job)
            self.assertEqual(progress.get(), 3 / 6)
            self.assertIsNone(next_question())
            self.assertEqual(progress.get(), 4 / 6)
            self.app.update_preferences(reduce_motion=False)
            self.assertIsNotNone(next_question())
            with patch("gui.views.exam_view.messagebox.askyesno", return_value=True):
                self.assertEqual(self.app._exit_exam_shortcut(), "break")
            self.until(lambda: progress._progress_job is None and self.app.sidebar.winfo_viewable())
            self.assertIsNone(self.app.exam_view)
            self.assertIsNone(view.timer_id)
            self.assertEqual(progress.get(), 5 / 6)
        self.assertFalse(self.errors, self.errors)

    def test_hidden_or_destroyed_progress_releases_its_timer(self):
        host = ctk.CTkFrame(self.app.views["dashboard"])
        host.pack()
        progress = AnimatedExamProgress(host, height=8)
        progress.grid(row=0, column=0)
        progress.set(0)
        self.app.update_preferences(reduce_motion=False)
        self.app.update()
        progress.move_to(.5)
        pending = progress._progress_job
        self.assertIsNotNone(pending)
        progress.grid_forget()
        self.until(lambda: progress._progress_job is None)
        self.assertEqual(progress.get(), .5)
        self.assertNotIn(pending, self.app.tk.splitlist(self.app.tk.call("after", "info")))

        progress.grid(row=0, column=0)
        self.app.update()
        progress.move_to(.625)
        self.assertIsNotNone(progress._progress_job)
        self.app.iconify()
        self.until(lambda: self.app.state() == "iconic" and progress._progress_job is None)
        self.assertEqual(progress.get(), .625)
        self.app.deiconify()
        self.until(progress.winfo_viewable)
        self.app.update()
        progress.move_to(.75)
        pending = progress._progress_job
        self.assertIsNotNone(pending)
        progress.destroy()
        self.assertNotIn(pending, self.app.tk.splitlist(self.app.tk.call("after", "info")))
        self.assertFalse(self.errors, self.errors)
