"""Controlador de aplicación: vistas persistentes, temas y servicios compartidos."""
import queue
import sys
from tkinter import Canvas, messagebox

import customtkinter as ctk
from PIL import Image

from core.audio_service import SpeechService
from core.tasks import TaskRunner
from core.diagnostics import setup_logging
from core.identity import APP_NAME, BRAND_RESOURCES
from core.config_store import load_config, update_config
from core import difficult_store
from core.learning_integration import AnswerQueue, LearningIntegration, capture_answer, capture_grammar_answer
from core.pdf_parser import init_default_data
from core.profile_store import (checkpoint_study, load_profile, record_exam,
                                reset_statistics, update_profile)
from gui import theme
from gui.lifecycle import cancel_widget_callbacks
from gui.sidebar import Sidebar
from gui.views.grammar_view import GrammarView
from gui.views.home_view import HomeView
from gui.views.learning_view import LearningHub
from gui.views.vocabulary_view import VocabularyView
from gui.views.verbs_view import VerbsView
from gui.views.settings_view import SettingsView
from gui.widgets import label


class ModernEnglishApp(ctk.CTk):
    def __init__(self, *, learning_path=None):
        self.logger = setup_logging()
        self.preferences = load_config()
        theme.select_theme(self.preferences["theme"])
        ctk.set_default_color_theme("blue")
        theme.install_defaults(ctk)
        ctk.set_appearance_mode("Dark")
        super().__init__()
        if sys.platform == "win32":
            self.iconbitmap(str(BRAND_RESOURCES / "jiminy-icon.ico"))
        else:
            from tkinter import PhotoImage
            self.iconphoto(True, PhotoImage(master=self, file=BRAND_RESOURCES / "jiminy-64.png"))
        with Image.open(BRAND_RESOURCES / "jiminy-128.png") as emblem:
            self.brand_image = ctk.CTkImage(emblem.copy(), size=(36, 36))
        self.bind('<Button-1>', self._focus_entry_surface, add='+')
        self.logger.info("CustomTkinter %s; Tk %s", ctk.__version__, self.tk.call("package", "provide", "Tk"))
        self.jobs = TaskRunner()
        init_default_data()
        difficult_store.load_vault()
        self.profile = load_profile()
        self.active_view = None
        self.exam_view = None
        self.pending_study = {}
        vault = difficult_store.DIFFICULT_JSON
        self.answers = AnswerQueue(
            LearningIntegration(learning_path if learning_path is not None else vault.with_name("learning.sqlite3"), vault),
            self._answers_changed,
        )
        self._closing_after_answers = False
        self.audio_status = ctk.StringVar(value="")
        self.storage_status = ctk.StringVar(value="")
        self.speech = SpeechService()
        self.closed = False
        self.title(f"{APP_NAME} • English Learning Hub")
        self.geometry("1260x820")
        self.minsize(1000, 700)
        self.configure(fg_color=theme.BG_MAIN)
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)
        self.sidebar = Sidebar(self, on_navigate=self._navigate_sidebar)
        self.sidebar.grid(row=0, column=0, rowspan=2, sticky="nsew")
        self.content = ctk.CTkFrame(self, fg_color=theme.BG_MAIN, corner_radius=0)
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)
        status = ctk.CTkFrame(self, fg_color=theme.BG_MAIN, corner_radius=0)
        status.grid(row=1, column=1, sticky="ew", padx=24)
        label(status, "", 11, color=theme.TEXT_SECONDARY, textvariable=self.audio_status,
              wraplength=780).pack(fill="x")
        label(status, "", 11, color=theme.ACCENT_RED, textvariable=self.storage_status,
              wraplength=780).pack(fill="x")
        self.views = {}
        self.view_classes = {
            "dashboard": HomeView, "vocabulary": VocabularyView, "verbs": VerbsView,
            "settings": SettingsView, "learning": LearningHub,
            "grammar": GrammarView,
        }
        self.show_view("dashboard")
        self.protocol("WM_DELETE_WINDOW", self._close_app)
        self.bind("<Unmap>", self._window_hidden, add="+")
        self.bind("<Map>", self._window_shown, add="+")
        self.bind('<Control-f>', self._focus_search, add='+')
        self.bind('<Alt-Left>', lambda event: self._page_shortcut(-1), add='+')
        self.bind('<Alt-Right>', lambda event: self._page_shortcut(1), add='+')
        self.bind('<Escape>', self._exit_exam_shortcut, add='+')
        self.jobs_job = self.after(60, self._poll_jobs)
        self.audio_job = self.after(150, self._poll_audio)
        self.retry_job = self.after(3000, self._retry_pending)
        self.answers.pump()

    def _navigate_sidebar(self, view_name):
        self.show_view(view_name)
        if view_name == "grammar" and self.active_view == view_name and self.exam_view is None:
            self.views[view_name].enter_from_sidebar()

    def show_view(self, view_name, *, section=None, origin=None):
        if self.exam_view is not None:
            return
        if view_name == "review":
            view_name, section = "learning", "errors"
        if view_name not in self.view_classes:
            return
        previous = self.views.get(self.active_view)
        if view_name not in self.views:
            # La pantalla anterior permanece visible mientras se construye la nueva.
            self.views[view_name] = self.view_classes[view_name](self.content, app_controller=self)
        target = self.views[view_name]
        if view_name == "learning":
            target.select_section(section or "progress", origin=origin)
        if previous is not None and previous is not target and hasattr(previous, "on_deactivated"):
            previous.on_deactivated()
        if previous is not None and previous is not target:
            if hasattr(previous, 'suspend_interactions'):
                previous.suspend_interactions()
            if hasattr(previous, 'module'):
                self.jobs.cancel(f'{previous.module}:prepare')
        target.grid(row=0, column=0, sticky="nsew")
        if previous is not None and previous is not target:
            # CTk conserva su última llamada a grid al usar grid_remove y la
            # repite al cambiar el DPI, haciendo visibles pantallas inactivas.
            # La geometría completa se restaura arriba al activar cada vista.
            previous.grid_forget()
        self.active_view = view_name
        if hasattr(target, "on_activated"):
            target.on_activated()
        self.sidebar.set_active_view(view_name)

    def _active_panel(self):
        view = self.views.get(self.active_view)
        return view.active_panel if self.active_view == "learning" else view

    def _session_views(self):
        for name, view in self.views.items():
            if name == "learning":
                yield from view.session_panels()
            else:
                yield view

    def begin_exam(self, view):
        """Reserva la navegación sin reconstruir el menú ni sus controles."""
        if self._closing_after_answers or self.answers.jobs.busy("export_progress"):
            return False
        if self._active_panel() is not view:
            return False
        if self.exam_view is not None and self.exam_view is not view:
            return False
        self.exam_view = view
        if self.active_view == "learning":
            self.views["learning"].set_session_active(True)
        self.sidebar.grid_forget()  # No reaparece al cambiar la escala de CTk.
        return True

    def end_exam(self, view):
        if self.exam_view is view:
            self.exam_view = None
            if self.active_view == "learning":
                self.views["learning"].set_session_active(False)
            self.sidebar.grid(row=0, column=0, rowspan=2, sticky='nsew')
            # Al volver a insertar este contenedor, Tk 9 reactiva la
            # propagación de sus hijos. Conservar la anchura fijada por Sidebar.
            self.sidebar.grid_propagate(False)

    def start_grammar_practice(self, plan, origin, *, catalog=None):
        hub = self.views.get("learning")
        section = "errors" if origin == "review" else "recommended"
        if (self.active_view != "learning" or hub.section != section or self.exam_view is not None or self._closing_after_answers
                or self.answers.jobs.busy("export_progress")):
            return
        self.show_view("grammar")
        self.views["grammar"].start_session(plan, return_view=origin, catalog=catalog)

    def _exit_exam_shortcut(self, event=None):
        if self.exam_view is not None:
            self.exam_view.request_exit_exam()
            return 'break'

    def _active_table(self):
        view = self._active_panel()
        if view is None:
            return None
        if self.active_view == "learning" and self.views["learning"].section == "progress":
            return None
        mode = getattr(view, 'current_mode', 'config')
        if mode == 'exam':
            return None
        name = 'results_table' if mode == 'results' else 'preview_table'
        return getattr(view, name, None)

    def _focus_entry_surface(self, event):
        # El margen de CTkEntry es un Canvas, no la entrada nativa. Evitar
        # que el bind_all de CTk envíe allí el foco después de este clic.
        parent = getattr(event.widget, 'master', None)
        if isinstance(event.widget, Canvas) and isinstance(parent, ctk.CTkEntry):
            if parent.cget('state') != 'disabled':
                parent.focus_set()
            return 'break'

    def _focus_search(self, event=None):
        if self.exam_view is not None:
            return 'break'
        table = self._active_table()
        return table.focus_search() if table is not None else None

    def _page_shortcut(self, direction):
        if self.exam_view is not None:
            return 'break'
        table = self._active_table()
        if table is not None and table.expanded:
            table.change_page(direction)
            return 'break'
        return None

    def run_background(self, key, work, success, feedback, control=None, message='Procesando…', on_cancel=None,
                       *, runner=None):
        runner = self.jobs if runner is None else runner
        if runner.busy(key):
            return False
        previous_text = control.cget('text') if control is not None else None
        if control is not None:
            control.configure(state='disabled', text=message)
        feedback.configure(text=message, text_color=theme.TEXT_SECONDARY)
        def release():
            if control is not None and control.winfo_exists():
                control.configure(state='normal', text=previous_text)
        def done(value):
            release()
            success(value)
        def failed(error):
            release()
            if on_cancel:
                on_cancel()
            if feedback.winfo_exists():
                feedback.configure(text=f'No se pudo completar: {error}', text_color=theme.ACCENT_RED)
        def cancelled():
            release()
            if on_cancel:
                on_cancel()
            if feedback.winfo_exists():
                feedback.configure(text='Preparación cancelada al cambiar de pantalla.', text_color=theme.TEXT_SECONDARY)
        return runner.submit(key, work, done, failed, cancelled)

    def _poll_jobs(self):
        if self.closed:
            return
        try:
            self.jobs.poll()
            if not self.closed:
                self.answers.poll()
                if self._closing_after_answers and not self._answer_work_in_progress():
                    if self.answers.has_unsaved:
                        self._show_close_error(next(iter(self.answers.errors.values()), "Hay respuestas en espera."))
                    else:
                        self._close_app()
        finally:
            if not self.closed:
                self.jobs_job = self.after(60, self._poll_jobs)

    def report_callback_exception(self, exc_type, value, traceback):
        self.logger.error('Error en callback de interfaz', exc_info=(exc_type, value, traceback))
        view = getattr(self, 'exam_view', None)
        if view is not None:
            try:
                view.cancel_exam()
            except Exception:
                self.logger.exception('No se pudo cerrar la evaluación tras un error')
            finally:
                self.end_exam(view)
        if hasattr(self, 'storage_status'):
            self.storage_status.set('No se pudo completar la acción. Detalles en data/logs/app.log.')

    def refresh_profile_views(self, profile=None):
        self.profile = profile if profile is not None else load_profile()
        for name in ("dashboard", "settings"):
            if name in self.views:
                self.views[name].refresh_profile(self.profile)

    def refresh_dashboard(self):
        if "dashboard" in self.views:
            self.views["dashboard"].on_activated()

    def update_preferences(self, **changes):
        preferences = update_config(**changes)
        self.preferences = preferences
        if "daily_goal_minutes" in changes:
            self.profile = update_profile(daily_goal_minutes=preferences["daily_goal_minutes"])
        if "theme" in changes:
            theme.select_theme(preferences["theme"])
            theme.apply_to_tree(self, ctk)
            self.sidebar.set_active_view(self.active_view)
        if 'reduce_motion' in changes or 'scroll_speed' in changes:
            for view in self.views.values():
                if hasattr(view, 'suspend_interactions'):
                    view.suspend_interactions()
        self.refresh_profile_views(self.profile)

    def speak(self, term):
        self.audio_status.set(f"Preparando pronunciación: {term}")
        self.speech.speak(term, self.preferences["speech_rate"])

    def _poll_audio(self):
        if self.closed:
            return
        # Un lote acotado cede el control a Tk incluso ante muchos eventos TTS.
        # Solo este callback del hilo gráfico modifica StringVar y widgets.
        for _ in range(16):
            try:
                state, text = self.speech.events.get_nowait()
            except queue.Empty:
                break
            if state == "error":
                self.audio_status.set(f"Audio no disponible: {text}")
            else:
                self.audio_status.set(("Reproduciendo: " if state == "playing" else "Pronunciación: ") + text)
        if not self.closed:
            self.audio_job = self.after(150, self._poll_audio)

    def record_answer(self, module, question, answer, correct, event_id, *, timed_out=False):
        self.answers.submit(capture_answer(module, question, answer, correct, event_id, timed_out=timed_out))

    def record_grammar_answer(self, attempt, *, review=False):
        self.answers.submit(capture_grammar_answer(
            event_id=attempt.event_id, session_id=attempt.session_id, exercise=attempt.exercise,
            grade=attempt.grade, captured_at=attempt.captured_at, review=review,
        ))

    def _answers_changed(self, phase, delivered, error):
        if self.answers.errors:
            detail = next(iter(self.answers.errors.values()))
            action = "Se reintentará automáticamente." if self.answers.retry_scheduled else "Revisa el almacenamiento."
            self.storage_status.set(f"Guardado de respuestas pendiente. {action} {detail}")
        elif not self.pending_study:
            self.storage_status.set("")
        learning = self.views.get("learning")
        if learning is not None and phase == "save" and error is None and not self.answers.pending:
            learning.refresh_after_save()
        if phase == "exam" and error is None:
            self.refresh_profile_views()
        if learning is not None and phase == "deliver" and (delivered or error):
            learning.refresh_after_delivery()

    def checkpoint_study(self, session_id, seconds):
        self.pending_study[session_id] = max(seconds, self.pending_study.get(session_id, 0))
        self._try_flush()

    def _try_flush(self):
        try:
            self.flush_pending()
        except (OSError, ValueError, TypeError) as error:
            self.storage_status.set(f"Guardado pendiente. Reintentando: {error}")

    def flush_pending(self):
        profile = None
        for session_id, seconds in list(self.pending_study.items()):
            profile = checkpoint_study(session_id, seconds)
            del self.pending_study[session_id]
        if profile is not None:
            self.refresh_profile_views(profile)
        if not getattr(self, "answers", None) or not self.answers.errors:
            self.storage_status.set("")

    def _retry_pending(self):
        if self.pending_study:
            self._try_flush()
        self.answers.pump(retry=True)
        if not self.closed:
            self.retry_job = self.after(3000, self._retry_pending)

    def finish_exam(self, session_id, module, correct, total, duration_seconds):
        self.flush_pending()
        profile = record_exam(session_id, module, correct, total, duration_seconds)
        self.refresh_profile_views(profile)

    def reset_progress(self):
        if self.answers.pending_exams or self.answers.jobs.busy("export_progress"):
            raise OSError("Espera a que termine el guardado de exámenes o la exportación.")
        for view in self._session_views():
            if hasattr(view, "stats_saved") and view.current_mode != "config":
                view.stats_saved = True
                view.cancel_exam()
        self.flush_pending()
        self.refresh_profile_views(reset_statistics())

    def _window_hidden(self, event):
        if event.widget is self:
            view = self.views.get(self.active_view)
            if view is not None and hasattr(view, "on_deactivated"):
                view.on_deactivated()
            if view is not None and hasattr(view, 'suspend_interactions'):
                view.suspend_interactions()

    def _window_shown(self, event):
        if event.widget is self:
            view = self.views.get(self.active_view)
            if view is not None and hasattr(view, "on_activated"):
                view.on_activated()

    def _close_app(self):
        if self.exam_view is not None and not self.exam_view.request_exit_exam():
            return
        for view in self.views.values():
            if hasattr(view, "on_deactivated"):
                view.on_deactivated()
        try:
            self.flush_pending()
            for view in self._session_views():
                if getattr(view, "current_mode", None) == "results" and not getattr(view, "stats_saved", True):
                    self.finish_exam(view.session_id, view.module, view.exam_score,
                                     len(view.exam_history), view.elapsed_seconds)
                    view.stats_saved = True
        except (OSError, ValueError, TypeError) as error:
            self._show_close_error(error)
            return
        if self.answers.has_unsaved or self._answer_work_in_progress():
            self._closing_after_answers = True
            self.answers.pump(manual=True)
            if not self._answer_work_in_progress():
                self._show_close_error(next(iter(self.answers.errors.values()), "Hay respuestas en espera."))
            return
        self._closing_after_answers = False
        self.closed = True
        self.after_cancel(self.jobs_job)
        self.jobs.close()
        if hasattr(self, "_scroll_router"):
            self._scroll_router.close()
        self.after_cancel(self.audio_job)
        self.after_cancel(self.retry_job)
        self.speech.close()
        self.destroy()

    def _answer_work_in_progress(self):
        return self.answers.busy or self.answers.jobs.busy("export_progress")

    def _show_close_error(self, error):
        self._closing_after_answers = False
        messagebox.showerror("Guardado pendiente", f"No se ha cerrado la aplicación porque hay datos sin guardar.\n{error}\n"
                             "Comprueba el acceso a la carpeta de datos y vuelve a intentar cerrar.", parent=self)
        view = self.views.get(self.active_view)
        if view is not None and hasattr(view, "on_activated"):
            view.on_activated()

    def destroy(self):
        if hasattr(self, "answers"):
            self.answers.close()
        if getattr(self, "brand_image", None) is not None:
            for view in (getattr(self, "sidebar", None), getattr(self, "views", {}).get("dashboard")):
                if view is not None and view.winfo_exists():
                    view.brand_label.configure(image=None)
            self.brand_image = None
        # CTk registra sus monitores de apariencia/DPI con after en esta raíz.
        # Destruir el comando Tcl sin cancelar el temporizador deja callbacks inválidos.
        cancelled = cancel_widget_callbacks(self)
        # También cerrar temporizadores nativos de hijos (por ejemplo botones
        # internos de CTk). Sus comandos se liberan al destruir cada propietario.
        for ident in self.tk.splitlist(self.tk.call('after', 'info')):
            self.tk.call('after', 'cancel', ident)
        super().destroy()
        from customtkinter.windows.widgets.appearance_mode.appearance_mode_tracker import AppearanceModeTracker
        from customtkinter.windows.widgets.scaling.scaling_tracker import ScalingTracker
        AppearanceModeTracker.app_list = [app for app in AppearanceModeTracker.app_list if app is not self]
        # Si el monitor estaba alojado aquí, permitir su arranque en una raíz
        # posterior o transferirlo a una raíz todavía abierta, sin duplicarlo.
        if any(command.endswith('update') for command in cancelled):
            AppearanceModeTracker.update_loop_running = False
            if AppearanceModeTracker.app_list:
                AppearanceModeTracker.update()
                AppearanceModeTracker.update_loop_running = True
        if any(command.endswith('check_dpi_scaling') for command in cancelled):
            ScalingTracker.update_loop_running = False
            if ScalingTracker.window_widgets_dict:
                ScalingTracker.check_dpi_scaling()
                ScalingTracker.update_loop_running = True
