"""CTkOptionMenu con una lista emergente ligera y geometr?a expl?cita.

CTk 6 solo expone el selector cerrado. Los puntos privados de integraci?n
(apertura, etiqueta de foco y selecci?n) quedan concentrados en este adaptador.
La lista usa widgets nativos de Tk; no crea un bot?n por cada opci?n.
"""
import sys
import tkinter as tk
from tkinter import font as tkfont

import customtkinter as ctk


def popup_bounds(owner):
    """?rea de trabajo en las mismas coordenadas que Tk, incluso con DPI."""
    fallback = (owner.winfo_vrootx(), owner.winfo_vrooty(),
                owner.winfo_vrootx() + owner.winfo_vrootwidth(),
                owner.winfo_vrooty() + owner.winfo_vrootheight())
    if sys.platform != 'win32':
        return fallback
    import ctypes
    from ctypes import wintypes
    class MonitorInfo(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('monitor', wintypes.RECT),
                    ('work', wintypes.RECT), ('flags', wintypes.DWORD)]
    api = ctypes.WinDLL('user32', use_last_error=True)
    api.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
    api.MonitorFromWindow.restype = wintypes.HANDLE
    api.GetMonitorInfoW.argtypes = (wintypes.HANDLE, ctypes.POINTER(MonitorInfo))
    api.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    api.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
    root = owner.winfo_toplevel()
    hwnd = root.winfo_id()
    info, client, origin = MonitorInfo(), wintypes.RECT(), wintypes.POINT(0, 0)
    info.size = ctypes.sizeof(info)
    if not (api.GetMonitorInfoW(api.MonitorFromWindow(hwnd, 2), ctypes.byref(info))
            and api.GetClientRect(hwnd, ctypes.byref(client))
            and api.ClientToScreen(hwnd, ctypes.byref(origin))):
        return fallback
    scale_x = max(1, client.right) / max(1, root.winfo_width())
    scale_y = max(1, client.bottom) / max(1, root.winfo_height())
    return (round(root.winfo_rootx() + (info.work.left - origin.x) / scale_x),
            round(root.winfo_rooty() + (info.work.top - origin.y) / scale_y),
            round(root.winfo_rootx() + (info.work.right - origin.x) / scale_x),
            round(root.winfo_rooty() + (info.work.bottom - origin.y) / scale_y))


