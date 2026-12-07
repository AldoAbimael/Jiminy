"""Paginación y bloques visuales para la lectura de Gramática."""

from math import ceil
import tkinter as tk
from tkinter.font import Font

import customtkinter as ctk

from core.grammar import CommonError
from core.grammar_presentation import Bilingual, Diagram, EducationTable, Paragraph, SentenceComparison, Structure
from gui import theme
from gui.animations import mix_hex
from gui.components.common import ContextLabel, text_color
from gui.components.grammar_response import keyboard_button
from gui.widgets import label


TOPICS_PER_PAGE = 10
_SEMANTIC = {
    "Dark Navy": ("#93C5FD", "#6EE7B7", "#FCD34D", "#C4B5FD"),
    "Tema Morado": ("#101E53", "#072D20", "#3C2100", "#30104D"),
    "Tema Oscuro Alternativo": ("#09285D", "#06432B", "#4D2800", "#3E175D"),
}
_SEMANTIC_ROLES = ("subject", "verb", "auxiliary", "complement")
_ERROR = {"Dark Navy": "#FCA5A5", "Tema Morado": "#4D0922", "Tema Oscuro Alternativo": "#790F28"}


def page_count(size, per_page=1):
    return max(1, ceil(size / per_page))


def reading_label(parent, text, size=16, bold=False, *, color=None, **kwargs):
    return ContextLabel(parent, text=text, font=(theme.FONT_FAMILY, size, "bold" if bold else "normal"),
                        anchor="w", justify="left", text_color=text_color(parent, color), **kwargs)


class BookPager(ctk.CTkFrame):
    def __init__(self, parent, change_page):
        super().__init__(parent, fg_color=theme.BG_MAIN, corner_radius=0, width=1)
        self.grid_columnconfigure((0, 2), weight=1, uniform="book_arrows")
        self.previous = keyboard_button(self, "← Anterior", lambda: change_page(-1), width=1,
                                        text_color_disabled=theme.TEXT_CARD_SECONDARY)
        self.next = keyboard_button(self, "Siguiente →", lambda: change_page(1), width=1,
                                    text_color_disabled=theme.TEXT_CARD_SECONDARY)
        self.caption = label(self, "", 14, True, color=theme.TEXT_PRIMARY, anchor="center")
        self._margin = None
        self.previous.grid(row=0, column=0, sticky="w")
        self.caption.grid(row=0, column=1, padx=8)
        self.next.grid(row=0, column=2, sticky="e")

    def show_page(self, index, total, margin):
        self.caption.configure(text=f"Página {index + 1} de {total}")
        for control, enabled in ((self.previous, index > 0), (self.next, index + 1 < total)):
            state = "normal" if enabled else "disabled"
            if control.cget("state") != state:
                control.configure(state=state, fg_color=theme.ACCENT_BLUE if enabled else theme.BG_CARD)
                control._text_label.configure(takefocus=enabled)
        if margin != self._margin or not self.winfo_manager():
            self.grid(row=2, column=0, columnspan=2, sticky="ew", padx=margin, pady=(8, 12))
            self._margin = margin


def _type(size, scale, bold=False):
    return (theme.FONT_FAMILY, -max(1, round(size * scale)), "bold" if bold else "normal")


