"""Repaso de errores: dos aciertos consecutivos retiran un elemento de pendientes."""
import random
from functools import partial

from core.difficult_store import pending_errors
from core.exam_engine import build_choices, build_verb_choices, FIELD_LABELS
from core.grammar import SessionMode, SessionPlan
from core.grammar_snapshot import exercise_from_grammar_snapshot
from core.pdf_parser import load_vocabulary, load_verbs
from gui import theme
from gui.views.exam_view import ExamView
from gui.widgets import PagedTable, button, card, label, menu, page_header


_GRAMMAR_READ = "review:grammar-errors"
_GRAMMAR_PREPARE = "review:grammar-practice"
ORIGIN_LABELS = {"Todos": "Todos", "vocabulary": "Vocabulario", "verbs": "Verbos", "grammar": "Gramática"}
_ORIGIN_BY_LABEL = {label: origin for origin, label in ORIGIN_LABELS.items()}


def _prepare_grammar_review(items):
    exercises = []
    for item in items:
        try:
            exercises.append(exercise_from_grammar_snapshot(item["question"]))
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"No se puede recuperar el ejercicio {item['key']}: {error}") from error
    return SessionPlan(tuple(exercises), SessionMode.PRACTICE, None)


class ReviewView(ExamView):
    def __init__(self, master, app_controller, *, embedded=False, **kwargs):
        super().__init__(master, app_controller, "review", "Repaso de errores", **kwargs)
        self.items = []
        self._items_origin = None
        parent = self.config_container
        description = "Los fallos se guardan al responder. Dos aciertos consecutivos en repaso retiran el elemento de la lista pendiente."
        if embedded:
            label(parent, "Repaso de errores", 21, True).pack(fill="x", pady=(0, 4))
            label(parent, description, 13, color=theme.TEXT_SECONDARY, wraplength=560).pack(fill="x", pady=(0, 12))
        else:
            page_header(parent, "Repaso de errores", description).pack(fill="x", pady=(0, 18))
        panel = card(parent)
        panel.pack(fill="x", pady=(0, 18))
        label(panel, "Origen", 12, True).pack(fill="x", padx=22, pady=(14, 2))
        self.module_menu = menu(panel, list(ORIGIN_LABELS.values()), lambda _: self.refresh_data())
        self.module_menu.pack(fill="x", padx=22, pady=(0, 10))
        label(panel, "Cantidad", 12, True).pack(fill="x", padx=22, pady=(0, 2))
        self.quantity_menu = menu(panel, ["10", "20", "Todos"])
        self.quantity_menu.pack(fill="x", padx=22, pady=(0, 10))
        self.mode_label = label(panel, "Modalidad", 12, True)
        self.mode_label.pack(fill="x", padx=22, pady=(0, 2))
        self.test_mode = menu(panel, ["Escritura Libre", "Opción Múltiple"])
        self.test_mode.pack(fill="x", padx=22, pady=(0, 12))
        self.feedback = label(panel, "", color=theme.TEXT_SECONDARY, wraplength=620)
        self.feedback.pack(fill="x", padx=22, pady=(0, 12))
        self.start_button = button(panel, "Iniciar repaso", self.start_exam, color=theme.ACCENT_PURPLE)
        self.start_button.pack(fill="x", padx=22, pady=(0, 20))
        self.preview_table = PagedTable(parent, "Errores pendientes",
                                        ["Término", "Campo / módulo", "Respuesta válida", "Fallos", "Recuperación"],
                                        weights=[3, 3, 4, 1, 2], expanded=True, speak=self.app.speak)
        self.preview_table.pack(fill="x")

    def select_origin(self, origin):
        label = ORIGIN_LABELS[origin]
        if self.module_menu.get() != label:
            self.module_menu.set(label)
            if self.visible:
                self.refresh_data()

    def invalidate_items(self):
        self._items_origin = None

    def on_activated(self):
        if self.current_mode == "config" and self._items_origin == self.module_menu.get():
            self.visible = True
        else:
            super().on_activated()

    def refresh_data(self):
        self.app.jobs.cancel(_GRAMMAR_READ)
        self.app.jobs.cancel(_GRAMMAR_PREPARE)
        self.invalidate_items()
        if not self.visible:
            return
        module = _ORIGIN_BY_LABEL[self.module_menu.get()]
        if module == "grammar":
            self.items = []
            self.mode_label.pack_forget()
            self.test_mode.pack_forget()
            self.start_button.configure(state="disabled")
            self.preview_table.set_rows([])
            self.app.run_background(
                _GRAMMAR_READ, partial(pending_errors, module, self.app.answers.integration.vault),
                self._show_items, self.feedback, message="Consultando errores de Gramática…",
            )
            return
        try:
            self._show_items(pending_errors(module, include_grammar=True))
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.items = []
            self.start_button.configure(state="disabled")
            self.feedback.configure(text=f"No se pudo abrir la bóveda: {error}", text_color=theme.ACCENT_RED)

    def _show_items(self, items):
        self._items_origin = self.module_menu.get()
        self.items = items
        has_grammar = any(item["module"] == "grammar" for item in items)
        has_classic = any(item["module"] != "grammar" for item in items)
        mixed = has_grammar and has_classic
        if (has_grammar and not has_classic) or self.module_menu.get() == "Gramática":
            self.mode_label.pack_forget()
            self.test_mode.pack_forget()
        else:
            self.mode_label.pack(fill="x", padx=22, pady=(0, 2), before=self.feedback)
            self.test_mode.pack(fill="x", padx=22, pady=(0, 12), before=self.feedback)
        note = " Elige un origen para iniciar el repaso." if mixed else ""
        self.feedback.configure(text=f"Pendientes de repaso: {len(items)}.{note}",
                                text_color=theme.TEXT_SECONDARY)
        self.start_button.configure(state="normal" if items and not mixed else "disabled")
        rows, audio = [], []
        for item in items:
            question = item.get("question")
            if item["module"] == "grammar":
                snapshot = question if isinstance(question, dict) else {}
                exercise = snapshot.get("exercise")
                exercise = exercise if isinstance(exercise, dict) else {}
                term = exercise.get("prompt") or "Captura gramatical no disponible"
                detail = f"Gramática · {exercise.get('concept_id', 'captura pendiente de revisión')}"
                solution = snapshot.get("solution") or "—"
                audio.append("")
            else:
                term = question["term"]
                name = "Vocabulario" if item["module"] == "vocabulary" else "Verbos"
                detail = f"{FIELD_LABELS.get(question.get('field'), 'Significado')}\n{name}"
                solution = question["correct_answer"]
                audio.append(term)
            rows.append((term, detail, solution, item["mistakes"], f"{item['correct_streak']} / 2"))
        self.preview_table.set_rows(rows, audio_texts=audio)

    def start_exam(self):
        if self.current_mode == "results":
            self.cancel_exam()
            return
        if not self.visible or self.current_mode != "config":
            return
        if self.app.answers.pending or self.app.answers.needs_delivery:
            self.feedback.configure(text="El guardado de respuestas sigue pendiente.", text_color=theme.TEXT_SECONDARY)
            return
        if self.app.jobs.busy(_GRAMMAR_PREPARE) or self.app.jobs.busy(_GRAMMAR_READ):
            return
        if self.module_menu.get() != "Gramática":
            self.refresh_data()
        if not self.items:
            return
        sources = {item["module"] == "grammar" for item in self.items}
        if len(sources) != 1:
            return
        count = len(self.items) if self.quantity_menu.get() == "Todos" else min(int(self.quantity_menu.get()), len(self.items))
        chosen = random.sample(self.items, count)
        if True in sources:
            self.app.run_background(
                _GRAMMAR_PREPARE, partial(_prepare_grammar_review, chosen),
                lambda plan: self.app.start_grammar_practice(plan, "review"), self.feedback,
                control=self.start_button, message="Recuperando ejercicios de Gramática…",
            )
            return
        answer_mode = self.test_mode.get()
        def prepare():
            include_options = answer_mode == "Opción Múltiple"
            words, verbs = (load_vocabulary(), load_verbs()) if include_options else ([], [])
            translations = [word["translation"] for word in words]
            questions = []
            for item in chosen:
                question = dict(item["question"])
                question.update(review_key=item["key"], source_module=item["module"], tag="Repaso de errores · " + question.get("tag", ""))
                if not include_options:
                    question["options"] = []
                elif item["module"] == "verbs" and question.get("verb"):
                    question["options"] = build_verb_choices(question["verb"], question["field"], verbs)
                else:
                    question["options"] = build_choices(question["correct_answer"], translations)
                questions.append(question)
            random.shuffle(questions)
            return questions
        self.prepare_exam(prepare, answer_mode)

    def on_deactivated(self):
        self.app.jobs.cancel(_GRAMMAR_READ)
        self.app.jobs.cancel(_GRAMMAR_PREPARE)
        self.app.jobs.cancel("review:prepare")
        super().on_deactivated()
