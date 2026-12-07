"""Consulta y práctica adaptativa dentro del ciclo de vida de ExamView."""

from functools import partial

import customtkinter as ctk

from core.grammar_catalog import load_production_catalog
from core.learning import LearningStatus
from core.learning_presentation import CATEGORIES, build_grammar_practice, build_recommended_questions, load_overview
from core.pdf_parser import load_verbs, load_vocabulary
from gui import theme
from gui.components.quantity import QuantityControl
from gui.views.exam_view import ExamView
from gui.views.review_view import ReviewView
from gui.widgets import PagedTable, button, card, label, menu


STATUS_LABELS = {
    LearningStatus.NEW: "Nuevos",
    LearningStatus.LEARNING: "En aprendizaje",
    LearningStatus.DUE: "Repasos vencidos",
    LearningStatus.MASTERED: "Dominados",
}
_CATEGORY_BY_LABEL = {category.label: category for category in CATEGORIES}
_READ = "learning:overview"
_PREPARE = "learning:practice"
SECTIONS = {"progress": "Progreso", "recommended": "Recomendados", "errors": "Errores"}


def read_overview(path):
    return load_overview(path, words=load_vocabulary(), verbs=load_verbs(), grammar=load_production_catalog())


def prepare_practice(category, identities, options):
    words = load_vocabulary() if category.module == "vocabulary" else []
    verbs = load_verbs() if category.module == "verbs" else []
    return build_recommended_questions(
        category.key, identities, words=words, verbs=verbs, include_options=options,
    )


def prepare_grammar(path, identities):
    catalog = load_production_catalog()
    return catalog, build_grammar_practice(path, catalog, identities)


def _keyboard_button(control):
    # CTk dirige focus_set a la etiqueta interior. El binding pertenece al botón.
    control._text_label.configure(takefocus=True)

    def invoke(_event):
        control.invoke()
        return "break"

    control.bind("<Return>", invoke)
    control.bind("<space>", invoke)


class LearningHub(ctk.CTkFrame):
    """Anfitrión de las secciones y de sus dos flujos de sesión existentes."""

    def __init__(self, master, app_controller):
        super().__init__(master, fg_color=theme.BG_MAIN, corner_radius=0)
        self.app = app_controller
        self.section = "progress"
        self.visible = False
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self.header = ctk.CTkFrame(self, fg_color="transparent")
        self.header.grid(row=0, column=0, sticky="ew", padx=24, pady=(22, 0))
        banner = card(self.header, fg_color=theme.BG_HEADER, border_width=0)
        banner.pack(fill="x")
        label(banner, "Mi aprendizaje", 24, True, theme.HEADER_TEXT).pack(fill="x", padx=20, pady=(16, 4))
        subtitle = label(banner, "Conoce tu progreso, refuerza tus conocimientos y recupera tus errores.",
                         13, color=theme.HEADER_TEXT, wraplength=400)
        subtitle.pack(fill="x", padx=20, pady=(0, 16))

        def fit_subtitle(event):
            wrap = max(1, round(banner._reverse_widget_scaling(event.width)) - 40)
            if wrap != subtitle.cget("wraplength"):
                subtitle.configure(wraplength=wrap)

        banner.bind("<Configure>", fit_subtitle, add="+")
        tabs = ctk.CTkFrame(self.header, fg_color="transparent")
        tabs.pack(anchor="w", pady=(12, 0))
        self.tabs = {}
        for key, title in SECTIONS.items():
            control = ctk.CTkButton(tabs, text=title, width=112, height=36, corner_radius=16,
                                    font=(theme.FONT_FAMILY, 13, "bold"),
                                    command=partial(self.open_section, key))
            _keyboard_button(control)
            control._text_label.bind("<FocusIn>", lambda _, tab=control: tab.configure(border_width=2), add="+")
            control._text_label.bind("<FocusOut>", lambda _, tab=control: tab.configure(border_width=0), add="+")
            control.pack(side="left", padx=(0, 6))
            self.tabs[key] = control
        self.practice = LearningView(self, app_controller, self.open_section)
        self.review = None
        self.practice.grid(row=1, column=0, sticky="nsew")
        self._highlight_section()

    @property
    def active_panel(self):
        return self.review if self.section == "errors" else self.practice

    def session_panels(self):
        return (self.practice,) if self.review is None else (self.practice, self.review)

    def open_section(self, section):
        self.select_section(section)
        self.tabs[self.section].focus_set()

    def select_section(self, section, *, origin=None):
        if section not in SECTIONS:
            raise ValueError(f"Sección de aprendizaje desconocida: {section}")
        if self.app.exam_view is not None or self.app._closing_after_answers:
            return
        previous = self.active_panel
        if previous.current_mode == "results":
            previous.cancel_exam()
            if previous.current_mode != "config":
                return
        if section == "errors" and self.review is None:
            self.review = ReviewView(self, self.app, embedded=True)
        changed = section != self.section
        self.section = section
        target = self.active_panel
        if previous is not target:
            previous.on_deactivated()
            previous.suspend_interactions()
            previous.grid_forget()
        if target is self.practice and changed:
            target.show_section(section)
        elif section == "errors" and origin is not None:
            target.select_origin(origin)
        if previous is not target:
            target.grid(row=1, column=0, sticky="nsew")
            target.scroll_to_top()
            if self.visible:
                target.on_activated()
        self._highlight_section()

    def _highlight_section(self):
        for key, tab in self.tabs.items():
            selected = key == self.section
            tab.configure(fg_color=theme.ACCENT_BLUE if selected else theme.BG_INNER,
                          text_color=theme.BUTTON_TEXT if selected else theme.TEXT_INNER,
                          hover_color=theme.ACCENT_BLUE_HOVER if selected else theme.BG_CARD_HOVER)

    def set_session_active(self, active):
        if active:
            self.header.grid_forget()
        else:
            self.header.grid(row=0, column=0, sticky="ew", padx=24, pady=(22, 0))
            if self.active_panel.current_mode == "config":
                self.tabs[self.section].focus_set()

    def on_activated(self):
        if not self.visible:
            self.visible = True
            self.active_panel.on_activated()
            if self.active_panel.current_mode == "config":
                self.tabs[self.section].focus_set()

    def on_deactivated(self):
        self.visible = False
        self.active_panel.on_deactivated()
        self.practice.invalidate_overview()
        if self.review is not None:
            self.review.invalidate_items()

    def suspend_interactions(self):
        self.active_panel.suspend_interactions()

    def refresh_after_save(self):
        self.practice.invalidate_overview()
        if self.active_panel is self.practice and self.visible:
            self.practice.refresh_data()

    def refresh_after_delivery(self):
        if self.review is not None:
            self.review.invalidate_items()
            if self.section == "errors" and self.visible and self.review.current_mode == "config":
                self.review.refresh_data()