class ModeCard(tk.Frame):
    """Opción de navegación con un único destino para toda su superficie."""

    def __init__(self, parent, scale, title, description, symbol, role, action):
        super().__init__(parent, takefocus=True, highlightthickness=2, borderwidth=0)
        self._action = action
        self._role = role
        self._scale = scale
        self._hover = self._pressed = self._focused = False
        self.grid_columnconfigure(1, weight=1)
        self.icon = tk.Label(self, text=symbol, takefocus=False)
        self.title = tk.Label(self, text=title, anchor="w", takefocus=False)
        self.description = tk.Label(self, text=description, anchor="w", justify="left", takefocus=False)
        self.arrow = tk.Label(self, text="›", takefocus=False)
        self.parts = (self.icon, self.title, self.description, self.arrow)
        for widget in (self, *self.parts):
            widget.bind("<Enter>", self._pointer)
            widget.bind("<Leave>", self._pointer)
            widget.bind("<ButtonPress-1>", self._press)
            widget.bind("<ButtonRelease-1>", self._release)
        for key in ("Return", "space"):
            self.bind(f"<KeyPress-{key}>", self._press)
            self.bind(f"<KeyRelease-{key}>", self._release)
        self.bind("<FocusIn>", lambda _: self._focus(True))
        self.bind("<FocusOut>", lambda _: self._focus(False))
        self.bind("<Configure>", lambda event: self._wrap(event.width))
        self.set_scale(scale)
        self.apply_theme()

    def invoke(self):
        self._action()

    def _contains(self, event):
        x, y = event.x_root - self.winfo_rootx(), event.y_root - self.winfo_rooty()
        return 0 <= x < self.winfo_width() and 0 <= y < self.winfo_height()

    def _pointer(self, event):
        hover = self._contains(event)
        if hover != self._hover:
            self._hover = hover
            self.apply_theme()

    def _focus(self, focused):
        self._focused = focused
        if not focused:
            self._pressed = False
        self.apply_theme()

    def _press(self, _event):
        self.focus_set()
        self._pressed = True
        self.apply_theme()
        return "break"

    def _release(self, event):
        activate = self._pressed and (event.type == tk.EventType.KeyRelease or self._contains(event))
        self._pressed = False
        self.apply_theme()
        if activate:
            self.invoke()
        return "break"

    def _wrap(self, width):
        self.description.configure(wraplength=max(100, width - round(146 * self._scale)))

    def set_scale(self, scale):
        self._scale = scale
        px = lambda value: round(value * scale)
        self.grid_rowconfigure((0, 1), weight=1, minsize=px(60))
        self.icon.grid(row=0, column=0, rowspan=2, padx=(px(19), px(17)), ipadx=px(11), ipady=px(8))
        self.title.grid(row=0, column=1, sticky="sew", pady=(px(12), 0))
        self.description.grid(row=1, column=1, sticky="new", pady=(px(4), px(12)))
        self.arrow.grid(row=0, column=2, rowspan=2, padx=(px(10), px(19)))
        for widget, size in zip(self.parts, (24, 24, 17, 26)):
            widget.configure(font=_type(size, scale, widget is not self.description))
        self._wrap(self.winfo_width())

    def apply_theme(self):
        surface = theme.BG_INNER if self._pressed else theme.BG_CARD_HOVER if self._hover else theme.BG_CARD
        primary = theme.TEXT_INNER if self._pressed else theme.TEXT_CARD
        secondary = theme.TEXT_INNER_SECONDARY if self._pressed else theme.TEXT_CARD_SECONDARY
        accent = _SEMANTIC[theme.CURRENT_THEME][_SEMANTIC_ROLES.index(self._role)]
        self.configure(bg=surface, highlightbackground=theme.BORDER_COLOR,
                       highlightcolor=accent if self._focused else theme.BORDER_COLOR)
        self.icon.configure(bg=theme.BG_INNER, fg=accent)
        self.title.configure(bg=surface, fg=primary)
        self.description.configure(bg=surface, fg=secondary)
        self.arrow.configure(bg=surface, fg=primary)


