"""Temas en vivo, identidad, preferencias de estudio y gestión de datos."""
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.config_store import THEMES, STRICTNESS
from gui import theme
from gui.scrolling import SmoothScrollableFrame
from gui.profile_editor import ProfileEditor
from gui.widgets import button, card, label, menu, page_header


class SettingsView(SmoothScrollableFrame):
    def __init__(self, master, app_controller, **kwargs):
        super().__init__(master, fg_color=theme.BG_MAIN, corner_radius=0,
                         scrollbar_button_color=theme.BORDER_COLOR, **kwargs)
        self.app = app_controller
        page_header(self, "Configuración", "Adapta tu perfil, tu espacio y tus hábitos de estudio.").pack(fill="x", padx=24, pady=(22, 18))
        self.editor = ProfileEditor(self, self.app)
        self.editor.pack(fill="x", padx=24, pady=(0, 18))
        visual = self._section("Apariencia y estudio")
        label(visual, "Tema visual", bold=True, color=theme.TEXT_SECONDARY).pack(anchor="w", pady=(0, 6))
        self.theme_menu = menu(visual, list(THEMES), lambda value: self._save(theme=value))
        self.theme_menu.pack(fill="x", pady=(0, 14))
        label(visual, "Meta diaria", bold=True, color=theme.TEXT_SECONDARY).pack(anchor="w", pady=(0, 6))
        self.goal_menu = menu(visual, ["10 minutos", "20 minutos", "30 minutos"],
                              lambda value: self._save(daily_goal_minutes=int(value.split()[0])))
        self.goal_menu.pack(fill="x", pady=(0, 14))
        label(visual, "Estrictez de escritura libre", bold=True, color=theme.TEXT_SECONDARY).pack(anchor="w", pady=(0, 6))
        self.strictness_menu = menu(visual, list(STRICTNESS), lambda value: self._save(writing_strictness=value))
        self.strictness_menu.pack(fill="x", pady=(0, 10))
        label(visual, "Tolerante: ignora mayúsculas, acentos, espacios repetidos y puntuación final.\n"
              "Estándar: ignora mayúsculas y espacios repetidos; conserva acentos y puntuación.\n"
              "Estricto: exige la forma exacta; solo quita espacios al principio y al final.\n"
              "Los sinónimos registrados son válidos. Se aplica al iniciar el siguiente examen.",
              12, color=theme.TEXT_SECONDARY, wraplength=620).pack(fill="x")
        motion = self._section("Desplazamiento y movimiento")
        label(motion, "Velocidad de desplazamiento", bold=True).pack(anchor="w", pady=(0, 6))
        self.scroll_menu = menu(motion, ['Suave', 'Normal', 'Rápida'], lambda value: self._save(scroll_speed=value))
        self.scroll_menu.pack(fill="x", pady=(0, 14))
        self.motion_switch = ctk.CTkSwitch(motion, text="Reducir animaciones", command=self._motion_changed)
        self.motion_switch.pack(anchor="w", pady=(0, 8))
        label(motion, "Con animaciones reducidas, el desplazamiento responde directamente a la rueda o al touchpad.",
              color=theme.TEXT_SECONDARY, wraplength=620).pack(fill="x")
        audio = self._section("Pronunciación en inglés")
        label(audio, "El audio funciona sin conexión con una voz inglesa instalada en el sistema.",
              color=theme.TEXT_SECONDARY, wraplength=620).pack(fill="x", pady=(0, 10))
        button(audio, "🔊 Probar pronunciación", lambda: self.app.speak("Welcome. Let's practice English."),
               color=theme.ACCENT_PURPLE).pack(anchor="w")
        label(audio, "", 12, color=theme.TEXT_SECONDARY, textvariable=self.app.audio_status,
              wraplength=620).pack(fill="x", pady=(8, 0))
        data = self._section("Gestión de datos")
        label(data, "Exporta tu perfil, foto, preferencias, bóveda de errores e historial adaptativo en una copia ZIP.",
              color=theme.TEXT_SECONDARY, wraplength=620).pack(fill="x", pady=(0, 10))
        self.export_button = button(data, "Exportar Progreso", self._export)
        self.export_button.pack(fill="x", pady=(0, 10))
        button(data, "Reiniciar Estadísticas", self._reset, color=theme.BG_MAIN,
               border_width=1, border_color=theme.ACCENT_RED).pack(fill="x")
        self.feedback = label(self, "", 13, color=theme.ACCENT_EMERALD, wraplength=660)
        self.feedback.pack(fill="x", padx=28, pady=(0, 22))

    def _section(self, title):
        box = card(self)
        box.pack(fill="x", padx=24, pady=(0, 18))
        inner = ctk.CTkFrame(box, fg_color="transparent")
        inner.pack(fill="x", padx=22, pady=20)
        label(inner, title, 18, True).pack(anchor="w", pady=(0, 14))
        return inner

    def on_activated(self):
        self.refresh_profile(self.app.profile)
        self.refresh_preferences()

    def refresh_profile(self, profile):
        self.editor.refresh_profile(profile)

    def refresh_preferences(self):
        config = self.app.preferences
        self.theme_menu.set(config["theme"])
        self.goal_menu.set(f"{config['daily_goal_minutes']} minutos")
        self.strictness_menu.set(config["writing_strictness"])
        self.scroll_menu.set(config.get('scroll_speed', 'Normal'))
        if config.get('reduce_motion', False): self.motion_switch.select()
        else: self.motion_switch.deselect()

    def _motion_changed(self):
        self._save(reduce_motion=bool(self.motion_switch.get()))

    def _save(self, **changes):
        try:
            self.app.update_preferences(**changes)
            self.feedback.configure(text="Preferencias guardadas.", text_color=theme.ACCENT_EMERALD)
        except (OSError, ValueError) as error:
            self.feedback.configure(text=f"No se pudo guardar: {error}", text_color=theme.ACCENT_RED)
        self.refresh_preferences()

    def _export(self):
        runner = self.app.answers.jobs
        if runner.busy('export_progress'):
            return
        path = filedialog.asksaveasfilename(parent=self.winfo_toplevel(), title="Exportar progreso",
                                            initialfile="Jiminy_progreso.zip", defaultextension=".zip",
                                            filetypes=[("Copia ZIP", "*.zip")])
        if not path:
            return
        try:
            if self.app.answers.has_unsaved:
                raise OSError("Espera a que termine el guardado de respuestas y vuelve a intentarlo.")
            self.app.flush_pending()
        except (OSError, ValueError, TypeError) as error:
            messagebox.showerror("No se pudo exportar", str(error), parent=self.winfo_toplevel())
            return
        self.app.run_background('export_progress', lambda: self.app.answers.integration.export(path),
            lambda _: self.feedback.configure(text='Progreso exportado correctamente.', text_color=theme.ACCENT_EMERALD),
            self.feedback, control=self.export_button, message='Exportando…', runner=runner)

    def _reset(self):
        if not messagebox.askyesno("Reiniciar estadísticas",
                "Se borrarán el historial de exámenes, el tiempo acumulado y la racha, y se cerrarán las sesiones en curso.\n\n"
                "Tu nombre, foto, nivel, preferencias, bóveda de errores e historial adaptativo se conservarán. ¿Continuar?",
                parent=self.winfo_toplevel()):
            return
        try:
            self.app.reset_progress()
            self.feedback.configure(text="Estadísticas reiniciadas.", text_color=theme.ACCENT_EMERALD)
        except (OSError, ValueError, TypeError) as error:
            messagebox.showerror("No se pudo reiniciar", str(error), parent=self.winfo_toplevel())
