"""Editor de identidad compartido por Perfil y Configuración."""

from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.profile_store import (initials, load_profile, load_profile_photo,
                                set_profile_photo, study_streak, update_profile)
from gui import theme
from gui.widgets import PagedTable, button, card, font, label, menu

MODULE_NAMES = {"vocabulary": "Vocabulario", "verbs": "Verbos", "review": "Repaso", "grammar": "Gramática"}


class ProfileEditor(ctk.CTkFrame):
    def __init__(self, master, app_controller):
        super().__init__(master, fg_color=theme.BG_CARD, border_color=theme.BORDER_COLOR,
                         border_width=1, corner_radius=theme.CORNER_RADIUS)
        self.app = app_controller
        self.avatar_image = None
        self.identity_stamp = None
        content = ctk.CTkFrame(self, fg_color="transparent")
        content.pack(fill="x", padx=22, pady=20)
        top = ctk.CTkFrame(content, fg_color="transparent")
        top.pack(fill="x", pady=(0, 16))
        self.avatar_label = ctk.CTkLabel(top, text="", width=90, height=90,
                                       corner_radius=45, fg_color=theme.ACCENT_PURPLE,
                                       text_color=theme.BUTTON_TEXT, font=font(26, True))
        self.avatar_label.pack(side="left", padx=(0, 18))
        identity = ctk.CTkFrame(top, fg_color="transparent")
        identity.pack(side="left", fill="x", expand=True)
        self.name_label = label(identity, "", 23, True, wraplength=460)
        self.name_label.pack(fill="x")
        self.level_label = label(identity, "", 14, True, theme.ACCENT_CYAN)
        self.level_label.pack(anchor="w", pady=(2, 6))
        button(identity, "Cambiar foto (PNG / JPG)", self._choose_photo, color=theme.ACCENT_PURPLE).pack(anchor="w")
        label(content, "Nombre", bold=True, color=theme.TEXT_SECONDARY).pack(anchor="w", pady=(0, 6))
        name_row = ctk.CTkFrame(content, fg_color="transparent")
        name_row.pack(fill="x", pady=(0, 14))
        self.name_entry = ctk.CTkEntry(name_row, height=42, font=font(15), corner_radius=12)
        self.name_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.name_entry.bind("<Return>", self._name_event)
        button(name_row, "Guardar nombre", self._save_name, width=150).pack(side="right")
        level_row = ctk.CTkFrame(content, fg_color="transparent")
        level_row.pack(fill="x")
        label(level_row, "Nivel de estudio", bold=True, color=theme.TEXT_SECONDARY).pack(side="left", padx=(0, 14))
        self.level_menu = menu(level_row, ["A1", "A2", "B1", "B2", "C1", "C2"], lambda value: self._save_changes(level=value))
        self.level_menu.pack(side="left")
        self.feedback = label(content, "El nivel es editable. La racha cuenta días con al menos un minuto de estudio.",
                              12, color=theme.TEXT_SECONDARY, wraplength=620)
        self.feedback.pack(fill="x", pady=(10, 0))
        self.refresh_profile(self.app.profile)

    def refresh_profile(self, profile):
        self.level_label.configure(text=f"Nivel {profile['level']} · Racha: {study_streak(profile)} días")
        stamp = (profile["name"], profile["level"], profile.get("photo", ""))
        if stamp == self.identity_stamp:
            return
        if self.identity_stamp is None or self.identity_stamp[0] != stamp[0]:
            self.name_entry.delete(0, "end")
            self.name_entry.insert(0, profile["name"])
        self.name_label.configure(text=profile["name"])
        self.level_menu.set(profile["level"])
        photo = load_profile_photo(profile, 180)
        self.avatar_image = ctk.CTkImage(light_image=photo, dark_image=photo, size=(90, 90)) if photo is not None else None
        self.avatar_label.configure(image=self.avatar_image, text="" if photo is not None else initials(profile["name"]),
                                    fg_color="transparent" if photo is not None else theme.ACCENT_PURPLE)
        self.identity_stamp = stamp

    def _name_event(self, event=None):
        self._save_name()
        return "break"

    def _save_name(self):
        self._save_changes(name=self.name_entry.get())

    def _save_changes(self, **changes):
        try:
            profile = update_profile(**changes)
            self.app.refresh_profile_views(profile)
            self.feedback.configure(text="Cambios guardados.", text_color=theme.ACCENT_EMERALD)
        except (OSError, ValueError) as error:
            messagebox.showerror("No se pudo guardar", str(error), parent=self.winfo_toplevel())

    def _choose_photo(self):
        path = filedialog.askopenfilename(title="Elegir foto de perfil", parent=self.winfo_toplevel(),
                                          filetypes=[("Imágenes PNG o JPG", "*.png *.jpg *.jpeg")])
        if not path:
            return
        try:
            profile = set_profile_photo(path)
            self.app.refresh_profile_views(profile)
            self.feedback.configure(text="Foto circular guardada.", text_color=theme.ACCENT_EMERALD)
        except (OSError, ValueError) as error:
            messagebox.showerror("No se pudo cargar la foto", str(error), parent=self.winfo_toplevel())