class WelcomeContent(tk.Canvas):
    """Una sola superficie de texto para la bienvenida desplazable."""

    def __init__(self, parent, scale, width, topics, totals):
        super().__init__(parent, width=1, height=1, borderwidth=0, highlightthickness=0)
        self._scale, self._layout_width = scale, width
        self._topics, self._totals = topics, totals
        self._layout_key = None
        self.bind("<Configure>", self._on_layout)
        self.apply_theme()

    def _on_layout(self, event):
        if event.width > 1:
            self._layout_width = event.width
            self._draw()

    def set_scale(self, scale):
        self._scale = scale
        self._draw()

    def apply_theme(self):
        self.configure(bg=theme.BG_MAIN)
        self._draw()

    def _draw(self):
        scale = self._scale
        width = self._layout_width
        key = width, scale, theme.CURRENT_THEME
        if key == self._layout_key:
            return
        self._layout_key = key
        self.delete("all")

        def px(value):
            return round(value * scale)

        def text(x, y, words, size, room, *, bold=False, color=theme.TEXT_PRIMARY, tags=(), anchor="nw"):
            item = self.create_text(x, y, text=words, font=_type(size, scale, bold), width=max(px(65), room),
                                    fill=color, tags=tags, anchor=anchor)
            return self.bbox(item)[3]

        def background(x, top, right, bottom, color):
            self.tag_lower(self.create_rectangle(x, top, right, bottom, fill=color, width=0))

        pad = px(16)
        inner = max(px(250), width - pad * 2)
        left = pad
        right = left + inner
        words_room = inner - pad * 2
        y = text(left + pad, px(15), "Bienvenido a Gramática", 33, words_room,
                 bold=True, color=theme.HEADER_TEXT)
        y = text(left + pad, y + px(7), "Comprende el inglés más allá de memorizar palabras.", 17, words_room,
                 color=theme.HEADER_TEXT) + px(15)
        background(left, 0, right, y, theme.BG_HEADER)

        y = text(left, y + px(20), "Construye las bases de tu inglés", 25, inner, bold=True)
        for paragraph in (
            "La gramática explica cómo combinamos las palabras para expresar una idea. Aquí aprenderás a "
            "armar oraciones, situar acciones en el tiempo y formular preguntas en inglés.",
            "Cada tema avanza paso a paso con explicaciones en español, estructuras visuales, "
            "ejemplos traducidos y correcciones de errores frecuentes.",
        ):
            y = text(left, y + px(9), paragraph, 17, inner)

        y = text(left, y + px(17), "Qué aprenderás", 21, inner, bold=True) + px(9)
        columns = 2 if inner >= px(540) else 1
        gap = px(8)
        tile_width = (inner - gap * (columns - 1)) / columns
        for start in range(0, len(self._topics), columns):
            top = y
            cells = []
            for column, (title, detail) in enumerate(self._topics[start:start + columns]):
                x = left + column * (tile_width + gap)
                room = tile_width - pad * 2
                label_end = text(x + pad, top + px(10), title, 17, room, bold=True,
                                 color=theme.TEXT_INNER, tags=("topic-title",))
                bottom = text(x + pad, label_end + px(3), detail, 15, room,
                              color=theme.TEXT_INNER_SECONDARY) + px(10)
                cells.append((x, bottom))
            y = max(bottom for _, bottom in cells)
            for x, _ in cells:
                background(x, top, x + tile_width, y, theme.BG_INNER)
            y += gap

        top = y + px(8)
        y = text(left + pad, top + px(11), "Aprender → Practicar → Evaluar → Reforzar", 19, words_room,
                 bold=True, color=theme.TEXT_INNER)
        y = text(left + pad, y + px(6), "Las prácticas ofrecen pistas opcionales y explican tus respuestas. En las "
                 "evaluaciones respondes sin ayudas. Mi aprendizaje usa tus respuestas independientes para "
                 "recomendarte qué conceptos repasar.", 16, words_room, color=theme.TEXT_INNER_SECONDARY) + px(11)
        background(left, top, right, y, theme.BG_INNER)

        top = y + px(10)
        tile_width = (inner - 2 * gap) / 3
        for column, (label_text, total) in enumerate(self._totals):
            x = left + column * (tile_width + gap)
            center = x + tile_width / 2
            y = text(center, top + px(6), str(total), 27, tile_width, bold=True, color=theme.TEXT_INNER,
                     tags=("total",), anchor="n")
            y = text(center, y + px(2), label_text, 14, tile_width, color=theme.TEXT_INNER_SECONDARY,
                     tags=("total",), anchor="n") + px(8)
            background(x, top, x + tile_width, y, theme.BG_INNER)
        self.configure(height=y)


