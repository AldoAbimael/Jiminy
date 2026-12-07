"""Resumen vivo de resultados, tiempo activo y meta diaria."""
from datetime import date

import customtkinter as ctk

from core.difficult_store import pending_errors
from core.pdf_parser import load_vocabulary, load_verbs
from core.profile_store import initials, load_profile_photo, study_streak
from core.achievements import achievement_status
from gui import theme
from gui.scrolling import SmoothScrollableFrame
from gui.widgets import PagedTable, button, card, font, label, page_header


class HomeView(SmoothScrollableFrame):
    def __init__(self, master, app_controller, **kwargs):
        super().__init__(master, fg_color=theme.BG_MAIN, corner_radius=0,
                         scrollbar_button_color=theme.BORDER_COLOR, **kwargs)
        self.app = app_controller
        page_header(self, "Inicio / Dashboard", "Tu perfil, tus logros y tu progreso de aprendizaje.").pack(fill="x", padx=24, pady=(22, 18))
        identity_card = card(self)
        identity_card.pack(fill="x", padx=24, pady=(0, 18))
        self.avatar_image = None
        self.identity_stamp = None
        self.avatar_label = ctk.CTkLabel(identity_card, text="", width=88, height=88,
            corner_radius=44, fg_color=theme.ACCENT_PURPLE, text_color=theme.BUTTON_TEXT, font=font(26, True))
        self.avatar_label.pack(side="left", padx=20, pady=20)
        identity = ctk.CTkFrame(identity_card, fg_color="transparent")
        identity.pack(side="left", fill="x", expand=True, pady=20)
        self.welcome_label = label(identity, "", 25, True, wraplength=440)
        self.welcome_label.pack(fill="x")
        self.level_label = label(identity, "", color=theme.TEXT_SECONDARY)
        self.level_label.pack(fill="x", pady=(6, 10))
        button(identity, "Editar perfil", lambda: self.app.show_view("settings"), width=150).pack(anchor="w")
        self.brand_label = ctk.CTkLabel(identity_card, image=self.app.brand_image, text="")
        self.brand_label.pack(side="right", padx=20, anchor="n", pady=20)
        grid = ctk.CTkFrame(self, fg_color="transparent")
        grid.pack(fill="x", padx=20, pady=(0, 18))
        self.metric_labels = {}
        entries = [("words", "Palabras disponibles", theme.ACCENT_BLUE),
                   ("verbs", "Verbos registrados", theme.ACCENT_PURPLE),
                   ("exams", "Exámenes concluidos", theme.ACCENT_BLUE),
                   ("accuracy", "Tasa de acierto global", theme.ACCENT_EMERALD),
                   ("hours", "Horas de estudio", theme.ACCENT_CYAN),
                   ("errors", "Errores pendientes", theme.ACCENT_RED)]
        for index, (key, title, color) in enumerate(entries):
            row, column = divmod(index, 3)
            grid.grid_columnconfigure(column, weight=1, uniform="metric")
            box = card(grid)
            box.grid(row=row, column=column, sticky="nsew", padx=4, pady=4)
            label(box, title, 12, color=theme.TEXT_SECONDARY, wraplength=180).pack(fill="x", padx=14, pady=(16, 6))
            value = label(box, "0", 25, True, color)
            value.pack(fill="x", padx=14, pady=(0, 16))
            self.metric_labels[key] = value
        daily = card(self)
        daily.pack(fill="x", padx=24, pady=(0, 18))
        self.daily_label = label(daily, "", 16, True)
        self.daily_label.pack(fill="x", padx=22, pady=(18, 12))
        self.daily_progress = ctk.CTkProgressBar(daily, progress_color=theme.ACCENT_PURPLE, height=10)
        self.daily_progress.pack(fill="x", padx=22, pady=(0, 18))
        latest = card(self)
        latest.pack(fill="x", padx=24, pady=(0, 18))
        label(latest, "Tu último examen", 18, True).pack(anchor="w", padx=22, pady=(20, 8))
        self.latest_label = label(latest, "", 14, color=theme.TEXT_SECONDARY, wraplength=620)
        self.latest_label.pack(fill="x", padx=22, pady=(0, 14))
        self.latest_progress = ctk.CTkProgressBar(latest, progress_color=theme.ACCENT_BLUE, height=10)
        self.latest_progress.pack(fill="x", padx=22, pady=(0, 20))
        self.summary_label = label(self, "", 13, color=theme.TEXT_SECONDARY, wraplength=640)
        self.summary_label.pack(fill="x", padx=28, pady=(0, 18))
        shortcuts = card(self)
        shortcuts.pack(fill="x", padx=24, pady=(0, 22))
        label(shortcuts, "¿Qué quieres practicar?", 18, True).pack(anchor="w", padx=22, pady=(20, 14))
        for title, view, color in [("Practicar vocabulario por lección", "vocabulary", theme.ACCENT_BLUE),
                                    ("Evaluar verbos y sus formas", "verbs", theme.ACCENT_PURPLE),
                                    ("Repasar mis errores", "review", theme.BG_MAIN),
                                    ("Cambiar tema y preferencias", "settings", theme.BG_MAIN)]:
            button(shortcuts, title, lambda target=view: self.app.show_view(target), color=color).pack(fill="x", padx=22, pady=(0, 12))
        achievements = card(self)
        achievements.pack(fill="x", padx=24, pady=(0, 18))
        label(achievements, "Logros", 18, True).pack(anchor="w", padx=20, pady=(18, 8))
        label(achievements, "Se desbloquean con tu actividad real y se reinician al borrar las estadísticas.",
              color=theme.TEXT_SECONDARY, wraplength=680).pack(fill="x", padx=20, pady=(0, 10))
        achievement_grid = ctk.CTkFrame(achievements, fg_color="transparent")
        achievement_grid.pack(fill="x", padx=14, pady=(0, 14))
        self.achievement_widgets = {}
        for index, achievement in enumerate(achievement_status(self.app.profile)):
            row, column = divmod(index, 2)
            achievement_grid.grid_columnconfigure(column, weight=1, uniform="achievement")
            tile = card(achievement_grid, inner=True)
            tile.grid(row=row, column=column, sticky="nsew", padx=5, pady=5)
            title = label(tile, achievement['title'], 15, True, wraplength=290)
            title.pack(fill="x", padx=14, pady=(12, 4))
            label(tile, achievement['description'], 12, color=theme.TEXT_SECONDARY,
                  wraplength=290).pack(fill="x", padx=14)
            progress = ctk.CTkProgressBar(tile, height=7, progress_color=theme.ACCENT_BLUE, fg_color=theme.BORDER_COLOR)
            progress.pack(fill="x", padx=14, pady=(10, 6))
            detail = label(tile, "", 12)
            detail.pack(fill="x", padx=14, pady=(0, 12))
            self.achievement_widgets[achievement['id']] = (title, progress, detail)
        self.history_table = PagedTable(self, "Historial de exámenes",
            ["Fecha", "Módulo", "Aciertos / total", "Precisión"], weights=[3, 2, 2, 2])
        self.history_table.pack(fill="x", padx=24, pady=(0, 22))

    def on_activated(self):
        self.refresh_profile(self.app.profile)
        try:
            self.metric_labels["words"].configure(text=str(len(load_vocabulary())))
            self.metric_labels["verbs"].configure(text=str(len(load_verbs())))
        except (OSError, ValueError, TypeError) as error:
            self.summary_label.configure(text=f"No se pudo leer el catálogo: {error}")

    def refresh_profile(self, profile):
        self.welcome_label.configure(text=f"¡Hola, {profile['name']}!")
        self.level_label.configure(text=f"Nivel {profile['level']} · Racha de estudio: {study_streak(profile)} días")
        stamp = (profile['name'], profile.get('photo', ''))
        if stamp != self.identity_stamp:
            photo = load_profile_photo(profile, 176)
            self.avatar_image = ctk.CTkImage(light_image=photo, dark_image=photo, size=(88, 88)) if photo is not None else None
            self.avatar_label.configure(image=self.avatar_image, text="" if photo is not None else initials(profile['name']),
                                        fg_color="transparent" if photo is not None else theme.ACCENT_PURPLE)
            self.identity_stamp = stamp
        for achievement in achievement_status(profile):
            title, progress, detail = self.achievement_widgets[achievement['id']]
            title.configure(text=("✓ " if achievement['unlocked'] else "○ ") + achievement['title'])
            progress.set(achievement['progress'])
            detail.configure(text=("Desbloqueado · " if achievement['unlocked'] else "En progreso · ") + achievement['detail'])
        names = {'vocabulary': 'Vocabulario', 'verbs': 'Verbos', 'review': 'Repaso', 'grammar': 'Gramática'}
        self.history_table.set_rows([(item['completed_at'][:10], names.get(item['module'], item['module']),
            f"{item['correct']} / {item['total']}", f"{item['accuracy']:.1f}%")
            for item in reversed(profile['exam_history'])], reset=False)
        stats = profile["stats"]
        self.metric_labels["exams"].configure(text=str(stats["completed_exams"]))
        self.metric_labels["accuracy"].configure(text=f"{stats['global_accuracy']:.1f}%")
        self.metric_labels["hours"].configure(text=f"{stats['study_seconds'] / 3600:.2f}")
        try:
            self.metric_labels["errors"].configure(text=str(len(pending_errors(include_grammar=True))))
        except (OSError, ValueError, TypeError):
            self.metric_labels["errors"].configure(text="—")
        goal = self.app.preferences["daily_goal_minutes"]
        today_minutes = profile.get("daily_study", {}).get(date.today().isoformat(), 0) / 60
        self.daily_label.configure(text=f"Hoy: {today_minutes:.1f} de {goal} minutos · Meta diaria")
        self.daily_progress.set(min(1, today_minutes / goal))
        grammar_exams = sum(item["module"] == "grammar" for item in profile["exam_history"])
        self.summary_label.configure(text=(
            f"{stats['correct_answers']} respuestas correctas de {stats['total_questions']} evaluadas.\n"
            f"Evaluaciones de Gramática completadas: {grammar_exams}.\n"
            "La tasa global promedia los porcentajes de los exámenes concluidos, incluidos los repasos."))
        if profile["exam_history"]:
            exam = profile["exam_history"][-1]
            module = names.get(exam["module"], exam["module"])
            self.latest_label.configure(text=f"{module} · {exam['completed_at'][:10]}\n{exam['correct']} aciertos de {exam['total']} preguntas · {exam['accuracy']:.1f}%")
            self.latest_progress.set(exam["accuracy"] / 100)
        else:
            self.latest_label.configure(text="Todavía no has concluido un examen. Tu primer resultado aparecerá aquí.")
            self.latest_progress.set(0)
