"""Transiciones cortas de hover mediante after, sin hilos ni bloqueos de Tk."""
import tkinter
from time import monotonic
import customtkinter as ctk
from gui import theme
from gui.lifecycle import cancel_widget_callbacks


def mix_hex(start, end, amount):
    amount = max(0.0, min(1.0, amount))
    a = [int(str(start).lstrip('#')[i:i+2],16) for i in (0,2,4)]
    b = [int(str(end).lstrip('#')[i:i+2],16) for i in (0,2,4)]
    return '#' + ''.join(f'{round(x+(y-x)*amount):02x}' for x,y in zip(a,b))


class AnimatedButton(ctk.CTkButton):
    """Mantiene los roles semánticos incluso durante una interpolación de color."""
    def __init__(self, *args, **kwargs):
        self._animation_ready = False
        self._animation_job = None
        kwargs['hover'] = False
        super().__init__(*args, **kwargs)
        self._rest_color = super().cget('fg_color')
        self._over_color = super().cget('hover_color')
        self._animation_ready = True

    def cget(self, name):
        if name == 'fg_color' and self._animation_ready:
            return self._rest_color
        return super().cget(name)

    def _stop_animation(self):
        if self._animation_job is not None:
            try:
                self.after_cancel(self._animation_job)
            except tkinter.TclError:
                pass
            self._animation_job = None

    def configure(self, require_redraw=False, **kwargs):
        if self._animation_ready and any(key in kwargs for key in ('fg_color','hover_color','state')):
            self._stop_animation()
            self._rest_color = kwargs.get('fg_color', self._rest_color)
            self._over_color = kwargs.get('hover_color', self._over_color)
            kwargs.setdefault('fg_color', self._rest_color)
        return super().configure(require_redraw=require_redraw, **kwargs)

    def _effective_color(self, value):
        if value == 'transparent':
            value = super().cget('bg_color')
        if isinstance(value, (tuple, list)):
            value = value[1]
        return value

    def _animate(self, target):
        self._stop_animation()
        root = self.winfo_toplevel()
        if getattr(root, 'preferences', {}).get('reduce_motion', False):
            ctk.CTkButton.configure(self, fg_color=target)
            return
        start = self._effective_color(self._fg_color)
        end = self._effective_color(target)
        if not str(start).startswith('#') or not str(end).startswith('#'):
            ctk.CTkButton.configure(self, fg_color=target)
            return
        def step(index=1):
            self._animation_job = None
            if not self.winfo_exists():
                return
            ctk.CTkButton.configure(self, fg_color=target if index == 7 else mix_hex(start,end,index/7))
            if index < 7:
                self._animation_job = self.after(16, lambda: step(index+1))
        step()

    def _on_enter(self, event=None):
        # CTk 6 utiliza _mouse_inside al soltar el botón para ejecutar command.
        # El manejador nativo también debe ejecutarse si personalizamos el hover.
        super()._on_enter(event)
        if self._animation_ready and self.cget('state') != 'disabled':
            self._animate(theme.resolve(self._over_color))

    def _on_leave(self, event=None):
        super()._on_leave(event)
        if self._animation_ready:
            self._animate(theme.resolve(self._rest_color))

    def suspend_pending(self):
        self._stop_animation()
        # Incluye el after(100, _click_animation) heredado de CTkButton.
        cancel_widget_callbacks(self)
        if self._animation_ready:
            self._mouse_inside = False
            self._click_animation_running = False
            ctk.CTkButton.configure(self, fg_color=theme.resolve(self._rest_color))

    def destroy(self):
        self._stop_animation()
        cancel_widget_callbacks(self)
        super().destroy()


class AnimatedExamProgress(ctk.CTkProgressBar):
    """Interpola solo la barra visual entre preguntas ya activadas."""

    _duration = 0.120
    _interval_ms = 16

    def __init__(self, *args, **kwargs):
        self._progress_job = None
        super().__init__(*args, **kwargs)
        tkinter.Misc.bind(self, "<Unmap>", self._on_unmap, add="+")

    def move_to(self, value):
        if self._progress_job is not None and self._progress_target == value:
            return
        self._cancel_progress()
        start = self.get()
        if value == start:
            return
        preferences = getattr(self.winfo_toplevel(), "preferences", {})
        if value < start or preferences.get("reduce_motion", False) or not self.winfo_viewable():
            self.set(value)
            return
        self._progress_start = start
        self._progress_target = value
        self._progress_started_at = monotonic()
        self._progress_job = self.after(self._interval_ms, self._draw_progress_step)

    def _draw_progress_step(self):
        self._progress_job = None
        fraction = (monotonic() - self._progress_started_at) / self._duration
        if fraction >= 1 or not self.winfo_viewable():
            self.set(self._progress_target)
            return
        self.set(self._progress_start + (self._progress_target - self._progress_start) * fraction)
        self._progress_job = self.after(self._interval_ms, self._draw_progress_step)

    def _cancel_progress(self):
        if self._progress_job is not None:
            self.after_cancel(self._progress_job)
            self._progress_job = None

    def _on_unmap(self, _event):
        self.suspend_pending()

    def suspend_pending(self):
        if self._progress_job is not None:
            self._cancel_progress()
            self.set(self._progress_target)

    def destroy(self):
        self._cancel_progress()
        super().destroy()
