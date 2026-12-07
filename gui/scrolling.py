"""Scroll por píxeles: una ruta de eventos por ventana y sin reconstruir widgets."""
import math
import sys
import time
import tkinter as tk
import weakref
import customtkinter as ctk

SPEEDS = {'Suave': 0.7, 'Normal': 1.0, 'Rápida': 1.5}


class ViewportScrollbar(ctk.CTkScrollbar):
    """Conserva el dibujo CTk, dejando que el mainloop presente los cambios."""
    def _draw(self, no_color_updates=False):
        # CTk 6 fuerza update_idletasks dentro de _draw: procesa geometría y
        # repintados mientras el Canvas todavía está desplazando ventanas hijas.
        # La adaptación es local a este lienzo y solo dura esta llamada. No se
        # cambia la dependencia ni se duplican sus reglas de dibujo/tema/DPI.
        canvas = self._canvas
        previous = canvas.__dict__.get('update_idletasks')
        had_override = 'update_idletasks' in canvas.__dict__
        canvas.update_idletasks = lambda: None
        try:
            return super()._draw(no_color_updates)
        finally:
            if had_override:
                canvas.update_idletasks = previous
            else:
                del canvas.update_idletasks

    def set(self, start_value, end_value):
        values = float(start_value), float(end_value)
        if values != (self._start_value, self._end_value):
            super().set(*values)


def unpack_touchpad(delta):
    raw = int(delta) & 0xffffffff
    x, y = (raw >> 16) & 0xffff, raw & 0xffff
    return (x - 65536 if x >= 32768 else x,
            y - 65536 if y >= 32768 else y)


def wheel_pixels(delta=0, number=None, platform=None, touchpad=False):
    """Conserva fracciones; 120 de Windows equivale a un paso de 48 píxeles."""
    if touchpad:
        x, y = unpack_touchpad(delta)
        return -float(x), -float(y)
    if number in (4, 5):
        return 0.0, -48.0 if number == 4 else 48.0
    platform = platform or sys.platform
    factor = 1.0 if platform == 'darwin' else 48.0 / 120.0
    return 0.0, -float(delta) * factor


class ScrollMotion:
    """Interpolación exponencial independiente del tiempo entre fotogramas."""
    def __init__(self):
        self.position = self.target = 0.0

    def reset(self, position):
        self.position = self.target = max(0.0, float(position))

    def push(self, pixels, limit):
        # Un cambio de dirección cancela el impulso aún pendiente.
        if (self.target - self.position) * pixels < 0:
            self.target = self.position
        self.target = min(max(0.0, self.target + pixels), max(0.0, limit))

    def advance(self, seconds, limit):
        self.target = min(self.target, max(0.0, limit))
        self.position = min(self.position, max(0.0, limit))
        fraction = 1 - math.exp(-max(0.001, min(seconds, 0.08)) / 0.045)
        self.position += (self.target - self.position) * fraction
        settled = abs(self.target - self.position) < 0.12
        if settled:
            self.position = self.target
        return self.position, settled


class ScrollRouter:
    """Los eventos de hijos llegan al toplevel; no se usa bind_all."""
    def __init__(self, root):
        self.root = root
        self.frames = weakref.WeakSet()
        self.bindings = []
        for sequence in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            ident = root.bind(sequence, self._wheel, add='+')
            self.bindings.append((sequence, ident))
        # Tk 9 emite este evento para touchpads. Tk 8 conserva MouseWheel.
        try:
            root.tk.call('bind', str(root), '<TouchpadScroll>')
        except tk.TclError:
            pass
        else:
            ident = root.bind('<TouchpadScroll>', self._touchpad, add='+')
            self.bindings.append(('<TouchpadScroll>', ident))

    def _wheel(self, event):
        return self.dispatch(event)

    def _touchpad(self, event):
        return self.dispatch(event, touchpad=True)

    def dispatch(self, event, touchpad=False):
        x, y = wheel_pixels(getattr(event, 'delta', 0), getattr(event, 'num', None), touchpad=touchpad)
        try:
            hovered = self.root.winfo_containing(event.x_root, event.y_root)
        except (AttributeError, tk.TclError):
            hovered = None
        widget = hovered or event.widget
        horizontal = bool(getattr(event, 'state', 0) & 1) or abs(x) > abs(y)
        amount = (x if abs(x) > abs(y) else y) if horizontal else y
        if not amount:
            return None
        while widget is not None:
            # Los editores conservan su propio scroll y su selección.
            if isinstance(widget, (ctk.CTkTextbox, tk.Text, tk.Listbox, tk.Menu, ctk.CTkScrollbar)):
                return None
            if horizontal and hasattr(widget, 'scroll_horizontal'):
                widget.scroll_horizontal(amount)
                return 'break'
            # El Canvas exterior y la barra son hermanos del frame de contenido.
            # También se debe poder desplazar sobre el espacio vacío del Canvas.
            owner = getattr(widget, '_scroll_frame', None)
            frame = owner() if owner is not None else widget
            if frame in self.frames:
                if not horizontal and frame.winfo_ismapped():
                    frame.scroll_pixels(amount)
                    return 'break'
                return None
            widget = getattr(widget, 'master', None)
        return None

    def close(self):
        for sequence, ident in self.bindings:
            self.root.unbind(sequence, ident)
        self.bindings.clear()
        self.frames.clear()


