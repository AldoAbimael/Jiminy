"""Exámenes reutilizables con audio, reloj activo y persistencia por respuesta."""

import math
import time
from uuid import uuid4
from tkinter import messagebox

import customtkinter as ctk

from core.answer_utils import answers_match
from gui import theme
from gui.animations import AnimatedExamProgress
from gui.scrolling import SmoothScrollableFrame
from gui.widgets import PagedTable, button, card, font, label, page_header


def wrap_choice(text, measure, width):
    """Ajusta el texto visible por píxeles, incluso si una palabra es larga."""
    lines = []
    for paragraph in text.split('\n'):
        line = ''
        for word in paragraph.split():
            candidate = f'{line} {word}' if line else word
            if line:
                if measure(candidate) <= width:
                    line = candidate
                    continue
                lines.append(line)
                line = ''
            for char in word:
                if line and measure(line + char) > width:
                    lines.append(line)
                    line = ''
                line += char
        lines.append(line)
    return '\n'.join(lines)


class ExamView(SmoothScrollableFrame):
    def __init__(self, master, app_controller, module, title, **kwargs):
        super().__init__(master, fg_color=theme.BG_MAIN, corner_radius=0,
                         scrollbar_button_color=theme.BORDER_COLOR, **kwargs)
        self.app, self.module, self.exam_title = app_controller, module, title
        self.current_mode = "config"
        self._preparing = False
        self.questions, self.exam_history = [], []
        self.current_q_idx, self.exam_score = 0, 0
        self.is_answering = self.stats_saved = self.visible = False
        self.timer_enabled = self.sudden_death = False
        self.session_id = self.timer_id = self.timer_deadline = self.clock_started = None
        self.study_job = None
        self.timer_remaining = self.elapsed_seconds = self.last_checkpoint = 0
        self.writing_strictness = "Tolerante"
        self.config_container = ctk.CTkFrame(self, fg_color="transparent")
        self.exam_container = ctk.CTkFrame(self, fg_color="transparent")
        self.exam_container.grid_columnconfigure(0, weight=1)
        self.exam_body = ctk.CTkFrame(self.exam_container, fg_color="transparent", width=1)
        self.exam_body.grid(row=0, column=0, sticky='nsew')
        self._exam_margin = None
        self._stacked_exam = None
        self.exam_container.bind('<Configure>', self._layout_exam, add='+')
        self.results_container = ctk.CTkFrame(self, fg_color="transparent")
        self.question_ui_ready = self.results_ui_ready = False
        self._switch_mode("config")

    def _switch_mode(self, mode):
        self.current_mode = mode
        target = getattr(self, f"{mode}_container")
        target.pack(fill="both", expand=True, padx=24, pady=22)
        for name in ("config", "exam", "results"):
            if mode != name:
                getattr(self, f"{name}_container").pack_forget()
        self.scroll_to_top()
        if mode != 'exam':
            self.app.end_exam(self)

    def _layout_exam(self, event):
        width = self._reverse_widget_scaling(event.width)
        margin = max(0, math.ceil((width - 1180) / 2))
        if margin != self._exam_margin:
            self._exam_margin = margin
            self.exam_body.grid(row=0, column=0, sticky='nsew', padx=margin)
        if not self.question_ui_ready:
            return
        stacked = min(width, 1180) < 880
        if stacked == self._stacked_exam:
            return
        self._stacked_exam = stacked
        self.exam_layout.grid_rowconfigure(0, minsize=0 if stacked else 460)
        self.question_card.grid_forget()
        self.answer_card.grid_forget()
        self.exam_layout.grid_columnconfigure(1, weight=0 if stacked else 1)
        self.question_card.grid(row=0, column=0, columnspan=2 if stacked else 1,
                                sticky='nsew', padx=0 if stacked else (0, 10))
        self.answer_card.grid(row=1 if stacked else 0, column=0 if stacked else 1,
                              columnspan=2 if stacked else 1, sticky='nsew',
                              padx=0 if stacked else (10, 0), pady=(16, 0) if stacked else 0)

    def on_activated(self):
        self.visible = True
        if self.current_mode == "config":
            self.refresh_data()
        elif self.current_mode == "exam":
            self._resume_clock()
            if self.is_answering and self.timer_enabled:
                self._resume_timer()

    def on_deactivated(self):
        self.visible = False
        self._pause_timer()
        self._pause_clock()

    def _clock_total(self):
        return self.elapsed_seconds + (time.monotonic() - self.clock_started if self.clock_started is not None else 0)

    def _resume_clock(self):
        if self.clock_started is None and self.current_mode == "exam" and self.visible:
            self.clock_started = time.monotonic()
            self._study_tick()

    def _study_tick(self):
        self.study_job = None
        if self.clock_started is None or self.current_mode != "exam" or not self.visible:
            return
        total = self._clock_total()
        if self.question_ui_ready:
            minutes, seconds = divmod(int(total), 60)
            self.study_label.configure(text=f"Estudio activo: {minutes:02}:{seconds:02}")
        if total - self.last_checkpoint >= 5:
            self.app.checkpoint_study(self.session_id, total)
            self.last_checkpoint = total
        self.study_job = self.after(1000, self._study_tick)

    def _pause_clock(self):
        if self.study_job is not None:
            self.after_cancel(self.study_job)
            self.study_job = None
        if self.clock_started is not None:
            self.elapsed_seconds = self._clock_total()
            self.clock_started = None
        if self.session_id and self.elapsed_seconds:
            self.app.checkpoint_study(self.session_id, self.elapsed_seconds)
            self.last_checkpoint = self.elapsed_seconds

    def prepare_exam(self, work, answer_mode, timer=False, sudden_death=False):
        if self._preparing or self.current_mode == 'exam':
            return
        feedback = getattr(self, 'status_feedback', None) or getattr(self, 'verb_feedback', None) or self.feedback
        self._preparing = True
        def release():
            self._preparing = False
        def ready(questions):
            release()
            feedback.configure(text='Examen preparado.', text_color=theme.TEXT_SECONDARY)
            self.start_session(questions, answer_mode, timer=timer, sudden_death=sudden_death)
        submitted = self.app.run_background(f'{self.module}:prepare', work, ready, feedback,
                                           self.start_button, 'Preparando examen…', on_cancel=release)
        if not submitted:
            release()

    def start_session(self, questions, answer_mode, timer=False, sudden_death=False):
        if not questions or self.current_mode == 'exam':
            return
        if not self.app.begin_exam(self):
            return
        try:
            self._start_session(questions, answer_mode, timer, sudden_death)
        except Exception:
            try:
                self.cancel_exam()
            finally:
                self.app.end_exam(self)
            raise

    def _start_session(self, questions, answer_mode, timer, sudden_death):
        if self.current_mode == "results" and not self.stats_saved:
            self._persist_result()
            if not self.stats_saved:
                self.app.end_exam(self)
                return
        self._pause_timer()
        self._pause_clock()
        self.questions, self.answer_mode = questions, answer_mode
        self.writing_strictness = self.app.preferences["writing_strictness"]
        self.session_id = uuid4().hex
        self.stats_saved = False
        self.current_q_idx = self.exam_score = 0
        self.exam_history = []
        self.elapsed_seconds = self.last_checkpoint = 0
        self.timer_enabled, self.sudden_death = bool(timer), bool(sudden_death)
        self.visible = True
        self._switch_mode("exam")
        self._render_current_question()
        self._resume_clock()

    def cancel_exam(self):
        if self.current_mode == "results" and not self.stats_saved:
            self._persist_result()
            if not self.stats_saved:
                return
        self._pause_timer()
        self._pause_clock()
        self.is_answering = False
        self.session_id = None
        self._switch_mode("config")
        self.refresh_data()

    def request_exit_exam(self):
        if self.current_mode == 'exam' and not messagebox.askyesno(
                'Salir del examen',
                '¿Quieres salir antes de finalizar?\nLas respuestas ya registradas se conservan. '
                'Esta sesión no contará como un examen completado.',
                parent=self.winfo_toplevel()):
            return False
        self.cancel_exam()
        return self.current_mode == 'config'

    def _build_question_ui(self):
        # Un intento de construcción interrumpido no deja un árbol parcial.
        for child in self.exam_body.winfo_children():
            child.destroy()
        header = ctk.CTkFrame(self.exam_body, fg_color=theme.BG_HEADER, corner_radius=theme.CORNER_RADIUS)
        header.pack(fill="x", pady=(0, 18))
        top = ctk.CTkFrame(header, fg_color="transparent")
        top.pack(fill="x", padx=20, pady=(16, 10))
        label(top, self.exam_title, 23, True, theme.HEADER_TEXT).pack(side="left")
        self.exit_exam_button = button(top, "Salir del examen", self.request_exit_exam, width=160, height=40)
        self.exit_exam_button.pack(side="right")
        info = ctk.CTkFrame(header, fg_color="transparent")
        info.pack(fill="x", padx=20, pady=(0, 10))
        self.question_label = label(info, "", bold=True, color=theme.HEADER_TEXT)
        self.question_label.pack(side="left")
        self.score_label = label(info, "", color=theme.HEADER_TEXT)
        self.score_label.pack(side="right")
        self.progress = AnimatedExamProgress(header, progress_color=theme.ACCENT_BLUE,
                                             fg_color=theme.BG_INNER, height=8)
        self.progress.pack(fill="x", padx=20, pady=(0, 16))
        self.exam_layout = ctk.CTkFrame(self.exam_body, fg_color="transparent")
        self.exam_layout.pack(fill="both", expand=True)
        self.exam_layout.grid_columnconfigure((0, 1), weight=1, uniform="exam_columns")
        self.exam_layout.grid_rowconfigure(0, weight=1, minsize=460)
        self.question_card = card(self.exam_layout)
        self.question_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        self.answer_card = card(self.exam_layout)
        self.answer_card.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        self.answer_card.grid_columnconfigure(0, weight=1)
        self.answer_card.grid_rowconfigure(0, weight=1)
        inner = ctk.CTkFrame(self.question_card, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=20, pady=20)
        self.tag_label = label(inner, "", 12, True, theme.ACCENT_CYAN, wraplength=300, width=1)
        self.tag_label.pack(fill="x", pady=(0, 12))
        self.prompt_label = label(inner, "", 16, True, wraplength=300, width=1)
        self.prompt_label.pack(fill="x", pady=(0, 16))
        self.term_label = label(inner, "", 30, True, wraplength=300, width=1)
        self.term_label.pack(fill="x", pady=(0, 10))
        button(inner, "🔊  Escuchar", self._speak_current, width=145).pack(anchor="w", pady=(0, 20))
        self.context_label = label(inner, "", 15, color=theme.TEXT_SECONDARY, wraplength=300, width=1)
        self.context_label.pack(fill="x", pady=(0, 12))
        self.translation_label = label(inner, "", 13, color=theme.TEXT_SECONDARY, wraplength=300, width=1)
        self.translation_label.pack(fill="x")
        self.audio_label = label(inner, "", 11, color=theme.TEXT_SECONDARY,
                                  textvariable=self.app.audio_status, wraplength=300, width=1)
        self.audio_label.pack(fill="x", pady=(10, 16))
        self.study_label = label(inner, "", 12, True, theme.TEXT_SECONDARY)
        self.study_label.pack(anchor="w", pady=(12, 0))
        self.timer_label = label(inner, "", 12, True, theme.ACCENT_CYAN)
        self.timer_label.pack(anchor="w", pady=(6, 0))
        self.answer_area = ctk.CTkFrame(self.answer_card, fg_color="transparent")
        self.answer_area.grid(row=0, column=0, sticky="nsew", padx=20, pady=(20, 10))
        self.choice_pool = []
        self.choice_font = font(15, True)
        for _ in range(4):
            choice = button(self.answer_area, "", lambda: None, color=theme.BG_OPTION,
                              anchor="w", font=self.choice_font, height=60,
                              border_color=theme.BORDER_COLOR, border_width=1)
            self.choice_pool.append(choice)
        self.writing_area = ctk.CTkFrame(self.answer_area, fg_color="transparent")
        self.writing_hint = label(self.writing_area, "", 13, color=theme.TEXT_SECONDARY,
                                   wraplength=300, width=1)
        self.writing_hint.pack(fill="x", pady=(0, 12))
        self.entry_field = ctk.CTkEntry(self.writing_area, height=54, font=font(15),
                                       fg_color=theme.ENTRY_BG, text_color=theme.INPUT_TEXT,
                                       border_color=theme.BORDER_COLOR, corner_radius=theme.CORNER_RADIUS,
                                       placeholder_text="Tu respuesta…")
        self.entry_field.pack(fill="x", pady=(0, 12))
        self.submit_btn = button(self.writing_area, "Comprobar respuesta", lambda: self._submit_answer(self.entry_field.get()))
        self.submit_btn.pack(fill="x")
        self.feedback_container = ctk.CTkFrame(self.answer_card, fg_color="transparent")
        self.feedback_container.grid(row=1, column=0, sticky="ew", padx=20, pady=(8, 12))
        self.feedback_label = label(self.feedback_container, "", 15, True, wraplength=300, width=1)
        self.feedback_label.pack(fill="x")
        self.next_btn = button(self.answer_card, "Siguiente >", self._advance_to_next_question, width=190, state="disabled")
        self.next_btn.grid(row=2, column=0, sticky="e", padx=20, pady=(0, 20))
        self.next_btn.bind("<Return>", self._next_event)
        self._question_width = self._answer_width = None
        self.question_card.bind("<Configure>", self._wrap_question_column, add="+")
        self.answer_card.bind("<Configure>", self._wrap_answer_column, add="+")
        self.question_ui_ready = True

    def _wrap_question_column(self, event):
        logical_width = self._reverse_widget_scaling(event.width)
        if logical_width == self._question_width:
            return
        self._question_width = logical_width
        width = max(100, logical_width - 44)
        for widget in (self.tag_label, self.prompt_label, self.term_label, self.context_label,
                       self.translation_label, self.audio_label):
            widget.configure(wraplength=width)

    def _wrap_answer_column(self, event):
        logical_width = self._reverse_widget_scaling(event.width)
        if logical_width == self._answer_width:
            return
        self._answer_width = logical_width
        width = max(100, logical_width - 44)
        self.writing_hint.configure(wraplength=width)
        self.feedback_label.configure(wraplength=width)
        for index, (widget, option) in enumerate(getattr(self, "option_buttons", [])):
            displayed = wrap_choice(f'{chr(65 + index)})  {option}', self._measure_choice, max(20, width - 40))
            widget.configure(text=displayed, height=max(60, 24 * (displayed.count('\n') + 1) + 22))

    def _measure_choice(self, text):
        family, size, weight = self.choice_font
        # El ajuste de líneas compara medidas en píxeles lógicos antes del escalado del widget.
        return self.tk.call("font", "measure", (family, -abs(size), weight), text)

    def _render_current_question(self):
        self._pause_timer()
        if self.current_q_idx >= len(self.questions):
            self._show_exam_results()
            return
        if not self.question_ui_ready:
            self._build_question_ui()
        self.is_answering = True
        question = self.questions[self.current_q_idx]
        self.question_label.configure(text=f"Pregunta {self.current_q_idx + 1} de {len(self.questions)}")
        self.score_label.configure(text=f"Aciertos: {self.exam_score} / {len(self.exam_history)}")
        self.progress.move_to(self.current_q_idx / len(self.questions))
        self.tag_label.configure(text=question.get("tag", ""))
        self.prompt_label.configure(text=question["prompt"])
        self.term_label.configure(text=question["term"])
        context = question.get("context", "")
        self.context_label.configure(text=f"Contexto: {context}" if context else "")
        translation = question.get("translation", "")
        self.translation_label.configure(text=("Traducción: se muestra al comprobar la respuesta." if question.get("field") == "translation"
                                                else f"Traducción: {translation}") if translation else "")
        self.timer_label.configure(text="")
        self.feedback_label.configure(text="")
        self.next_btn.configure(state="disabled", text="Siguiente >")
        for widget in self.choice_pool:
            widget.pack_forget()
        self.writing_area.pack_forget()
        self.option_buttons = []
        if self.answer_mode == "Opción Múltiple":
            for index, option in enumerate(question["options"]):
                width = self._answer_width or 380
                displayed = wrap_choice(f'{chr(65 + index)})  {option}', self._measure_choice, max(20, width - 84))
                choice = self.choice_pool[index]
                choice.configure(text=displayed, state="normal", fg_color=theme.BG_OPTION,
                                 border_color=theme.BORDER_COLOR, border_width=1, text_color=theme.TEXT_INNER,
                                 height=max(60, 24 * (displayed.count('\n') + 1) + 20),
                                 command=lambda value=option: self._submit_answer(value))
                choice.pack(fill="x", pady=5)
                self.option_buttons.append((choice, option))
            if self.option_buttons:
                self.option_buttons[0][0].focus_set()
        else:
            self.writing_area.pack(fill="x")
            self.writing_hint.configure(text=f"Escribe una respuesta válida · Corrección: {self.writing_strictness}")
            self.entry_field.configure(state="normal")
            self.entry_field.delete(0, "end")
            self.entry_field.bind("<Return>", self._submit_entry)
            self.submit_btn.configure(state="normal")
            self.entry_field.focus_set()
        self.timer_remaining = 10.0
        if self.timer_enabled:
            self._resume_timer()
        self.scroll_to_top()

    def _speak_current(self):
        if self.questions:
            self.app.speak(self.questions[self.current_q_idx]["term"])

    def _submit_entry(self, event=None):
        self._submit_answer(self.entry_field.get())
        return "break"

    def _submit_answer(self, answer, timed_out=False):
        if self.current_mode != "exam" or not self.is_answering or not self.visible:
            return
        self.is_answering = False
        self._pause_timer()
        question = self.questions[self.current_q_idx]
        expected = question["correct_answer"]
        strictness = self.writing_strictness if self.answer_mode == "Escritura Libre" else "Tolerante"
        correct = not timed_out and answers_match(answer, expected, strictness)
        self.exam_score += int(correct)
        self.exam_history.append({**question, "user_answer": answer or "(Sin respuesta)",
                                  "is_correct": correct, "timed_out": timed_out})
        # Se guarda al responder, incluso si después se cancela la sesión.
        self.app.record_answer(self.module, question, answer, correct,
                               event_id=f"{self.session_id}:{self.current_q_idx}", timed_out=timed_out)
        for widget, option in self.option_buttons:
            widget.configure(state="disabled", text_color_disabled=theme.TEXT_INNER)
            if option == expected:
                widget.configure(border_color=theme.TABLE_SUCCESS, border_width=3)
            elif option == answer:
                widget.configure(border_color=theme.TABLE_ERROR, border_width=3)
        if self.answer_mode == "Escritura Libre":
            self.entry_field.configure(state="disabled")
            self.entry_field.unbind("<Return>")
            self.submit_btn.configure(state="disabled")
        translation = question.get("translation", "")
        if translation:
            self.translation_label.configure(text=f"Traducción: {translation}")
        message = "¡Respuesta correcta!" if correct else f"Respuesta esperada: {expected}"
        if timed_out:
            message = "Se acabó el tiempo. " + message
        self.feedback_label.configure(text=message, text_color=theme.ACCENT_EMERALD if correct else theme.ACCENT_RED)
        self.score_label.configure(text=f"Aciertos: {self.exam_score} / {len(self.exam_history)}")
        ending = self.current_q_idx + 1 == len(self.questions) or (self.sudden_death and not correct)
        self.next_btn.configure(text="Ver resultados" if ending else "Siguiente >", state="normal")
        self.next_btn.focus_set()

    def _next_event(self, event=None):
        self._advance_to_next_question()
        return "break"

    def _advance_to_next_question(self):
        if self.current_mode != "exam" or self.is_answering or not self.visible:
            return
        if self.sudden_death and self.exam_history and not self.exam_history[-1]["is_correct"]:
            self._show_exam_results()
            return
        self.current_q_idx += 1
        self._render_current_question()

    def _resume_timer(self):
        if self.timer_id is not None or not self.visible or not self.is_answering:
            return
        self.timer_deadline = time.monotonic() + self.timer_remaining
        self._tick_timer()

    def _tick_timer(self):
        self.timer_id = None
        if not self.visible or self.current_mode != "exam" or not self.is_answering:
            return
        self.timer_remaining = max(0, self.timer_deadline - time.monotonic())
        self.timer_label.configure(text=f"Tiempo: {math.ceil(self.timer_remaining)} s")
        if self.timer_remaining <= 0:
            self._submit_answer("", timed_out=True)
        else:
            self.timer_id = self.after(200, self._tick_timer)

    def _pause_timer(self):
        if self.timer_id is not None:
            self.after_cancel(self.timer_id)
            self.timer_id = None
        if self.timer_deadline is not None:
            self.timer_remaining = max(0, self.timer_deadline - time.monotonic())
            self.timer_deadline = None

    def _persist_result(self):
        if self.stats_saved:
            self.save_label.configure(text="Estadísticas actualizadas en tu perfil.", text_color=theme.ACCENT_EMERALD)
            return
        try:
            self.app.finish_exam(self.session_id, self.module, self.exam_score,
                                 len(self.exam_history), self.elapsed_seconds)
        except (OSError, ValueError, TypeError) as error:
            self.save_label.configure(text=f"No se pudo guardar: {error}", text_color=theme.ACCENT_RED)
            self.retry_save_button.pack(fill="x", pady=(6, 0))
        else:
            self.stats_saved = True
            self.save_label.configure(text="Estadísticas actualizadas en tu perfil.", text_color=theme.ACCENT_EMERALD)
            self.retry_save_button.pack_forget()

    def _build_results_ui(self):
        self.results_ui_ready = True
        page_header(self.results_container, f"Resultados · {self.exam_title}").pack(fill="x", pady=(0, 16))
        summary = card(self.results_container)
        summary.pack(fill="x", pady=(0, 18))
        inside = ctk.CTkFrame(summary, fg_color="transparent")
        inside.pack(fill="x", padx=22, pady=20)
        self.accuracy_label = label(inside, "", 30, True, theme.ACCENT_BLUE)
        self.accuracy_label.pack(anchor="w")
        self.result_counts = label(inside, "", 15, wraplength=620)
        self.result_counts.pack(fill="x", pady=(4, 8))
        self.ending_label = label(inside, "", color=theme.TEXT_SECONDARY, wraplength=620)
        self.ending_label.pack(fill="x")
        self.save_label = label(inside, "", 12, wraplength=620)
        self.save_label.pack(fill="x", pady=(6, 8))
        self.retry_save_button = button(inside, "Reintentar guardar resultado", self._persist_result)
        actions = ctk.CTkFrame(inside, fg_color="transparent")
        actions.pack(fill="x", pady=(8, 0))
        actions.grid_columnconfigure((0, 1), weight=1)
        button(actions, "Nuevo examen", self.start_exam, color=theme.ACCENT_PURPLE).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        button(actions, "Volver a configuración", self.cancel_exam, color=theme.BG_MAIN).grid(row=0, column=1, sticky="ew", padx=(6, 0))
        self.results_table = PagedTable(self.results_container, "Revisión de respuestas",
                                        ["#", "Término / campo", "Tu respuesta", "Respuesta válida", "Resultado"],
                                        weights=[1, 3, 3, 3, 2], expanded=True, speak=self.app.speak, audio_columns=(1,))
        self.results_table.pack(fill="x")

    def _show_exam_results(self):
        if not self.exam_history:
            return
        self._pause_timer()
        self._pause_clock()
        self.is_answering = False
        self._switch_mode("results")
        if not self.results_ui_ready:
            self._build_results_ui()
        total = len(self.exam_history)
        accuracy = self.exam_score / total * 100
        self.accuracy_label.configure(text=f"{accuracy:.1f}% de acierto")
        self.result_counts.configure(text=f"{self.exam_score} aciertos · {total - self.exam_score} errores · {total} respuestas\n"
                                     f"Tiempo de estudio: {self.elapsed_seconds / 60:.1f} minutos")
        self.ending_label.configure(text="Sesión terminada por muerte súbita; se cuentan las respuestas evaluadas."
                                    if total < len(self.questions) else "Los errores quedan disponibles en Mi aprendizaje → Errores.")
        self.results_table.set_rows([
            (i, f"{row['term']}\n{row['prompt']}", row["user_answer"], row["correct_answer"],
             "Acierto" if row["is_correct"] else "Error")
            for i, row in enumerate(self.exam_history, 1)],
            [theme.TABLE_SUCCESS if row["is_correct"] else theme.TABLE_ERROR for row in self.exam_history],
            audio_texts=[row["term"] for row in self.exam_history])
        self._persist_result()
