"""Lecciones y sesiones de Gramática con captura de respuestas calificadas."""

from dataclasses import dataclass
from datetime import datetime, timezone
from functools import partial
from math import ceil
from pathlib import Path
import re
from secrets import randbits
from time import monotonic
from tkinter import messagebox
from uuid import uuid4

import customtkinter as ctk

from core.grammar import (
    Difficulty, Exercise, ExerciseKind, Grade, Ordering, Selection, SessionMode, build_session, grade_answer,
)
from core.grammar_catalog import load_catalog
from core.grammar_presentation import build_book, load_presentation
from core.learning_integration import CompletedGrammarExam
from gui import theme
from gui.components.grammar_book import (
    BookPager, ModeCard, ReadingPage, TOPICS_PER_PAGE, WelcomeContent, page_count, reading_label,
)
from gui.components.grammar_response import ReadingBox, keyboard_button, response_control
from gui.components.quantity import QuantityControl
from gui.scrolling import SmoothScrollableFrame
from gui.widgets import card, label, menu, page_header


CATALOG_PATH = Path(__file__).resolve().parents[2] / "core" / "resources" / "grammar" / "catalog-v1.json"
_LOAD = "grammar:catalog"
_PREPARE = "grammar:prepare"
_MODES = {
    "Aprender": ("topics", "Estudia las reglas con estructuras visuales, comparaciones y ejemplos en inglés y español.", "▤", "subject"),
    "Practicar": ("practice", "Aplica lo que sabes con ejercicios, pistas opcionales y explicaciones de tus respuestas.", "✎", "complement"),
    "Evaluaciones": ("assessment", "Pon a prueba lo aprendido sin ayudas y consulta la corrección al finalizar.", "✓", "verb"),
}
_SESSION_SCREENS = {"practice", "assessment"}
_BACK = {"modes": "welcome", "topics": "modes", "book": "topics",
         "practice": "modes", "assessment": "modes"}
_SESSION_NOTICE = "Las respuestas enviadas se guardan en Mi aprendizaje. Esta revisión se muestra durante la sesión."
_ALL_TOPICS = "Todos los temas"
_DIFFICULTIES = {"Todas": (), "Inicial": (Difficulty.BEGINNER,),
                 "Intermedia": (Difficulty.INTERMEDIATE,), "Avanzada": (Difficulty.ADVANCED,)}
_FORMATS = dict(zip(ExerciseKind, (
    "Opción múltiple", "Completar", "Ordenar", "Corregir", "Transformar", "Traducir", "Verdadero o falso",
)))
_TIMES = {"Sin límite": None, "2 minutos": 120, "5 minutos": 300, "10 minutos": 600, "20 minutos": 1200}


@dataclass(frozen=True)
class GrammarAttempt:
    session_id: str
    event_id: str
    exercise: Exercise
    captured_at: datetime
    mode: SessionMode
    grade: Grade | None
    reason: str | None = None


def displayed_answer(exercise, answer):
    response = exercise.response
    if isinstance(response, Selection):
        return next(option.text for option in response.options if option.id == answer)
    if isinstance(response, Ordering):
        names = {token.id: token.text for token in response.tokens}
        return re.sub(r" +([,.!?;:])", r"\1", " ".join(names[key] for key in answer))
    return answer


def _load_grammar():
    catalog = load_catalog(CATALOG_PATH)
    return catalog, load_presentation(catalog)