class LearningView(ExamView):
    def __init__(self, master, app_controller, open_section):
        super().__init__(master, app_controller, "vocabulary", "Mi aprendizaje")
        self.overview = None
        self.section = "progress"
        self._overview_stale = True
        self._refresh_again = False
        self._first_quantity = True
        root = self.config_container
        self.feedback = label(root, "", 12, wraplength=520)
        self.feedback.pack(fill="x")
        self.progress_panel = ctk.CTkFrame(root, fg_color="transparent")
        self.progress_panel.pack(fill="x")
        self.recommendation_panel = None

        summary = card(self.progress_panel)
        summary.pack(fill="x", pady=(0, 12))
        self.refresh_button = button(summary, "Actualizar progreso", self.refresh_data, color=theme.BG_INNER)
        _keyboard_button(self.refresh_button)
        self.refresh_button.grid(row=0, column=1, sticky="ew", padx=14, pady=12)
        label(summary, "Estado estimado", 18, True).grid(row=0, column=0, sticky="w", padx=16)
        summary.grid_columnconfigure((0, 1), weight=1, uniform="learning")
        self.metrics = {}
        for index, (status, title) in enumerate(STATUS_LABELS.items()):
            tile = card(summary, inner=True)
            tile.grid(row=1 + index // 2, column=index % 2, sticky="nsew", padx=8, pady=(0, 8))
            label(tile, title, 13).pack(fill="x", padx=12, pady=(8, 0))
            value = label(tile, "—", 22, True)
            value.pack(fill="x", padx=12, pady=(0, 8))
            self.metrics[status] = value
        self.progress_summary = label(summary, "—", 13, True, wraplength=520)
        self.progress_summary.grid(row=3, column=0, columnspan=2, sticky="ew", padx=14, pady=(6, 0))
        self.history_note = label(summary, "", 12, color=theme.TEXT_SECONDARY, wraplength=520)
        self.history_note.grid(row=4, column=0, columnspan=2, sticky="ew", padx=14, pady=(0, 10))
        self.breakdown = label(summary, "", 13, color=theme.TEXT_SECONDARY, wraplength=520)
        self.breakdown.grid(row=5, column=0, columnspan=2, sticky="ew", padx=14, pady=(2, 14))
        actions = ctk.CTkFrame(self.progress_panel, fg_color="transparent")
        actions.pack(fill="x")
        actions.grid_columnconfigure((0, 1), weight=1, uniform="learning-actions")
        for index, (title, section) in enumerate((("Ver prácticas recomendadas", "recommended"),
                                                   ("Repasar mis errores", "errors"))):
            action = button(actions, title, partial(open_section, section), color=theme.BG_CARD)
            _keyboard_button(action)
            action.grid(row=0, column=index, sticky="ew", padx=(0, 6) if not index else (6, 0))

    def _build_recommendations(self):
        root = self.recommendation_panel = ctk.CTkFrame(self.config_container, fg_color="transparent")
        practice = card(root)
        practice.pack(fill="x", pady=(0, 12))
        body = ctk.CTkFrame(practice, fg_color="transparent")
        body.pack(fill="x", padx=16, pady=12)
        label(body, "¿Qué deberías practicar?", 21, True).pack(fill="x", pady=(0, 8))
        label(body, "Categoría", 12, True).pack(fill="x")
        self.category_menu = menu(body, list(_CATEGORY_BY_LABEL), self._category_changed)
        self.category_menu.pack(fill="x", pady=(2, 8))
        self.mode_label = label(body, "Modalidad de respuesta", 12, True)
        self.mode_label.pack(fill="x")
        self.test_mode = menu(body, ["Escritura Libre", "Opción Múltiple"])
        self.test_mode.pack(fill="x", pady=(2, 8))
        self.timer_switch = ctk.CTkSwitch(body, text="Temporizador de verbos")
        self.timer_switch.pack(anchor="w", pady=(2, 8))
        self.timer_switch.configure(state="disabled")
        self.quantity_label = label(body, "Unidades a practicar", 12, True)
        self.quantity_label.pack(fill="x")
        self.quantity = QuantityControl(body, command=self._update_start)
        self.quantity.pack(fill="x")
        self.start_button = button(body, "Iniciar práctica recomendada", self.start_exam, state="disabled")
        _keyboard_button(self.start_button)
        self.start_button.pack(fill="x", pady=(4, 0))
        self.preview_table = PagedTable(
            root, "Pendientes de la categoría", ["Término", "Campo", "Estado", "Próximo repaso"],
            weights=[3, 3, 2, 3], expanded=True,
        )
        self.preview_table.pack(fill="x")
        self.quantity.set_total(0)

    def show_section(self, section):
        self.app.jobs.cancel(_PREPARE)
        self.suspend_interactions()
        self.section = section
        if section == "recommended":
            if self.recommendation_panel is None:
                self._build_recommendations()
            self.progress_panel.pack_forget()
            self.recommendation_panel.pack(fill="x")
            self._show_category()
        else:
            if self.recommendation_panel is not None:
                self.recommendation_panel.pack_forget()
            self.progress_panel.pack(fill="x")
            if self.overview is not None:
                self.feedback.configure(text="")
        self.scroll_to_top()

    def invalidate_overview(self):
        self._overview_stale = True

    def on_activated(self):
        if self.current_mode == "config" and self.overview is not None and not self._overview_stale:
            self.visible = True
        else:
            super().on_activated()

    def refresh_data(self):
        self.invalidate_overview()
        if not self.visible or self.current_mode != "config" or self.app._closing_after_answers:
            return
        if self.app.jobs.busy(_READ):
            self._refresh_again = True
            return
        if self.app.jobs.busy(_PREPARE):
            return
        self.overview = None
        self._update_start()
        database = self.app.answers.integration.database
        self.app.run_background(
            _READ, partial(read_overview, database), self._show_overview, self.feedback,
            control=self.refresh_button, message="Consultando progreso…", on_cancel=self._read_failed,
        )

    def _read_failed(self):
        self._refresh_again = False
        self._update_start()

    def _show_overview(self, overview):
        if self._refresh_again:
            self._refresh_again = False
            self.refresh_data()
            return
        self.overview = overview
        self._overview_stale = False
        for status, value in self.metrics.items():
            value.configure(text=str(sum(group.counts[status] for group in overview.categories.values())))
        accuracy = "Sin intentos independientes" if overview.accuracy is None else f"{overview.accuracy:.1%} de acierto independiente"
        self.progress_summary.configure(text=f"Intentos independientes: {overview.attempts} · {accuracy}")
        self.history_note.configure(
            text="Una unidad puede ser una palabra, un campo verbal o un concepto gramatical. "
                 f"Intentos sin asociación: {overview.unassigned_attempts}. "
                 f"Intentos de unidades retiradas: {overview.retired_attempts}."
        )
        rows = []
        for category in CATEGORIES:
            group = overview.categories[category.key]
            if category.module == "grammar":
                accuracy = f" ({group.correct / group.attempts:.1%})" if group.attempts else ""
                rows.append(f"Gramática: {len(group.recommended)} conceptos disponibles · "
                            f"{group.correct}/{group.attempts} aciertos independientes{accuracy}\n"
                            f"Prácticas con respuestas: {overview.grammar_practices} · "
                            f"Actividad asistida: {overview.assisted_correct}/{overview.assisted_attempts} aciertos")
            else:
                rows.append(f"{category.label}: {len(group.recommended)} disponibles · {group.correct}/{group.attempts} aciertos")
        self.breakdown.configure(text="\n".join(rows))
        if self.section == "recommended":
            self._show_category()
        else:
            self.feedback.configure(text="")

    def _category(self):
        return _CATEGORY_BY_LABEL[self.category_menu.get()]

    def _category_changed(self, _):
        self.app.jobs.cancel(_PREPARE)
        self._first_quantity = True
        module = self._category().module
        if module == "grammar":
            for control in (self.mode_label, self.test_mode, self.timer_switch):
                control.pack_forget()
        else:
            self.mode_label.pack(fill="x", before=self.quantity_label)
            self.test_mode.pack(fill="x", pady=(2, 8), before=self.quantity_label)
            self.timer_switch.pack(anchor="w", pady=(2, 8), before=self.quantity_label)
            self.timer_switch.configure(state="normal" if module == "verbs" else "disabled")
        self._show_category()

    def _show_category(self):
        if self.overview is None:
            return
        group = self.overview.categories[self._category().key]
        self.quantity.set_total(len(group.recommended))
        if self._first_quantity and self.quantity.maximum:
            self.quantity.set(min(10, self.quantity.maximum))
            self._first_quantity = False
        self.preview_table.set_rows([
            (row.term, row.field, STATUS_LABELS[row.status], row.due_at.astimezone().strftime("%d/%m/%Y %H:%M"))
            for row in group.pending
        ])
        self._update_start()
        if not self.app.jobs.busy(_PREPARE):
            message = "Se priorizan los repasos vencidos." if self.quantity.maximum else "Esta categoría no tiene unidades recomendadas."
            if self.app.answers.pending:
                message = "Hay respuestas por guardar. La recomendación se actualizará al confirmarlas."
            self.feedback.configure(text=message, text_color=theme.TEXT_SECONDARY)

    def _update_start(self):
        if self.recommendation_panel is None:
            return
        try:
            self.quantity.get()
        except ValueError:
            enabled = False
        else:
            enabled = (self.overview is not None and not self.app.answers.pending
                       and not self.app.jobs.busy(_PREPARE))
        self.start_button.configure(state="normal" if enabled else "disabled")

    def start_exam(self):
        if self.current_mode == "results":
            self.cancel_exam()
            return
        if (not self.visible or self.section != "recommended" or self.overview is None
                or self.app.jobs.busy(_PREPARE) or self.app.answers.pending):
            return
        self.quantity.commit(notify=False)
        try:
            count = self.quantity.get()
        except ValueError:
            self._update_start()
            return
        category = self._category()
        keys = self.overview.categories[category.key].recommended[:count]
        if category.module == "grammar":
            self.app.run_background(
                _PREPARE, partial(prepare_grammar, self.app.answers.integration.database, keys),
                lambda result: self.app.start_grammar_practice(result[1], "learning", catalog=result[0]),
                self.feedback, control=self.start_button, message="Preparando práctica de Gramática…",
                on_cancel=self._update_start,
            )
            return
        mode = self.test_mode.get()
        timer = category.module == "verbs" and self.timer_switch.get()

        def ready(questions):
            self.module = category.module
            self.start_session(questions, mode, timer=timer)

        self.app.run_background(
            _PREPARE, partial(prepare_practice, category, keys, mode == "Opción Múltiple"),
            ready, self.feedback, control=self.start_button, message="Preparando práctica…",
        )

    def on_deactivated(self):
        super().on_deactivated()
        self._refresh_again = False
        self.app.jobs.cancel(_READ)
        self.app.jobs.cancel(_PREPARE)
