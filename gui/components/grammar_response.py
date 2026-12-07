"""Controles locales para leer y contestar ejercicios de Gramática."""

from functools import partial
from tkinter import Misc

import customtkinter as ctk

from core.grammar import AnswerScope, Ordering, Selection
from gui import theme
from gui.lifecycle import cancel_widget_callbacks
from gui.widgets import button, font, label


def keyboard_button(parent, text, action, **kwargs):
    kwargs.setdefault("text_color_disabled", theme.INPUT_PLACEHOLDER)
    control = button(parent, text, action, **kwargs)
    # CTkButton dibuja el texto en una etiqueta y no ofrece takefocus.
    target = control._text_label
    target.configure(takefocus=True)

    def activate(_event):
        control.invoke()
        return "break"

    for key in ("Return", "space"):
        target.bind(f"<KeyPress-{key}>", lambda _event: "break")
        target.bind(f"<KeyRelease-{key}>", activate)
    target.bind("<FocusIn>", lambda _: control.configure(border_width=2, border_color=theme.ACCENT_BLUE))
    target.bind("<FocusOut>", lambda _: control.configure(border_width=0))
    return control


class GrammarTextbox(ctk.CTkTextbox):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, wrap="word", **kwargs)
        # CTk 6 inspecciona las barras cada 200 ms y no cancela ese after.
        # Una barra vertical fija conserva el desplazamiento sin sondeo.
        cancel_widget_callbacks(self)
        self._hide_y_scrollbar = False
        self._create_grid_for_text_and_scrollbars(re_grid_y_scrollbar=True)


class ReadingBox(GrammarTextbox):
    """Texto seleccionable con estilos editoriales y ajuste de línea."""

    def __init__(self, parent, **kwargs):
        super().__init__(parent, font=font(14), padx=14, pady=12,
                         fg_color=theme.BG_INNER, text_color=theme.TEXT_INNER, **kwargs)
        self.apply_theme()
        for tag in ("heading", "example", "translation", "error", "body"):
            self.tag_config(tag, spacing3=5 if tag != "heading" else 10)
        self.configure(state="disabled")

    def apply_theme(self):
        colors = {"heading": theme.ACCENT_TEXT_INNER, "example": theme.TEXT_INNER,
                  "translation": theme.TEXT_INNER_SECONDARY, "error": theme.TABLE_ERROR}
        for tag, color in colors.items():
            self.tag_config(tag, foreground=color)

    def show(self, paragraphs):
        self.configure(state="normal")
        self.delete("1.0", "end")
        for text, tag in paragraphs:
            self.insert("end", text + "\n", (tag,))
        self.yview_moveto(0)
        self.configure(state="disabled")


def _wrap_button(control):
    def wrap(event):
        width = max(50, event.width - 22)
        if int(control._text_label.cget("wraplength")) != width:
            control._text_label.configure(wraplength=width)

    # CTkButton.bind reenvía el evento a la etiqueta y al canvas de dibujo.
    Misc.bind(control, "<Configure>", wrap, add="+")


class SelectionControl(ctk.CTkFrame):
    def __init__(self, parent, response, submit):
        super().__init__(parent, fg_color="transparent", width=1)
        self.buttons = {}
        for option in response.options:
            control = keyboard_button(self, option.text, partial(submit, option.id),
                                      color=theme.BG_OPTION, width=1)
            control.pack(fill="x", pady=(0, 6))
            _wrap_button(control)
            self.buttons[option.id] = control
        self.focus_target = next(iter(self.buttons.values()))._text_label