class GrammarView(SmoothScrollableFrame):
    def __init__(self, master, app_controller):
        super().__init__(master, fg_color=theme.BG_MAIN, corner_radius=0,
                         scrollbar_button_color=theme.BORDER_COLOR)
        self.app = app_controller
        self.current_mode = "config"
        self.visible = False
        self.catalog = None
        self.books = None
        self.screen = "welcome"
        self.topic_index = self.book_index = 0
        self.book_topic = self.book = self.book_body = self.reading_page = None
        self.nav_panel = None
        self.nav_texts = []
        self.welcome_body = None
        self.mode_buttons = {}
        self.topics = {}
        self.concepts = {}
        self._margin = None
        self._wrap_width = None
        self.plan = None
        self.session_id = None
        self.return_view = None
        self.attempts = []
        self.response_control = None
        self._index = 0
        self._assisted = False
        self._help_tags = None
        self.timer_id = self._deadline = None

        self.grid_columnconfigure(0, weight=1)
        self.body = ctk.CTkFrame(self, fg_color="transparent", width=1)
        self.body.grid(row=0, column=0, sticky="nsew", padx=24, pady=22)
        self.config_panel = ctk.CTkFrame(self.body, fg_color="transparent", width=1)
        self.config_panel.pack(fill="x")
        self.catalog_message = label(self.config_panel, "", 13, wraplength=520, width=1)
        self.retry_button = keyboard_button(self.config_panel, "Reintentar carga", self.refresh_data)
        self.pager = BookPager(self._parent_frame, self._change_page)

        self.session_panel = card(self.config_panel, width=1)
        self._build_config()
        self._build_exam_panels()
        self.bind("<Configure>", self._layout_body, add="+")
        self._render_navigation()

    def _layout_body(self, event):
        width = self._reverse_widget_scaling(event.width)
        margin = max(24, round((width - 950) / 2))
        if margin != self._margin:
            self._margin = margin
            self.body.grid_configure(padx=margin)
            if self.pager.grid_info():
                self.pager.grid_configure(padx=margin)
        wrap = max(180, int(width - margin * 2 - 42))
        if wrap != self._wrap_width:
            self._wrap_width = wrap
            for control in (self.prompt, self.feedback, self.summary, *self.nav_texts):
                control.configure(wraplength=wrap)

    def _set_scaling(self, new_widget_scaling, new_window_scaling):
        super()._set_scaling(new_widget_scaling, new_window_scaling)
        page = getattr(self, "reading_page", None)
        if page is not None:
            page.set_scale(new_widget_scaling)
        welcome = getattr(self, "welcome_body", None)
        if welcome is not None:
            welcome.set_scale(new_widget_scaling)
        for component in getattr(self, "mode_buttons", {}).values():
            component.set_scale(new_widget_scaling)

    @staticmethod
    def _menu_row(parent, title, values, command, column):
        label(parent, title, 13, True).grid(row=0, column=column, sticky="w", padx=6)
        control = menu(parent, values, command)
        control.configure(width=1)
        control.grid(row=1, column=column, sticky="ew", padx=6, pady=(3, 0))
        return control

    def on_activated(self):
        self.visible = True
        if self.current_mode == "config":
            self.refresh_data()
        elif self.current_mode == "exam" and self._deadline is not None and self.timer_id is None:
            self._tick()

    def on_deactivated(self):
        self.visible = False
        self.app.jobs.cancel(_LOAD)
        self.app.jobs.cancel(_PREPARE)
        self._stop_timer()

    def refresh_data(self):
        if not self.visible or self.books is not None or self.app.jobs.busy(_LOAD):
            return
        self.retry_button.pack_forget()
        self.catalog_message.pack(fill="x", pady=(0, 8))
        self.app.run_background(
            _LOAD, _load_grammar, lambda data: self._catalog_loaded(*data), self.catalog_message,
            message="Cargando el catálogo de Gramática…", on_cancel=self._catalog_failed,
        )

    def _catalog_failed(self):
        if self.visible:
            self.retry_button.pack(anchor="w", pady=(0, 8))

    @property
    def section(self):
        return next((name for name, mode in _MODES.items() if mode[0] == self.screen), "Aprender")

    def enter_from_sidebar(self):
        if self.current_mode == "results":
            self.cancel_exam()
        if self.screen == "welcome":
            if self.begin_button is not None:
                self.begin_button._text_label.focus_set()
        else:
            self._navigate("welcome")

    def _catalog_loaded(self, catalog, books=None):
        if catalog is not self.catalog or books is not None:
            self.books = books
        self.catalog = catalog
        self.topics = {topic.title: topic for topic in catalog.topics}
        self.concepts = {concept.id: concept for topic in catalog.topics
                         for lesson in topic.lessons for concept in lesson.concepts}
        self.filter_topic.configure(values=[_ALL_TOPICS, *self.topics])
        self._filter_changed()
        self.catalog_message.pack_forget()
        if self.current_mode == "config" and self.screen != "modes":
            if self.screen == "book":
                topic = next((item for item in catalog.topics if item.id == self.book_topic.id), None)
                if topic is None:
                    self._navigate("topics")
                    return
                self.book_topic = topic
                self.book = (self.books or {}).get(topic.id) or build_book(topic)
                self.book_index = min(self.book_index, len(self.book.pages) - 1)
            self._render_navigation()
        elif self.current_mode == "exam" and self.plan.mode.allows_hints:
            self.rule_button.configure(state="normal" if self._exercise.concept_id in self.concepts else "disabled")

    def _navigate(self, screen):
        if self.current_mode != "config":
            return
        if self.screen != screen:
            self.app.jobs.cancel(_PREPARE)
            if self.screen in _SESSION_SCREENS:
                self.suspend_interactions()
            self.status.configure(text="")
        self.screen = screen
        self._render_navigation(focus=True)

    def _nav_text(self, parent, text, size=16, bold=False, *, color=None):
        control = reading_label(parent, text, size, bold, color=color, width=1,
                                wraplength=self._wrap_width or 520)
        self.nav_texts.append(control)
        return control

    def _render_welcome(self):
        scale = self._get_widget_scaling()
        viewport = self._parent_canvas.winfo_width()
        width = max(round(340 * scale), viewport - round(2 * (self._margin or 24) * scale))
        topics = []
        for topic in self.catalog.topics:
            book = (self.books or {}).get(topic.id)
            topics.append((book.title, book.goal) if book is not None else (topic.title, topic.lessons[0].title))
        lessons = tuple(lesson for topic in self.catalog.topics for lesson in topic.lessons)
        totals = (("Temas", len(topics)), ("Lecciones", len(lessons)),
                  ("Ejercicios", sum(len(lesson.exercises) for lesson in lessons)))
        self.welcome_body = WelcomeContent(self.nav_panel, scale, width, topics, totals)
        self.welcome_body.pack(fill="x")
        self.begin_button = keyboard_button(self.nav_panel, "Comenzar a aprender →", partial(self._navigate, "modes"),
                                            height=51, width=260, font=(theme.FONT_FAMILY, 16, "bold"))
        self.begin_button.pack(pady=(17, 0))
        return self.begin_button

    def _render_navigation(self, *, focus=False):
        self.begin_button = self.return_button = self.practice_topic_button = None
        self.review_errors_button = None
        self.mode_buttons = {}
        self.topic_buttons = {}
        self.book_body = self.reading_page = None
        self.welcome_body = None
        if self.nav_panel is not None:
            self.nav_panel.destroy()
        self.nav_texts.clear()
        self.pager.grid_forget()
        self.session_panel.pack_forget()
        self.nav_panel = ctk.CTkFrame(self.config_panel, fg_color="transparent", width=1)

        if self.screen in _BACK:
            text = "← Volver a los temas" if self.screen == "book" else "← Regresar"
            parent = self.nav_panel
            if self.screen == "modes":
                parent = ctk.CTkFrame(self.nav_panel, fg_color="transparent")
                parent.pack(fill="x", pady=(0, 12))
            self.return_button = keyboard_button(parent, text, partial(self._navigate, _BACK[self.screen]),
                                                 color=theme.BG_CARD, height=38)
            if self.screen == "modes":
                self.return_button.pack(side="left")
                self.review_errors_button = keyboard_button(
                    parent, "Repasar errores de Gramática",
                    partial(self.app.show_view, "learning", section="errors", origin="grammar"),
                    color=theme.BG_CARD, height=38, font=(theme.FONT_FAMILY, 13, "bold"),
                )
                self.review_errors_button.pack(side="left", padx=(8, 0))
            else:
                self.return_button.pack(anchor="w", pady=(0, 12))
        focus_target = self.return_button
        if self.screen == "welcome":
            if self.catalog is not None:
                focus_target = self._render_welcome()
        elif self.screen == "modes":
            self._nav_text(self.nav_panel, "¿Qué te gustaría hacer hoy?", 33, True).pack(fill="x", pady=(0, 6))
            self._nav_text(self.nav_panel, "Elige cómo quieres continuar aprendiendo inglés.", color=theme.TEXT_SECONDARY).pack(fill="x", pady=(0, 14))
            for name, (route, description, symbol, role) in _MODES.items():
                control = ModeCard(self.nav_panel, self._get_widget_scaling(), name, description, symbol, role,
                                   partial(self._navigate, route))
                control.pack(fill="x", pady=(0, 11))
                self.mode_buttons[name] = control
            focus_target = self.mode_buttons["Aprender"]
        elif self.screen == "topics":
            self._render_topics()
            focus_target = next(iter(self.topic_buttons.values()), focus_target)
        elif self.screen == "book":
            self._render_book()
        else:
            self._show_session_config()
        if self.session_panel.winfo_manager() == "pack":
            self.nav_panel.pack(fill="x", before=self.session_panel)
        else:
            self.nav_panel.pack(fill="x")
        self.scroll_to_top()
        if focus and self.visible and focus_target is not None:
            (focus_target if isinstance(focus_target, ModeCard) else focus_target._text_label).focus_set()

    def _render_topics(self):
        self._nav_text(self.nav_panel, "Explora los temas", 30, True).pack(fill="x", pady=(0, 14))
        if self.catalog is None:
            return
        total = page_count(len(self.catalog.topics), TOPICS_PER_PAGE)
        self.topic_index = min(self.topic_index, total - 1)
        start = self.topic_index * TOPICS_PER_PAGE
        for topic in self.catalog.topics[start:start + TOPICS_PER_PAGE]:
            book = (self.books or {}).get(topic.id)
            title = book.title if book is not None else topic.title
            control = keyboard_button(self.nav_panel, title, partial(self._open_book, topic),
                                      color=theme.BG_CARD, width=1, height=43, anchor="w",
                                      font=(theme.FONT_FAMILY, 17, "bold"))
            control.pack(fill="x", pady=(0, 6))
            self.topic_buttons[topic.id] = control
        self.pager.show_page(self.topic_index, total, self._margin or 24)

    def _open_book(self, topic):
        self.book_topic = topic
        self.book = (self.books or {}).get(topic.id) or build_book(topic)
        self.book_index = 0
        self._navigate("book")

    def _render_book(self):
        self._nav_text(self.nav_panel, self.book.title, 30, True).pack(fill="x", pady=(0, 8))
        if self.book.title != self.book_topic.title:
            self._nav_text(self.nav_panel, self.book_topic.title, 14, color=theme.TEXT_SECONDARY).pack(fill="x")
        self.book_body = ctk.CTkFrame(self.nav_panel, fg_color="transparent", width=1)
        self.book_body.pack(fill="x")
        self._render_book_page()

    def _render_book_page(self):
        for child in self.book_body.winfo_children():
            child.destroy()
        self.practice_topic_button = None
        page = self.book.pages[self.book_index]
        padding = (0, 2)
        self.reading_page = ReadingPage(self.book_body, self._get_widget_scaling(), page,
                                        initial_width=self.book_body.winfo_width() - sum(padding))
        self.reading_page.pack(fill="x", padx=padding)
        if self.book_index == len(self.book.pages) - 1:
            self.practice_topic_button = keyboard_button(self.book_body, "Practicar este tema", self._practice_topic)
            self.practice_topic_button.pack(anchor="w", pady=(12, 0))
        self.pager.show_page(self.book_index, len(self.book.pages), self._margin or 24)

    def _change_page(self, direction):
        if self.current_mode != "config":
            return
        if self.screen == "topics" and self.catalog is not None:
            count = page_count(len(self.catalog.topics), TOPICS_PER_PAGE)
            self.topic_index = max(0, min(count - 1, self.topic_index + direction))
            self._render_navigation()
        elif self.screen == "book":
            self.book_index = max(0, min(len(self.book.pages) - 1, self.book_index + direction))
            self._render_book_page()
            self.scroll_to_top()
        else:
            return
        control = self.pager.next if direction > 0 else self.pager.previous
        if control.cget("state") == "disabled":
            control = self.pager.previous if direction > 0 else self.pager.next
        if control.cget("state") == "normal":
            control._text_label.focus_set()

    def _show_session_config(self):
        assessment = self.screen == "assessment"
        page_header(self.nav_panel, "Gramática", "Consulta las reglas y ponlas en práctica.").pack(fill="x", pady=(0, 14))
        self.section_title.configure(text=self.section)
        self.section_note.configure(text=(
            "Las correcciones se muestran al finalizar. Puedes omitir preguntas."
            if assessment else "Puedes consultar pistas y reglas. Verás la corrección después de responder."
        ))
        if assessment:
            self.timer_row.pack(fill="x", before=self.quantity)
        else:
            self.timer_row.pack_forget()
        self.start_button.configure(text="Iniciar evaluación" if assessment else "Iniciar práctica")
        self.session_panel.pack(fill="x")

    def _practice_topic(self):
        self.filter_topic.set(self.book_topic.title)
        self._filter_changed()
        self._navigate("practice")

    def _build_config(self):
        root = ctk.CTkFrame(self.session_panel, fg_color="transparent", width=1)
        root.pack(fill="x", padx=16, pady=14)
        self.section_title = label(root, "", 18, True)
        self.section_title.pack(fill="x")
        self.section_note = label(root, "", 13, width=1, wraplength=480, color=theme.TEXT_SECONDARY)
        self.section_note.pack(fill="x", pady=(0, 10))
        filters = ctk.CTkFrame(root, fg_color="transparent", width=1)
        filters.pack(fill="x")
        filters.grid_columnconfigure((0, 1), weight=1, uniform="grammar_filters")
        self.filter_topic = self._menu_row(filters, "Tema", [_ALL_TOPICS], self._filter_changed, 0)
        self.difficulty_menu = self._menu_row(filters, "Dificultad", list(_DIFFICULTIES), self._filter_changed, 1)
        label(root, "Formatos", 13, True).pack(fill="x", pady=(12, 4))
        formats = ctk.CTkFrame(root, fg_color="transparent", width=1)
        formats.pack(fill="x", pady=(0, 10))
        formats.grid_columnconfigure((0, 1), weight=1)
        self.format_checks = {}
        for index, (kind, title) in enumerate(_FORMATS.items()):
            control = ctk.CTkCheckBox(formats, text=title, command=self._filter_changed, width=1,
                                      fg_color=theme.ACCENT_BLUE, hover_color=theme.ACCENT_BLUE_HOVER,
                                      text_color=theme.TEXT_CARD)
            control.select()
            control.grid(row=index // 2, column=index % 2, sticky="w", pady=4)
            control._text_label.configure(takefocus=True)
            control._text_label.bind("<KeyPress-space>", lambda _: "break")
            control._text_label.bind("<KeyRelease-space>", lambda _, widget=control: widget.toggle())
            self.format_checks[kind] = control
        self.timer_row = ctk.CTkFrame(root, fg_color="transparent")
        self.timer_row.grid_columnconfigure(0, weight=1)
        self.timer_menu = self._menu_row(self.timer_row, "Tiempo total", list(_TIMES), self._quantity_changed, 0)
        self.quantity = QuantityControl(root, command=self._quantity_changed)
        self.quantity.pack(fill="x", pady=(6, 0))
        self.start_button = keyboard_button(root, "Iniciar práctica", self.prepare_session, state="disabled")
        self.start_button.pack(anchor="w", pady=(3, 0))
        self.status = label(root, "", 13, width=1, wraplength=480)
        self.status.pack(fill="x", pady=(4, 0))

    def _filters(self):
        topic = self.topics.get(self.filter_topic.get())
        return dict(topic_id=topic.id if topic else None, difficulties=_DIFFICULTIES[self.difficulty_menu.get()],
                    kinds=tuple(kind for kind, control in self.format_checks.items() if control.get()))

    def _filter_changed(self, _=None):
        if self.catalog is None:
            return
        self.app.jobs.cancel(_PREPARE)
        filters = self._filters()
        available = len(build_session(self.catalog, **filters).exercises) if filters["kinds"] else 0
        self.quantity.set_total(available)
        self.status.configure(text="" if available else "No hay ejercicios compatibles con estos filtros.",
                              text_color=theme.TEXT_SECONDARY)
        self._update_start()

    def _quantity_changed(self, _=None):
        self.app.jobs.cancel(_PREPARE)
        self._update_start()

    def _update_start(self):
        try:
            self.quantity.get()
        except ValueError:
            enabled = False
        else:
            enabled = self.catalog is not None and not self.app.jobs.busy(_PREPARE)
        self.start_button.configure(state="normal" if enabled else "disabled")

    def prepare_session(self):
        if (not self.visible or self.current_mode != "config" or self.screen not in _SESSION_SCREENS
                or self.catalog is None or self.app.jobs.busy(_PREPARE)):
            return
        self.quantity.commit(notify=False)
        try:
            count = self.quantity.get()
        except ValueError:
            self._update_start()
            return
        mode = SessionMode.PRACTICE if self.screen == "practice" else SessionMode.ASSESSMENT
        seconds = _TIMES[self.timer_menu.get()] if mode is SessionMode.ASSESSMENT else None
        work = partial(build_session, self.catalog, **self._filters(), count=count,
                       mode=mode, timer_seconds=seconds, seed=randbits(32))
        self.app.run_background(_PREPARE, work, self._session_prepared, self.status,
                                self.start_button, "Preparando sesión…", on_cancel=self._update_start)

    def _session_prepared(self, plan):
        self.status.configure(text="")
        self.start_session(plan)

    def _build_exam_panels(self):
        self.exam_panel = card(self.body, width=1)
        header = ctk.CTkFrame(self.exam_panel, fg_color=theme.BG_HEADER)
        header.pack(fill="x", padx=16, pady=(14, 12))
        self.exam_title = label(header, "", 18, True)
        self.exam_title.pack(side="left", padx=(12, 4), pady=10)
        self.exit_button = keyboard_button(header, "Salir de la sesión", self.request_exit_exam,
                                           color=theme.BG_HEADER)
        self.exit_button.pack(side="right", padx=(4, 12), pady=5)
        self.question_count = label(self.exam_panel, "", 13, True)
        self.question_count.pack(fill="x", padx=16)
        self.clock_label = label(self.exam_panel, "", 13, True)
        self.prompt = label(self.exam_panel, "", 19, True, width=1, wraplength=580)
        self.prompt.pack(fill="x", padx=16, pady=(8, 16))
        self.answer_area = ctk.CTkFrame(self.exam_panel, fg_color="transparent", width=1)
        self.answer_area.pack(fill="x", padx=16, pady=(0, 8))
        self.help_frame = ctk.CTkFrame(self.exam_panel, fg_color="transparent", width=1)
        self.hint_button = keyboard_button(self.help_frame, "Ver pista", partial(self._toggle_help, "hint"),
                                           color=theme.BG_INNER)
        self.hint_button.pack(side="left", padx=(0, 8))
        self.rule_button = keyboard_button(self.help_frame, "Consultar reglas",
                                           partial(self._toggle_help, "rules"), color=theme.BG_INNER)
        self.rule_button.pack(side="left")
        self.help_box = ReadingBox(self.exam_panel, width=1, height=124)
        self.skip_button = keyboard_button(self.exam_panel, "Omitir", self._skip, color=theme.BG_INNER)
        self.feedback = label(self.exam_panel, "", 14, width=1, wraplength=580)
        self.feedback.pack(fill="x", padx=16, pady=(2, 4))
        self.next_button = keyboard_button(self.exam_panel, "Siguiente", self._advance)

        self.results_panel = card(self.body, width=1)
        label(self.results_panel, "Resultados de Gramática", 21, True).pack(fill="x", padx=16, pady=(14, 4))
        self.summary = label(self.results_panel, "", 14, True, width=1, wraplength=580)
        self.summary.pack(fill="x", padx=16, pady=(4, 6))
        label(self.results_panel, _SESSION_NOTICE, 12, color=theme.TEXT_SECONDARY,
              width=1, wraplength=420).pack(fill="x", padx=16, pady=(0, 8))
        self.review_box = ReadingBox(self.results_panel, width=1, height=374)
        self.review_box.pack(fill="x", padx=16, pady=(0, 12))
        self.back_button = keyboard_button(self.results_panel, "Volver a Gramática", self.cancel_exam)
        self.back_button.pack(anchor="w", padx=16, pady=(0, 14))

    def _view_mode(self, mode):
        self.current_mode = mode
        self.pager.grid_forget()
        panels = {"config": self.config_panel, "exam": self.exam_panel, "results": self.results_panel}
        for name, panel in panels.items():
            if mode != name:
                panel.pack_forget()
        panels[mode].pack(fill="x")
        if mode == "config":
            if self.screen == "book":
                self.pager.show_page(self.book_index, len(self.book.pages), self._margin or 24)
            elif self.screen == "topics" and self.catalog is not None:
                count = page_count(len(self.catalog.topics), TOPICS_PER_PAGE)
                self.pager.show_page(self.topic_index, count, self._margin or 24)
        self.scroll_to_top()
        if mode != "exam":
            self.app.end_exam(self)

    def start_session(self, plan, *, return_view=None, catalog=None):
        if self.current_mode == "exam" or not plan.exercises or not self.app.begin_exam(self):
            return
        self.return_view = return_view
        self.back_button.configure(text={
            "learning": "Volver a Recomendados", "review": "Volver a Errores",
        }.get(return_view, "Volver a Gramática"))
        self.plan = plan
        self.session_id = uuid4().hex
        self.attempts.clear()
        self._index = 0
        self._started_at = monotonic()
        self._deadline = self._started_at + plan.timer_seconds if plan.timer_seconds is not None else None
        try:
            if catalog is not None and catalog is not self.catalog:
                self.app.jobs.cancel(_LOAD)
                self._catalog_loaded(catalog)
            self._view_mode("exam")
            title = "Práctica de Gramática" if plan.mode.allows_hints else "Evaluación de Gramática"
            self.exam_title.configure(text="Repaso de Gramática" if return_view == "review" else title)
            self._render_question()
            self.clock_label.pack_forget()
            if self._deadline is not None:
                self.clock_label.pack(fill="x", after=self.question_count, padx=16)
                self._tick()
        except Exception:
            self.cancel_exam()
            raise

    @property
    def _exercise(self):
        return self.plan.exercises[self._index]

    def _clear_response(self):
        if self.response_control is not None:
            self.response_control.destroy()
            self.response_control = None

    def _render_question(self):
        self._clear_response()
        self._assisted = False
        self._help_tags = None
        self.help_box.pack_forget()
        self.help_frame.pack_forget()
        self.skip_button.pack_forget()
        self.next_button.pack_forget()
        self.next_button.configure(state="disabled")
        self.feedback.configure(text="", text_color=theme.TEXT_SECONDARY)
        self.question_count.configure(text=f"Pregunta {self._index + 1} de {len(self.plan.exercises)}")
        self.prompt.configure(text=self._exercise.prompt)
        self.answer_area.pack(fill="x", before=self.feedback, padx=16, pady=(0, 8))
        if self.plan.mode.allows_hints:
            self.help_frame.pack(fill="x", before=self.feedback, padx=16, pady=(0, 6))
            self.hint_button.configure(state="normal" if self._exercise.hints else "disabled")
            self.rule_button.configure(state="normal" if self._exercise.concept_id in self.concepts else "disabled")
        else:
            self.skip_button.pack(anchor="w", before=self.feedback, padx=16, pady=(0, 6))
        submit = partial(self._submit, self.session_id, self._index)
        self.response_control = response_control(self.answer_area, self._exercise.response, submit)
        self.response_control.pack(fill="x")
        self.scroll_to_top()
        self.response_control.focus_target.focus_set()

    def _toggle_help(self, kind):
        if self.current_mode != "exam" or not self.plan.mode.allows_hints or len(self.attempts) != self._index:
            return
        if self._help_tags == kind:
            self._help_tags = None
            self.help_box.pack_forget()
            return
        concept = self.concepts.get(self._exercise.concept_id)
        content = self._exercise.hints if kind == "hint" else (concept.rules if concept is not None else ())
        if content:
            self._assisted = True
            self._help_tags = kind
            self.help_box.pack(fill="x", before=self.feedback, padx=16, pady=6)
            self.help_box.show((text, "body") for text in content)

    def _submit(self, session_id, index, answer):
        if (self.current_mode != "exam" or session_id != self.session_id or index != self._index
                or len(self.attempts) != index):
            return
        if self._expire_if_needed():
            return
        captured_at = datetime.now(timezone.utc)
        result = grade_answer(self._exercise, answer, mode=self.plan.mode, assisted=self._assisted)
        attempt = GrammarAttempt(session_id, f"{session_id}:{index}", self._exercise, captured_at, self.plan.mode, result)
        self.app.record_grammar_answer(attempt, review=self.return_view == "review")
        self.attempts.append(attempt)
        if self.plan.mode.immediate_feedback:
            status, color = ("Correcta", theme.ACCENT_EMERALD) if result.correct else ("Incorrecta", theme.ACCENT_RED)
            detail = f"\n{result.option_feedback}" if result.option_feedback else ""
            assisted = " · con ayuda" if result.assisted else ""
            self.feedback.configure(text=f"{status}{assisted}\nSolución: {result.solution}\n{result.explanation}{detail}",
                                    text_color=color)
        else:
            self.feedback.configure(text="Respuesta registrada.")
        self._ready_to_advance()

    def _unanswered(self, index, captured_at, reason):
        return GrammarAttempt(self.session_id, f"{self.session_id}:{index}", self.plan.exercises[index],
                              captured_at, self.plan.mode, None, reason)

    def _skip(self):
        if (self.current_mode != "exam" or self.plan.mode is not SessionMode.ASSESSMENT
                or len(self.attempts) != self._index or self._expire_if_needed()):
            return
        self.attempts.append(self._unanswered(self._index, datetime.now(timezone.utc), "omitted"))
        self.feedback.configure(text="Pregunta omitida.")
        self._ready_to_advance()

    def _ready_to_advance(self):
        self.answer_area.pack_forget()
        self.help_frame.pack_forget()
        self.help_box.pack_forget()
        self.skip_button.pack_forget()
        self.next_button.configure(state="normal", text=(
            "Ver resultados" if self._index + 1 == len(self.plan.exercises) else "Siguiente"
        ))
        self.next_button.pack(anchor="w", padx=16, pady=(0, 14))
        self.next_button._text_label.focus_set()

    def _advance(self):
        if self.current_mode != "exam" or len(self.attempts) != self._index + 1:
            return
        if self._expire_if_needed():
            return
        self._index += 1
        if self._index == len(self.plan.exercises):
            self._finish()
        else:
            self._render_question()

    def _stop_timer(self):
        if self.timer_id is not None:
            self.after_cancel(self.timer_id)
            self.timer_id = None

    def _expire_if_needed(self):
        if self._deadline is None or monotonic() < self._deadline:
            return False
        captured = datetime.now(timezone.utc)
        self.attempts.extend(self._unanswered(index, captured, "timeout")
                             for index in range(len(self.attempts), len(self.plan.exercises)))
        self._finish(timed_out=True)
        return True

    def _tick(self):
        self.timer_id = None
        if not self.visible or self.current_mode != "exam" or self._deadline is None or self._expire_if_needed():
            return
        minutes, seconds = divmod(ceil(self._deadline - monotonic()), 60)
        self.clock_label.configure(text=f"Tiempo restante · {minutes:02}:{seconds:02}")
        self.timer_id = self.after(250, self._tick)

    def _review_paragraphs(self):
        for index, attempt in enumerate(self.attempts, 1):
            exercise, result = attempt.exercise, attempt.grade
            yield f"{index}. {exercise.prompt}", "heading"
            concept = self.concepts.get(exercise.concept_id)
            yield f"Concepto · {concept.title if concept is not None else exercise.concept_id}", "translation"
            if result is None:
                yield "Sin responder · tiempo agotado" if attempt.reason == "timeout" else "Sin responder · omitida", "body"
                result = grade_answer(exercise, "", mode=attempt.mode)
            else:
                status = "Correcta" if result.correct else "Incorrecta"
                assist = " · con ayuda" if result.assisted else ""
                yield f"{status}{assist} · {displayed_answer(exercise, result.answer)}", "body" if result.correct else "error"
            yield f"Solución · {result.solution}", "example"
            if result.variants:
                yield f"Variantes · {' / '.join(result.variants)}", "example"
            yield result.explanation, "body"
            if result.option_feedback:
                yield result.option_feedback, "body"
            yield "", "body"

    def _finish(self, *, timed_out=False):
        if self.current_mode != "exam":
            return
        self._stop_timer()
        self._deadline = None
        self._clear_response()
        total = len(self.plan.exercises)
        answered = [attempt.grade for attempt in self.attempts if attempt.grade is not None]
        correct = sum(result.correct for result in answered)
        assisted = sum(result.assisted for result in answered)
        detail = f" · Con ayuda: {assisted}" if self.plan.mode.allows_hints else ""
        accuracy = f"{correct / len(answered):.1%}" if answered else "—"
        end_note = "\nTiempo agotado." if timed_out else ""
        self.summary.configure(text=f"Total: {total} · Correctas: {correct} · Incorrectas: {len(answered) - correct}"
                                    f" · Sin responder: {total - len(answered)}\n"
                                    f"Acierto entre respondidas: {accuracy}{detail}{end_note}")
        self.review_box.show(self._review_paragraphs())
        self._view_mode("results")
        if self.plan.mode is SessionMode.ASSESSMENT:
            self.app.answers.submit_grammar_exam(CompletedGrammarExam(
                self.session_id, correct, total, max(0, monotonic() - self._started_at), datetime.now(timezone.utc),
            ))
        self.back_button._text_label.focus_set()

    def request_exit_exam(self):
        if self.current_mode == "exam" and not messagebox.askyesno(
                "Salir de Gramática", "¿Quieres salir? Las respuestas calificadas se guardarán. "
                "Se descartarán las respuestas sin enviar.",
                parent=self.winfo_toplevel()):
            return False
        self.cancel_exam()
        return True

    def cancel_exam(self):
        self._stop_timer()
        self._deadline = None
        self._clear_response()
        self.attempts.clear()
        self.plan = self.session_id = None
        return_view, self.return_view = self.return_view, None
        self.review_box.show(())
        self._view_mode("config")
        if return_view is not None and self.app.active_view == "grammar":
            if return_view == "learning":
                self.app.show_view("learning", section="recommended")
            else:
                self.app.show_view(return_view)
        else:
            target = self.start_button if self.screen in _SESSION_SCREENS else (self.return_button or self.begin_button)
            if target is not None:
                target._text_label.focus_set()

    def destroy(self):
        self.on_deactivated()
        super().destroy()
