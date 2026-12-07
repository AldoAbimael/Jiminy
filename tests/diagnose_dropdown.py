"""Inspección opcional del menú nativo instalado; sin datos de la aplicación."""
import json
import os
import sys
import tkinter as tk
from tkinter import font
import unittest
import customtkinter as ctk


def visible_native_menu_rect():
    """Tk no refleja el HWND del popup nativo en Menu.winfo_width()."""
    if sys.platform != 'win32':
        return None
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.IsWindowVisible.argtypes = (wintypes.HWND,)
    user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    user32.EnumWindows.argtypes = (callback_type, wintypes.LPARAM)
    rectangles = []
    def visit(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, name, len(name))
        if pid.value == os.getpid() and name.value == '#32768' and user32.IsWindowVisible(hwnd):
            rect = wintypes.RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                rectangles.append((rect.left, rect.top, rect.right, rect.bottom))
        return True
    user32.EnumWindows(callback_type(visit), 0)
    return rectangles[0] if rectangles else None


class NativeMenuProbe(unittest.TestCase):
    def test_native_width(self):
        root = ctk.CTk()
        try:
            root.geometry('800x400')
            control = ctk.CTkOptionMenu(root, values=['Ambos', 'Regulares', 'Irregulares'], width=400)
            control.pack(pady=20)
            root.update()
            native = control._dropdown_menu
            text_font = font.Font(root=root, font=tk.Menu.cget(native, 'font'))
            labels = [native.entrycget(i, 'label') for i in range(3)]
            padding = native.winfo_reqwidth() - max(text_font.measure(v) for v in labels)
            native.configure(min_character_width=0)
            text = 'Irregulares'
            count = max(0, round((control.winfo_width() - padding - text_font.measure(text)) / text_font.measure(' ')))
            native.entryconfigure(2, label=text + ' ' * count)
            for i in range(3):native.entryconfigure(i, hidemargin=True)
            root.update_idletasks()
            def capture():
                print('MENU_NATIVE ' + json.dumps({'control':control.winfo_width(),
                      'menu_requested':native.winfo_reqwidth(), 'menu_actual':native.winfo_width(),
                      'padding':padding, 'spaces':count, 'native_rect':visible_native_menu_rect(),
                      'is_open':native.is_open()}), flush=True)
                native.close()
            root.after(150, capture)
            control._open_dropdown_menu()
            root.after(300, root.quit)
            root.mainloop()
        finally:
            root.destroy()