class ProfileView(ctk.CTkScrollableFrame):
    def __init__(self, master, app_controller, **kwargs):
        super().__init__(master, fg_color=theme.BG_MAIN, corner_radius=0,
                         scrollbar_button_color=theme.BORDER_COLOR, **kwargs)
        self.app = app_controller
        label(self, "Mi perfil", 26, True).pack(anchor="w", padx=24, pady=(22, 3))
        label(self, "Tu identidad y tu progreso, guardados entre sesiones.",
              color=theme.TEXT_SECONDARY).pack(anchor="w", padx=24, pady=(0, 18))
        self.editor = ProfileEditor(self, self.app)
        self.editor.pack(fill="x", padx=24, pady=(0, 18))
        stats_grid = ctk.CTkFrame(self, fg_color="transparent")
        stats_grid.pack(fill="x", padx=24, pady=(0, 18))
        self.stat_labels = {}
        for index, (key, title) in enumerate([
                ("completed_exams", "Exámenes concluidos"), ("global_accuracy", "Tasa de acierto global"),
                ("study_seconds", "Horas de estudio")]):
            stats_grid.grid_columnconfigure(index, weight=1, uniform="stats")
            box = card(stats_grid)
            box.grid(row=0, column=index, sticky="nsew", padx=4)
            label(box, title, 12, color=theme.TEXT_SECONDARY, wraplength=170).pack(padx=14, pady=(14, 4), fill="x")
            value = label(box, "0", 25, True, theme.ACCENT_BLUE)
            value.pack(padx=14, pady=(0, 14), fill="x")
            self.stat_labels[key] = value
        self.breakdown_label = label(self, "", 13, color=theme.TEXT_SECONDARY, wraplength=660)
        self.breakdown_label.pack(fill="x", padx=28, pady=(0, 18))
        button(self, "Preferencias y gestión de datos", lambda: self.app.show_view("settings"),
               color=theme.BG_CARD).pack(fill="x", padx=24, pady=(0, 18))
        self.history_table = PagedTable(self, "Historial de exámenes",
                                        ["Fecha", "Módulo", "Aciertos / total", "Precisión"], weights=[3, 2, 2, 2])
        self.history_table.pack(fill="x", padx=24, pady=(0, 22))
        self.refresh_profile(self.app.profile)

    def on_activated(self):
        self.refresh_profile(self.app.profile)

    def refresh_profile(self, profile=None):
        profile = profile if profile is not None else load_profile()
        self.editor.refresh_profile(profile)
        stats = profile["stats"]
        self.stat_labels["completed_exams"].configure(text=str(stats["completed_exams"]))
        self.stat_labels["global_accuracy"].configure(text=f"{stats['global_accuracy']:.1f}%")
        self.stat_labels["study_seconds"].configure(text=f"{stats['study_seconds'] / 3600:.2f}")
        self.breakdown_label.configure(text=(
            f"{stats['correct_answers']} aciertos de {stats['total_questions']} respuestas evaluadas.\n"
            "La tasa global promedia los porcentajes de los exámenes concluidos, incluidos los repasos.\n"
            "El tiempo incluye el estudio activo de sesiones canceladas; se pausa al cambiar de pestaña o minimizar."))
        self.history_table.set_rows([
            (item["completed_at"][:10], MODULE_NAMES.get(item["module"], item["module"]),
             f"{item['correct']} / {item['total']}", f"{item['accuracy']:.1f}%")
            for item in reversed(profile["exam_history"])], reset=False)