class SmoothScrollableFrame(ctk.CTkScrollableFrame):
    """Compatible con CTkScrollableFrame; admite rueda y gestos de dos dedos."""
    def __init__(self, master, **kwargs):
        self._native_setup = True
        self._scroll_job = None
        self._motion = ScrollMotion()
        self._last_tick = None
        self._scroll_region_size = None
        super().__init__(master, **kwargs)
        self._native_setup = False
        self.bind('<Configure>', self._update_scroll_region)
        self._parent_canvas._scroll_frame = weakref.ref(self)
        # Sustituir únicamente la barra creada por CTk, con la misma geometría
        # y colores; el Canvas y todos sus controles permanecen intactos.
        previous = self._scrollbar
        options = {name: previous.cget(name) for name in (
            'width', 'height', 'corner_radius', 'border_spacing', 'minimum_pixel_length',
            'bg_color', 'fg_color', 'button_color', 'button_hover_color', 'orientation')}
        previous.destroy()
        self._scrollbar = ViewportScrollbar(self._parent_frame, **options)
        self._parent_canvas.configure(yscrollcommand=self._scrollbar.set)
        self._create_grid()
        root = self.winfo_toplevel()
        if not hasattr(root, '_scroll_router'):
            root._scroll_router = ScrollRouter(root)
        self._router = root._scroll_router
        self._router.frames.add(self)
        self._parent_canvas.configure(yscrollincrement=1)
        self._scrollbar.configure(command=self._manual_scroll)

    def _update_scroll_region(self, event):
        size = event.width, event.height
        if size != self._scroll_region_size:
            self._scroll_region_size = size
            self._parent_canvas.configure(scrollregion=self._parent_canvas.bbox('all'))

    def bind_all(self, sequence=None, func=None, add=None):
        if self._native_setup:
            return None  # Evita registros globales duplicados del constructor CTk.
        return super().bind_all(sequence, func, add)

    def _extent(self):
        region = self._parent_canvas.bbox('all')
        height = max(1, (region[3] - region[1]) if region else 1)
        limit = max(0, height - self._parent_canvas.winfo_height())
        return height, limit

    def scroll_pixels(self, pixels):
        preferences = getattr(self.winfo_toplevel(), 'preferences', {})
        height, limit = self._extent()
        if not limit:
            self.stop_scrolling()
            return
        if self._scroll_job is None:
            current = self._parent_canvas.yview()[0] * height
            # Canvas redondea a píxeles; conservar la fracción entre gestos pequeños.
            if abs(current - self._motion.position) > 1.0:
                self._motion.reset(current)
        pixels *= SPEEDS.get(preferences.get('scroll_speed'), 1.0)
        # Evita acumular varios segundos de desplazamiento después de una ráfaga.
        pixels = max(-480.0, min(480.0, pixels))
        self._motion.push(pixels, limit)
        if preferences.get('reduce_motion', False):
            self._motion.reset(self._motion.target)
            self._parent_canvas.yview_moveto(self._motion.position / height)
            return
        if self._scroll_job is None:
            self._last_tick = time.monotonic()
            self._scroll_job = self.after(8, self._scroll_tick)

    def _scroll_tick(self):
        self._scroll_job = None
        if not self.winfo_exists() or not self.winfo_ismapped():
            return
        now = time.monotonic()
        height, limit = self._extent()
        position, settled = self._motion.advance(now - self._last_tick, limit)
        self._last_tick = now
        # No pedir otro movimiento cuando ambos valores representan el mismo píxel.
        current = self._parent_canvas.yview()[0] * height
        if int(position + 0.5) != round(current):
            self._parent_canvas.yview_moveto(position / height)
        if not settled:
            self._scroll_job = self.after(16, self._scroll_tick)

    def stop_scrolling(self):
        if self._scroll_job is not None:
            self.after_cancel(self._scroll_job)
            self._scroll_job = None
        if hasattr(self, '_parent_canvas'):
            height, _ = self._extent()
            self._motion.reset(self._parent_canvas.yview()[0] * height)

    def scroll_to_top(self):
        self.stop_scrolling()
        self._motion.reset(0)
        self._parent_canvas.yview_moveto(0)

    def _manual_scroll(self, *args):
        self.stop_scrolling()
        self._parent_canvas.yview(*args)
        height, _ = self._extent()
        self._motion.reset(self._parent_canvas.yview()[0] * height)

    def suspend_interactions(self):
        self.stop_scrolling()
        def suspend(widget):
            if hasattr(widget, 'suspend_pending'):
                widget.suspend_pending()
            for child in widget.winfo_children():
                suspend(child)
        for child in self.winfo_children():
            suspend(child)

    def destroy(self):
        self.stop_scrolling()
        if hasattr(self, '_router'):
            self._router.frames.discard(self)
        super().destroy()