class ReadingFrame(tk.Frame):
    """Bloques sin canvases internos, escalados con la misma unidad que la vista."""

    def __init__(self, parent, scale, *, inner=False, initial_width=0):
        self._surface_role = "BG_INNER" if inner else "BG_MAIN"
        self._text_role = "TEXT_INNER" if inner else "TEXT_PRIMARY"
        self.surface = getattr(theme, self._surface_role)
        super().__init__(parent, bg=self.surface, borderwidth=0, highlightthickness=0)
        self._scale = scale
        self._children = []
        self._text_labels = []
        self._wrap = self._text_width(initial_width) if initial_width > 1 else None
        self.bind("<Configure>", self._width_changed)

    def _px(self, value):
        return round(value * self._scale)

    def _padded(self, control, pady):
        control.pack(fill="x", padx=self._px(16), pady=tuple(self._px(value) for value in pady))

    def block(self, control, pady=(0, 12)):
        self._padded(control, pady)
        self._children.append((control, pady, None))

    def text(self, text, size=16, bold=False, *, role=None, pady=(0, 8)):
        role = role or self._text_role
        control = tk.Label(self, text=text, bg=self.surface, fg=getattr(theme, role),
                           font=_type(size, self._scale, bold), anchor="w", justify="left",
                           width=1, wraplength=self._wrap or self._px(480), borderwidth=0)
        self._padded(control, pady)
        self._text_labels.append(control)
        self._children.append((control, pady, (size, bold, role)))
        return control

    def _width_changed(self, event):
        self._wrap_labels(event.width)

    def _text_width(self, width):
        return max(60, width - 2 * self._px(16))

    def _wrap_labels(self, width):
        wrap = self._text_width(width)
        if self._wrap == wrap:
            return
        self._wrap = wrap
        for control in self._text_labels:
            control.configure(wraplength=wrap)

    def set_scale(self, scale):
        self._scale = scale
        for control, pady, style in self._children:
            self._padded(control, pady)
            if style is None:
                control.set_scale(scale)
            else:
                size, bold, _ = style
                control.configure(font=_type(size, scale, bold))
        self._wrap_labels(self.winfo_width())

    def apply_theme(self):
        self.surface = getattr(theme, self._surface_role)
        self.configure(bg=self.surface)
        for control, _, style in self._children:
            if style is not None:
                control.configure(bg=self.surface, fg=getattr(theme, style[2]))


class SegmentBand(tk.Frame):
    """Dispone las fichas en filas reales para evitar superficies superpuestas."""

    def __init__(self, parent, scale, segments, *, formula=False):
        super().__init__(parent, bg=theme.BG_INNER, borderwidth=0)
        self._scale = scale
        self._formula = formula
        self._size = 17 if formula else 20
        self._source = []
        self._parts = []
        self._rows = []
        self._layout_key = None
        self._measures = self._measure_font = None
        for index, segment in enumerate(segments):
            if formula and index:
                self._source.append(("+", "punctuation", False))
            role = segment.role
            text = segment.text.strip() if formula else segment.text
            self._source.append((text, role, formula and role != "punctuation"))
        self.bind("<Configure>", self._arrange)

    def _arrange(self, event):
        self._layout(event.width)

    def set_scale(self, scale):
        self._scale = scale
        self._layout(self.winfo_width())

    def _layout(self, width):
        scale = self._scale
        gap = round(6 * scale) if self._formula else 0
        if self._measure_font != scale:
            measure = Font(root=self, font=_type(self._size, scale, True)).measure
            self._measures = tuple(measure(text) for text, _, _ in self._source)
            self._measure_font = scale
        width = max(65, width)
        groups = [[]]
        used = 0
        for index, (text, role, chip) in enumerate(self._source):
            padding = round((6 if chip else 0) * scale)
            room = min(width, self._measures[index] + 2 * padding + gap + 2)
            following = self._measures[index + 1] + 2 * round(6 * scale) + gap if (
                self._formula and text == "+" and index + 1 < len(self._source)
            ) else 0
            if used and used + room + following > width:
                groups.append([])
                used = 0
            groups[-1].append((text, role, chip, padding, room))
            used += room
        key = tuple(tuple(group) for group in groups), scale
        if self._layout_key == key:
            return
        self._layout_key = key
        for row in self._rows:
            row.destroy()
        self._rows.clear()
        self._parts.clear()
        for group in groups:
            row = tk.Frame(self, bg=theme.BG_INNER, borderwidth=0)
            row.pack(anchor="w")
            self._rows.append(row)
            for text, role, chip, padding, room in group:
                control = tk.Label(row, text=text, font=_type(self._size, scale, True),
                                   anchor="w", justify="left", bd=0, padx=padding,
                                   pady=round(3 * scale) if chip else 0, wraplength=max(25, room - 2 * padding - gap))
                control.pack(side="left", padx=(0, min(gap, max(0, width - room))), pady=1)
                self._parts.append((control, role, chip, room))
        self.apply_theme()

    def apply_theme(self):
        palette = dict(zip(_SEMANTIC_ROLES, _SEMANTIC[theme.CURRENT_THEME]))
        palette["target"] = palette["auxiliary"]
        surface = theme.BG_INNER
        chip_surface = mix_hex(surface, theme.TEXT_CARD, .23) if theme.CURRENT_THEME == "Tema Morado" else surface
        self.configure(bg=surface)
        for row in self._rows:
            row.configure(bg=surface)
        for control, role, chip, _ in self._parts:
            color = palette.get(role, theme.TEXT_INNER)
            control.configure(fg=color, bg=mix_hex(chip_surface, color, .13) if chip else surface)