class WritingControl(ctk.CTkFrame):
    def __init__(self, parent, response, submit):
        super().__init__(parent, fg_color="transparent", width=1)
        fragment = response.scope is AnswerScope.FRAGMENT
        if fragment:
            self.entry = ctk.CTkEntry(self, width=1, height=44, font=font(15))
            self.focus_target = self.entry._entry
        else:
            self.entry = GrammarTextbox(self, width=1, height=92,
                                        font=font(15), padx=10, pady=8, takefocus=True)
            self.focus_target = self.entry._textbox
            self.focus_target.bind("<Tab>", self._focus_submit)
            self.focus_target.bind("<Shift-Tab>", self._focus_previous)
        label(self, "Escribe el fragmento · Enter para responder" if fragment else
              "Escribe la oración completa · Ctrl+Enter para responder",
              color=theme.TEXT_SECONDARY).pack(fill="x", pady=(0, 4))
        self.entry.pack(fill="x", pady=(0, 8))

        def send():
            answer = self.entry.get() if fragment else self.entry.get("1.0", "end-1c")
            if answer.strip():
                submit(answer)
            else:
                self.entry.focus_set()

        modifier = "" if fragment else "Control-"
        self.focus_target.bind(f"<{modifier}KeyPress-Return>", lambda _: "break")

        def send_from_key(_):
            send()
            return "break"

        self.focus_target.bind(f"<{modifier}KeyRelease-Return>", send_from_key)
        self.submit_button = keyboard_button(self, "Responder", send)
        self.submit_button.pack(anchor="w")

    def _focus_submit(self, _):
        self.submit_button._text_label.focus_set()
        return "break"

    def _focus_previous(self, _):
        self.focus_target.tk_focusPrev().focus_set()
        return "break"


class OrderingControl(ctk.CTkFrame):
    def __init__(self, parent, response, submit):
        super().__init__(parent, fg_color="transparent", width=1)
        self.sequence = []
        self.token_buttons = {}
        self.chosen_buttons = {}
        label(self, "Fichas disponibles", bold=True).pack(fill="x")
        source = ctk.CTkFrame(self, fg_color="transparent", width=1, height=1)
        source.pack(fill="x", pady=(3, 10))
        source.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="tokens")
        label(self, "Tu oración · pulsa una ficha para devolverla", bold=True).pack(fill="x")
        chosen = ctk.CTkFrame(self, fg_color="transparent", width=1, height=38)
        chosen.pack(fill="x", pady=(3, 10))
        chosen.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="tokens")
        actions = ctk.CTkFrame(self, fg_color="transparent", width=1)
        actions.pack(fill="x")
        self.clear_button = keyboard_button(actions, "Limpiar", self._clear, color=theme.BG_INNER)
        self.clear_button.pack(side="left", padx=(0, 8))

        def send():
            if len(self.sequence) == len(self.token_buttons):
                submit(tuple(self.sequence))

        self.submit_button = keyboard_button(actions, "Responder", send)
        self.submit_button.pack(side="left")
        for token in response.tokens:
            self.token_buttons[token.id] = keyboard_button(
                source, token.text, partial(self._add, token.id), width=1, color=theme.BG_OPTION,
            )
            self.chosen_buttons[token.id] = keyboard_button(
                chosen, token.text, partial(self._remove, token.id), width=1, color=theme.BG_INNER,
            )
        self.focus_target = next(iter(self.token_buttons.values()))._text_label
        self._render_tokens()

    def _render_tokens(self):
        for controls, keys in (
                (self.token_buttons, [key for key in self.token_buttons if key not in self.sequence]),
                (self.chosen_buttons, self.sequence)):
            for key, control in controls.items():
                if key not in keys:
                    control.grid_forget()
            for index, key in enumerate(keys):
                controls[key].grid(row=index // 4, column=index % 4, sticky="ew", padx=3, pady=3)
        ready = len(self.sequence) == len(self.token_buttons)
        self.submit_button.configure(state="normal" if ready else "disabled",
                                     fg_color=theme.ACCENT_BLUE if ready else theme.BG_INNER)
        self.clear_button.configure(state="normal" if self.sequence else "disabled")

    def _add(self, key):
        if key in self.sequence:
            return
        self.sequence.append(key)
        self._render_tokens()
        target = next((button for token, button in self.token_buttons.items() if token not in self.sequence),
                      self.submit_button)
        target._text_label.focus_set()

    def _remove(self, key):
        if key in self.sequence:
            self.sequence.remove(key)
            self._render_tokens()
            self.token_buttons[key]._text_label.focus_set()

    def _clear(self):
        self.sequence.clear()
        self._render_tokens()
        self.focus_target.focus_set()


def response_control(parent, response, submit):
    if isinstance(response, Selection):
        return SelectionControl(parent, response, submit)
    if isinstance(response, Ordering):
        return OrderingControl(parent, response, submit)
    return WritingControl(parent, response, submit)