class WidthMatchedOptionMenu(ctk.CTkOptionMenu):
    def __init__(self, *args, **kwargs):
        self._popup = self._listbox = self._focus_job = None
        self._root_binding = self._previous_grab = None
        super().__init__(*args, **kwargs)
        self._text_label.configure(takefocus=True)
        for key in ('<Down>', '<Up>', '<space>', '<Return>'):
            self.bind(key, self._keyboard_open, add='+')
        for event in ('<Unmap>', '<Configure>'):
            self.bind(event, lambda event: self.suspend_pending(), add='+')

    def configure(self, require_redraw=False, **kwargs):
        if self._popup is not None:
            self.suspend_pending()
        super().configure(require_redraw=require_redraw, **kwargs)

    def _open_dropdown_menu(self):
        if self._popup is not None:
            self.suspend_pending()
            return
        values = self.cget('values')
        if self.cget('state') == 'disabled' or not values or not self.winfo_ismapped():
            return
        try:
            self._create_popup(values)
        except Exception:
            self.suspend_pending()
            raise

    def _clicked(self, event=None):
        # El clic pertenece al selector. Los bindings de clase/globales de Tk
        # no deben devolver el foco al control tras abrir la lista.
        self._open_dropdown_menu()
        return 'break'

    def _create_popup(self, values):
        popup = self._popup = tk.Toplevel(self)
        popup.withdraw()
        popup.overrideredirect(True)
        popup.transient(self.winfo_toplevel())
        background = self._apply_appearance_mode(self.cget('dropdown_fg_color'))
        foreground = self._apply_appearance_mode(self.cget('dropdown_text_color'))
        hover = self._apply_appearance_mode(self.cget('dropdown_hover_color'))
        popup.configure(bg=background, borderwidth=1, relief='solid')
        self._popup_font = tkfont.Font(root=self, font=self._apply_font_scaling(self.cget('dropdown_font')))
        left, top, right, bottom = popup_bounds(self)
        margin, bar_width = 8, max(12, round(self._apply_widget_scaling(12)))
        visible = min(len(values), 10)
        natural = max(self._popup_font.measure(value) for value in values) + 20
        vertical = len(values) > visible
        width = min(max(self.winfo_width(), natural + (bar_width if vertical else 0)), right - left - 2*margin)
        horizontal = natural > width - (bar_width if vertical else 0)
        height = min(visible * (self._popup_font.metrics('linespace') + 2) + 12
                     + (bar_width if horizontal else 0), bottom - top - 2*margin)
        x = max(left + margin, min(self.winfo_rootx(), right - width - margin))
        y = self.winfo_rooty() + self.winfo_height()
        if y + height > bottom - margin:
            y = self.winfo_rooty() - height
        y = max(top + margin, min(y, bottom - height - margin))
        popup.geometry(f'{width}x{height}+{x}+{y}')  # + admite coordenadas absolutas negativas.
        popup.grid_rowconfigure(0, weight=1)
        popup.grid_columnconfigure(0, weight=1)
        box = self._listbox = tk.Listbox(popup, font=self._popup_font, bg=background, fg=foreground,
            selectbackground=hover, selectforeground=foreground, selectmode='browse',
            exportselection=False, activestyle='none', bd=0, highlightthickness=0)
        box.grid(row=0, column=0, sticky='nsew', padx=8, pady=4)
        box.insert('end', *values)
        index = values.index(self.get()) if self.get() in values else 0
        box.selection_set(index); box.activate(index); box.see(index)
        if vertical:
            scrollbar = tk.Scrollbar(popup, orient='vertical', width=bar_width, command=box.yview)
            scrollbar.grid(row=0, column=1, sticky='ns')
            box.configure(yscrollcommand=scrollbar.set)
        if horizontal:
            scrollbar = tk.Scrollbar(popup, orient='horizontal', width=bar_width, command=box.xview)
            scrollbar.grid(row=1, column=0, columnspan=2, sticky='ew')
            box.configure(xscrollcommand=scrollbar.set)
        box.bind('<ButtonRelease-1>', self._mouse_select)
        popup.bind('<ButtonPress-1>', self._outside_click, add='+')
        popup.bind('<Escape>', self._dismiss)
        popup.bind('<Return>', self._accept_key)
        box.bind('<Down>', lambda event:self._move_key(1))
        box.bind('<Up>', lambda event:self._move_key(-1))
        popup.bind('<Tab>', self._tab_key)
        popup.bind('<Shift-Tab>', self._tab_key)
        popup.bind('<FocusOut>', self._focus_left, add='+')
        popup.protocol('WM_DELETE_WINDOW', self.suspend_pending)
        root = self.winfo_toplevel()
        self._root_geometry = (root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height())
        self._root_binding = root.bind('<Configure>', self._root_changed, add='+')
        self._previous_grab = self.grab_current()
        popup.deiconify()
        # En Windows, asignar el foco no garantiza el orden de ventanas.
        # Elevar antes del foco evita clics detrás y conserva el teclado en la lista.
        popup.lift(self.winfo_toplevel())
        popup.grab_set()
        box.focus_force()

    def _root_changed(self, event):
        root = self.winfo_toplevel()
        geometry = (root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height())
        if event.widget is root and geometry != self._root_geometry:
            self.suspend_pending()

    def _outside_click(self, event):
        popup = self._popup
        if popup is not None and not (popup.winfo_rootx() <= event.x_root < popup.winfo_rootx() + popup.winfo_width()
                and popup.winfo_rooty() <= event.y_root < popup.winfo_rooty() + popup.winfo_height()):
            return self._dismiss()

    def _keyboard_open(self, event=None):
        self._open_dropdown_menu()
        return 'break'

    def _move_key(self, direction):
        box = self._listbox
        if box is not None:
            index = (int(box.index('active')) + direction) % box.size()
            box.selection_clear(0, 'end'); box.selection_set(index); box.activate(index); box.see(index)
        return 'break'

    def _mouse_select(self, event):
        if self._listbox is not None:
            index = self._listbox.nearest(event.y)
            self._listbox.selection_clear(0, 'end'); self._listbox.selection_set(index)
            return self._accept_key()

    def _accept_key(self, event=None):
        box = self._listbox
        selected = box.curselection() if box is not None else ()
        if selected:
            value = box.get(selected[0])
            self.suspend_pending()
            self.focus_set()
            self._dropdown_callback(value)
        return 'break'

    def _dismiss(self, event=None):
        self.suspend_pending()
        self.focus_set()
        return 'break'

    def _tab_key(self, event=None):
        self.suspend_pending()
        target = (self._text_label.tk_focusPrev() if event is not None and event.state & 1
                  else self._text_label.tk_focusNext())
        target.focus_set()
        return 'break'

    def _focus_left(self, event=None):
        if (self._popup is not None and self._focus_job is None
                and (event is None or str(event.widget).startswith(str(self._popup)))):
            self._focus_job = self.after_idle(self._check_focus)

    def _check_focus(self):
        self._focus_job = None
        focus = self.focus_get()
        if self._popup is not None and focus is not self._popup and (focus is None or not str(focus).startswith(str(self._popup) + '.')):
            self.suspend_pending()

    def suspend_pending(self):
        if self._focus_job is not None:
            self.after_cancel(self._focus_job)
            self._focus_job = None
        if self._root_binding is not None:
            self.winfo_toplevel().unbind('<Configure>', self._root_binding)
            self._root_binding = None
        popup, self._popup = self._popup, None
        self._listbox = None
        if popup is not None:
            owned_grab = self.grab_current() is popup
            if owned_grab:
                popup.grab_release()
            # Devolver el foco mientras la ventana enfocada todavía existe.
            # En Windows/Tk 9 destruirla primero deja sin foco lógico a la app;
            # un focus_set posterior puede no recuperarlo hasta reactivarla.
            focus = self.focus_get()
            if focus is popup or (focus is not None and str(focus).startswith(str(popup) + '.')):
                self.focus_set()
            popup.destroy()
            if owned_grab and self._previous_grab is not None and self._previous_grab.winfo_exists():
                self._previous_grab.grab_set()
        self._previous_grab = None
        self._close_on_next_click = False

    def destroy(self):
        self.suspend_pending()
        super().destroy()