class ComparisonGrid(tk.Frame):
    """Tabla educativa estática con ajuste de línea dentro de cada columna."""

    def __init__(self, parent, scale, table):
        super().__init__(parent, bg=theme.BORDER_COLOR, borderwidth=0)
        self._scale = scale
        self._columns = len(table.headers)
        self._cells = []
        self._cell_geometry = None
        self.grid_columnconfigure(tuple(range(self._columns)), weight=1, uniform="book_columns")
        for row, values in enumerate((table.headers, *table.rows)):
            for col, value in enumerate(values):
                cell = tk.Label(self, text=value, anchor="w", justify="left", width=1, wraplength=90, bd=0)
                cell.grid(row=row, column=col, sticky="nsew", padx=(0, 1), pady=(0, 1))
                self._cells.append((cell, row))
        self.apply_theme()
        self.bind("<Configure>", self._wrap_cells)

    def _wrap_cells(self, event):
        self._layout_cells(event.width)

    def set_scale(self, scale):
        self._scale = scale
        self._layout_cells(self.winfo_width())

    def _layout_cells(self, width):
        scale = self._scale
        padding = round(9 * scale)
        wrap = max(35, width // self._columns - 2 * padding - 2)
        if self._cell_geometry == (wrap, scale):
            return
        self._cell_geometry = (wrap, scale)
        for cell, row in self._cells:
            cell.configure(wraplength=wrap, padx=padding, pady=round(5 * scale), font=_type(15, scale, row == 0))

    def apply_theme(self):
        self.configure(bg=theme.BORDER_COLOR)
        for cell, row in self._cells:
            surface = theme.BG_INNER if row == 0 else (theme.TABLE_ROW_ODD if row % 2 else theme.TABLE_ROW_EVEN)
            cell.configure(bg=surface, fg=theme.TEXT_INNER)


class SceneDrawing(tk.Canvas):
    """Figuras originales sin ventanas embebidas ni imágenes externas."""

    def __init__(self, parent, scale, kind, scene):
        super().__init__(parent, width=1, height=round(124 * scale), highlightthickness=0, borderwidth=0)
        self.kind, self.scene = kind, scene
        self.bind("<Configure>", lambda _: self._draw())
        self.apply_theme()

    def set_scale(self, scale):
        self.configure(height=round(124 * scale))

    def apply_theme(self):
        self.configure(bg=theme.BG_INNER)
        self._draw()

    def _draw(self):
        width, height = self.winfo_width(), self.winfo_height()
        if min(width, height) <= 1:
            return
        self.delete("all")
        scale = min(width / 156, height / 120)
        dx, dy = (width - 156 * scale) / 2, (height - 120 * scale) / 2

        def points(coords):
            return tuple(value * scale + (dy if index % 2 else dx) for index, value in enumerate(coords))

        outline, positive, accent, _ = _SEMANTIC[theme.CURRENT_THEME]
        surface = theme.BG_INNER
        box = mix_hex(surface, theme.TEXT_INNER, .16)

        def rect(x, y, w, h, fill=box, edge=theme.TEXT_INNER):
            self.create_rectangle(*points((x, y, x + w, y + h)), fill=fill, outline=edge, width=max(1, 2 * scale))

        def dot(x, y, radius=12, fill=outline, edge=None, dash=()):
            self.create_oval(*points((x - radius, y - radius, x + radius, y + radius)),
                             fill=fill, outline=edge or fill, dash=dash, width=max(1, 2 * scale))

        if self.kind == "space":
            scene = self.scene
            x, y, w, h = (35, 43, 68, 41)
            positions = {"in": (69, 63), "on": (69, 31), "under": (69, 101),
                         "above": (69, 18), "behind": (99, 47), "front": (66, 76),
                         "beside": (117, 63), "near": (137, 80), "at": (112, 76), "between": (78, 64)}
            if scene == "between":
                rect(14, 43, 44, 41)
                rect(99, 43, 44, 41)
            else:
                if scene == "behind":
                    dot(*positions[scene])
                rect(x, y, w, h)
            if scene == "behind":
                dot(*positions[scene], fill="", edge=outline, dash=(3, 3))
            else:
                dot(*positions[scene])
        elif self.kind == "time":
            if self.scene == "period":
                self.create_line(*points((17, 62, 139, 62)), fill=theme.TEXT_INNER, width=2 * scale)
                rect(37, 51, 82, 22, fill=accent, edge=accent)
                for x in (22, 42, 62, 82, 102, 122):
                    dot(x, 62, radius=3, fill=theme.BG_INNER if 37 < x < 119 else theme.TEXT_INNER)
            elif self.scene == "date":
                rect(35, 27, 86, 69)
                rect(35, 27, 86, 13, fill=outline, edge=outline)
                for y in (53, 68, 83):
                    for x in (54, 78, 102):
                        rect(x - 5, y - 4, 10, 8, fill=accent if (x, y) == (78, 68) else surface,
                             edge=accent if (x, y) == (78, 68) else surface)
            else:
                dot(78, 60, radius=37, fill=box, edge=theme.TEXT_INNER)
                for x, y in ((78, 30), (108, 60), (78, 90), (48, 60)):
                    dot(x, y, radius=2, fill=theme.TEXT_INNER)
                self.create_line(*points((78, 36, 78, 60, 98, 60)), fill=accent, width=3 * scale)
        else:
            indices = {"some": {0, 3}, "any": {2}, "no": set(), "every": {0, 1, 2, 3}}
            for index in range(4):
                active = index in indices[self.scene]
                dot(45 + index % 2 * 66, 39 + index // 2 * 42, radius=14,
                    fill=positive if active else surface, edge=positive if active else theme.TEXT_INNER)


class DiagramGrid(tk.Frame):
    def __init__(self, parent, scale, diagram):
        super().__init__(parent, bg=theme.BG_MAIN, borderwidth=0)
        self._scale = scale
        self._columns = 0
        self._tiles = []
        for item in diagram.panels:
            tile = ReadingFrame(self, scale, inner=True)
            tile.text(item.label, 18, True, pady=(10, 2)).configure(anchor="center")
            tile.block(SceneDrawing(tile, scale, diagram.kind, item.scene), (0, 4))
            tile.text(item.detail, 15, role="TEXT_INNER_SECONDARY", pady=(0, 12))
            self._tiles.append(tile)
        self.bind("<Configure>", lambda event: self._arrange(event.width))

    def _arrange(self, width):
        count = min(len(self._tiles), max(1, int(width / (158 * self._scale))))
        if count == self._columns:
            return
        for column in range(len(self._tiles)):
            self.grid_columnconfigure(column, weight=int(column < count), uniform="diagram" if column < count else "")
        gap = round(8 * self._scale)
        for index, tile in enumerate(self._tiles):
            tile.grid(row=index // count, column=index % count, sticky="nsew", padx=(0, gap), pady=(0, gap))
        self._columns = count

    def set_scale(self, scale):
        self._scale = scale
        self._columns = 0
        for tile in self._tiles:
            tile.set_scale(scale)
        self._arrange(self.winfo_width())

    def apply_theme(self):
        self.configure(bg=theme.BG_MAIN)


class ReadingPage(ReadingFrame):
    def __init__(self, parent, scale, page, *, initial_width=0):
        super().__init__(parent, scale, initial_width=initial_width)
        self.page = page
        self._errors = []
        if page.lesson_title:
            self.text(page.lesson_title, 14, role="TEXT_SECONDARY", pady=(0, 2))
        self.text(page.title, 24, True, pady=(0, 13))
        for block in page.blocks:
            if isinstance(block, Paragraph):
                self._paragraph(block)
            elif isinstance(block, Bilingual):
                self._example(block)
            elif isinstance(block, Structure):
                self._structure(block)
            elif isinstance(block, EducationTable):
                self._table(block)
            elif isinstance(block, Diagram):
                self.block(DiagramGrid(self, self._scale, block), (0, 5))
                self.text(block.note, 16, role="TEXT_SECONDARY")
            elif isinstance(block, SentenceComparison):
                self._comparison(block)
            elif isinstance(block, CommonError):
                self._error(block)
        self.apply_theme()

    def apply_theme(self):
        super().apply_theme()
        for incorrect, correct in self._errors:
            incorrect.configure(fg=_ERROR[theme.CURRENT_THEME])
            correct.configure(fg=_SEMANTIC[theme.CURRENT_THEME][1])

    def _panel(self):
        panel = ReadingFrame(self, self._scale, inner=True, initial_width=self._wrap or 0)
        self.block(panel)
        return panel

    def _paragraph(self, block):
        if block.title and block.title != "Regla":
            self.text(block.title, 17, True, pady=(3, 2))
        self.text(f"•  {block.text}" if block.title == "Regla" else block.text, pady=(2, 10))

    def _structure(self, block):
        panel = self._panel()
        panel.text("Estructura", 14, True, pady=(10, 4))
        panel.block(SegmentBand(panel, self._scale, block.segments, formula=True), (0, 10))

    def _example(self, block, title="Ejemplo"):
        panel = self._panel()
        self._fill_example(panel, block, title, (10, 3), (0, 10))

    def _fill_example(self, panel, block, title, title_space, end_space):
        panel.text(title, 14, True, pady=title_space)
        if block.segments:
            panel.block(SegmentBand(panel, self._scale, block.segments), (0, 4))
        else:
            panel.text(block.example.en, 20, True, pady=(0, 4))
        panel.text(block.example.es, 15, role="TEXT_INNER_SECONDARY", pady=end_space)
        if block.note:
            panel.text(block.note, 15, pady=(0, 10))

    def _comparison(self, block):
        panel = self._panel()
        for index, (title, example) in enumerate(block.stages):
            if index:
                panel.text("↓", 15, True, role="TEXT_INNER_SECONDARY", pady=(0, 1)).configure(anchor="center")
            last = index + 1 == len(block.stages)
            self._fill_example(panel, example, title, (8 if not index else 0, 1), (0, 9 if last else 1))
        self.text(block.takeaway, 16, role="TEXT_SECONDARY")

    def _table(self, block):
        self.block(ComparisonGrid(self, self._scale, block), (0, 10))
        if block.note:
            self.text(block.note, 15, role="TEXT_SECONDARY", pady=(0, 9))

    def _error(self, error):
        panel = self._panel()
        panel.text("Error frecuente", 16, True, pady=(10, 5))
        incorrect = panel.text(f"Incorrecto · {error.incorrect}", 18, True, pady=(0, 4))
        correct = panel.text(f"Correcto · {error.correction}", 18, True, pady=(0, 5))
        if error.explanation:
            panel.text(error.explanation, 16, pady=(0, 11))
        self._errors.append((incorrect, correct))


