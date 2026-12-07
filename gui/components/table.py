"""Tablas adaptables de diez filas reutilizables, divisores, zebra y audio."""
import math
import tkinter as tk
from tkinter import font as tkfont
import customtkinter as ctk
from gui import theme
from gui.components.common import button, font, label
from gui.components.quantity import parse_count
from gui.scrolling import ViewportScrollbar


def fit_column_widths(minimums, weights, available, maximum):
    """Distribuye píxeles extra sin reducir mínimos ni acumular redondeos."""
    extra = max(0, min(available, maximum) - sum(minimums))
    total, used, result = sum(weights), 0, []
    for minimum, weight in zip(minimums, weights):
        next_used = used + weight
        result.append(minimum + round(extra * next_used / total) - round(extra * used / total))
        used = next_used
    return result


class PagedTable(ctk.CTkFrame):
    PAGE_SIZE = 10

    def __init__(self, master, title, columns, weights=None, expanded=False, speak=None,
                 audio_columns=None, badge_column=None, search_command=None,
                 search_placeholder='Buscar…', column_widths=None, **kwargs):
        super().__init__(master, fg_color=theme.BG_CARD, corner_radius=theme.CORNER_RADIUS,
                         border_color=theme.BORDER_COLOR, border_width=1, **kwargs)
        self.columns, self.title = columns, title
        self.weights = weights or [1] * len(columns)
        self.column_widths = column_widths or [max(70, round(850*w/sum(self.weights))) for w in self.weights]
        if len(self.column_widths) != len(columns):
            raise ValueError('Define un ancho para cada columna.')
        self._widths = [round(self._apply_widget_scaling(width)) for width in self.column_widths]
        self._total_width = sum(self._widths)
        self.rows, self.row_colors, self.audio_texts = [], [], []
        self.page, self.expanded = 0, expanded
        self.speak = speak
        self.audio_columns = tuple(audio_columns if audio_columns is not None else (0,) if speak else ())
        self.badge_column = badge_column
        self.search_command = search_command
        self.search_job = None
        self.layout_job = None
        self._last_viewport_width = None
        self._table_font, self._bold_font = font(13), font(13, True)
        self._normal_font = tkfont.Font(root=self, font=self._apply_font_scaling(self._table_font))
        self._header_font = tkfont.Font(root=self, font=self._apply_font_scaling(self._bold_font))
        top = ctk.CTkFrame(self, fg_color=theme.BG_HEADER, corner_radius=14)
        top.pack(fill='x', padx=12, pady=(12, 10))
        title_row = ctk.CTkFrame(top, fg_color='transparent')
        title_row.pack(fill='x', padx=14, pady=12)
        self.title_label = label(title_row, title, 16, True, theme.HEADER_TEXT)
        self.title_label.pack(side='left', fill='x', expand=True)
        self.toggle_button = button(title_row, 'Ocultar' if expanded else 'Mostrar', self.toggle, width=94, height=38)
        self.toggle_button.pack(side='right', padx=(10, 0))
        self.search_var = ctk.StringVar(value='')
        if search_command is not None:
            label(top, 'Buscar · Ctrl+F', 12, color=theme.HEADER_TEXT).pack(anchor='w', padx=14, pady=(0, 5))
            self.search_entry = ctk.CTkEntry(top, textvariable=self.search_var, height=42,
                                            placeholder_text=search_placeholder, font=font(14))
            self.search_entry.pack(fill='x', padx=14, pady=(0, 14))
            self.search_var.trace_add('write', self._queue_search)
            self.search_entry.bind('<Return>', self._search_now)
            self.search_entry.bind('<Escape>', self.clear_search)
        self.body = ctk.CTkFrame(self, fg_color='transparent')
        self.viewport = tk.Canvas(self.body, highlightthickness=0, bd=0,
                                  bg=str(theme.BG_TABLE), width=1, height=60)
        self.viewport.pack(fill='x')
        self.table = tk.Frame(self.viewport, bg=str(theme.TABLE_GRID), width=self._total_width)
        self._window_id = self.viewport.create_window(0, 0, window=self.table, anchor='nw', width=self._total_width)
        self.horizontal_bar = ViewportScrollbar(self.body, orientation='horizontal',
                                              height=14, command=self.viewport.xview)
        self.viewport.configure(xscrollcommand=self.horizontal_bar.set)
        self.viewport.bind('<Configure>', self._viewport_changed, add='+')
        self.viewport.bind('<Map>', lambda event: self._queue_layout(), add='+')
        self.header = self._make_row(header=True)
        self.header['frame'].pack(fill='x')
        for cell, value in zip(self.header['cells'], columns):
            cell.configure(text=value)
        self.row_pool = [self._make_row() for _ in range(self.PAGE_SIZE)]
        self.empty_label = tk.Label(self.table, text='No hay registros para estos filtros.',
                                    font=self._normal_font, bg=str(theme.BG_TABLE), fg=str(theme.TEXT_INNER))
        self.controls = ctk.CTkFrame(self.body, fg_color='transparent')
        self.controls.pack(fill='x', pady=(14, 0))
        self.controls.grid_columnconfigure(1, weight=1)
        self.previous_button = button(self.controls, '< Anterior', lambda: self.change_page(-1), width=118)
        self.previous_button.grid(row=0, column=0, sticky='w')
        middle = ctk.CTkFrame(self.controls, fg_color='transparent')
        middle.grid(row=0, column=1)
        label(middle, 'Página', 12).pack(side='left', padx=(0, 8))
        self.page_var = ctk.StringVar(value='1')
        self.page_entry = ctk.CTkEntry(middle, width=66, height=44, justify='center',
                                      font=font(14, True), textvariable=self.page_var)
        self.page_entry.pack(side='left')
        self.page_entry.bind('<Return>', self.jump_to_page)
        self.page_entry.bind('<Prior>', lambda event: self._page_event(-1))
        self.page_entry.bind('<Next>', lambda event: self._page_event(1))
        self.page_label = label(middle, '', 12)
        self.page_label.pack(side='left', padx=(8, 0))
        self.next_button = button(self.controls, 'Siguiente >', lambda: self.change_page(1), width=118)
        self.next_button.grid(row=0, column=2, sticky='e')
        self.page_feedback = label(self.body, '', 12, color=theme.ACCENT_RED)
        self.page_feedback.pack(fill='x', pady=(4, 0))
        self.render()
        if expanded:
            self.body.pack(fill='x', padx=12, pady=(0, 14))

    def _make_row(self, header=False):
        height = round(self._apply_widget_scaling(48 if header else 64))
        frame = tk.Frame(self.table, bg=str(theme.TABLE_GRID), width=self._total_width, height=height)
        frame.grid_propagate(False)
        cells, boxes, audios = [], [], {}
        for column, width in enumerate(self._widths):
            frame.grid_columnconfigure(column, minsize=width, weight=0)
            box = tk.Frame(frame, bg=str(theme.BG_HEADER if header else theme.TABLE_ROW_EVEN))
            box.grid_propagate(False)
            box.grid(row=0, column=column, sticky='nsew', padx=(1, 0), pady=(0, 2 if header else 1))
            box.grid_columnconfigure(0, weight=1)
            box.grid_rowconfigure(0, weight=1)
            available = self._text_room(column, header)
            cell = tk.Label(box, text='', font=self._header_font if header else self._normal_font,
                            anchor='w', justify='left', bd=0, padx=7, pady=7,
                            fg=str(theme.HEADER_TEXT if header else theme.TEXT_INNER),
                            bg=str(theme.BG_HEADER if header else theme.TABLE_ROW_EVEN), wraplength=available)
            badge = not header and column == self.badge_column
            cell.grid(row=0, column=0, sticky='w' if badge else 'nsew',
                      padx=7 if badge else 0, pady=7 if badge else 0)
            cells.append(cell); boxes.append(box)
            if not header and self.speak and column in self.audio_columns:
                control = button(box, '🔊', lambda: None, width=30, height=32, font=self._bold_font)
                control.grid(row=0, column=1, padx=(0, 7), pady=8)
                audios[column] = control
        frame.grid_rowconfigure(0, weight=1)
        return {'frame': frame, 'cells': cells, 'boxes': boxes, 'audios': audios,
                'signature': None, 'index': 0, 'color': None, 'header': header, 'height': height}

    def _text_room(self, column, header=False):
        audio = round(self._apply_widget_scaling(30)) + 12 if not header and column in self.audio_columns else 0
        return max(30, self._widths[column] - 20 - audio)

    def _set_scaling(self, new_widget_scaling, new_window_scaling):
        super()._set_scaling(new_widget_scaling, new_window_scaling)
        if not hasattr(self, 'row_pool'):
            return
        for text_font in (self._normal_font, self._header_font):
            text_font.configure(size=-round(self._apply_widget_scaling(13)))
        self.header['height'] = round(self._apply_widget_scaling(48))
        self._resize_table(force=True)

    def _apply_column_widths(self, widths):
        self._widths = widths
        self._total_width = sum(widths)
        self.table.configure(width=self._total_width)
        self.viewport.itemconfigure(self._window_id, width=self._total_width)
        for row in [self.header, *self.row_pool]:
            row['frame'].configure(width=self._total_width, height=row['height'])
            row['signature'] = None
            for column, width in enumerate(self._widths):
                row['frame'].grid_columnconfigure(column, minsize=width, weight=0)
                row['cells'][column].configure(wraplength=self._text_room(column, row['header']))
        self._last_viewport_width = None
        self.render()

    def _row_height(self, values):
        max_lines = 1
        for column, value in enumerate(values):
            available = max(25, self._text_room(column) - 2)
            lines = 0
            for paragraph in str(value).split('\n'):
                used = 0
                lines += 1
                for word in paragraph.split():
                    needed = self._normal_font.measure(word + ' ')
                    if used and used + needed > available:
                        lines += 1; used = 0
                    if needed > available:
                        extra = max(0, math.ceil(needed/available)-1)
                        lines += extra; needed -= extra*available
                    used += needed
            max_lines = max(max_lines, lines)
        return max(round(self._apply_widget_scaling(64)), max_lines*self._normal_font.metrics('linespace')+18)

    def _paint_row(self, row):
        background = (theme.BG_HEADER if row['header'] else
                      theme.TABLE_ROW_ODD if row['index'] % 2 else theme.TABLE_ROW_EVEN)
        foreground = theme.HEADER_TEXT if row['header'] else theme.resolve(row['color'] or theme.TEXT_INNER)
        row['frame'].configure(bg=str(theme.TABLE_GRID))
        for index, (box, cell) in enumerate(zip(row['boxes'], row['cells'])):
            box.configure(bg=str(background))
            badge = not row['header'] and index == self.badge_column
            cell.configure(bg=str(self._badge_color(cell.cget('text'))) if badge else str(background),
                           fg=str(theme.BADGE_TEXT if badge else foreground))
        for control in row['audios'].values():
            control.configure(bg_color=background)

    def apply_theme(self):
        self.viewport.configure(bg=str(theme.BG_TABLE))
        self.table.configure(bg=str(theme.TABLE_GRID))
        self.empty_label.configure(bg=str(theme.BG_TABLE), fg=str(theme.TEXT_INNER))
        for row in [self.header, *self.row_pool]:
            self._paint_row(row)

    def _viewport_changed(self, event):
        if event.width != self._last_viewport_width:
            self._queue_layout()

    def _queue_layout(self):
        if self.layout_job is None:
            self.layout_job = self.after_idle(self._resize_table)

    def _resize_table(self, force=False):
        if force and self.layout_job is not None:
            self.after_cancel(self.layout_job)
        self.layout_job = None
        width = self.viewport.winfo_width()
        minimums = [round(self._apply_widget_scaling(value)) for value in self.column_widths]
        widths = fit_column_widths(minimums, self.weights, width,
                                   round(self._apply_widget_scaling(1180)))
        if force or widths != self._widths:
            self._apply_column_widths(widths)
        offset = max(0, (width - self._total_width) // 2)
        self.viewport.coords(self._window_id, offset, 0)
        self.viewport.configure(scrollregion=(0, 0, max(width, self._total_width), self._render_height))
        self._update_horizontal_bar(width)

    def _update_horizontal_bar(self, width):
        if width == self._last_viewport_width:
            return
        self._last_viewport_width = width
        if width < self._total_width:
            self.horizontal_bar.pack(fill='x', pady=(2, 0), before=self.controls)
        else:
            self.horizontal_bar.pack_forget()
            self.viewport.xview_moveto(0)

    def scroll_horizontal(self, pixels):
        current = self.viewport.xview()[0]
        self.viewport.xview_moveto(current + pixels/max(1, self._total_width))

    def focus_search(self):
        if hasattr(self, 'search_entry'):
            self.search_entry.focus_set()
            self.search_entry.select_range(0, 'end')
            return 'break'
        return None

    def clear_search(self, event=None):
        self.search_var.set('')
        return self._search_now()

    def _queue_search(self, *_):
        self._cancel_search()
        self.search_job = self.after(140, self._search_now)

    def _search_now(self, event=None):
        self._cancel_search()
        if self.search_command:
            self.search_command(self.search_var.get())
        return 'break'

    def set_rows(self, rows, colors=None, reset=True, audio_texts=None):
        rows, colors, audio = list(rows), list(colors or []), list(audio_texts or [])
        if (rows, colors, audio) == (self.rows, self.row_colors, self.audio_texts):
            return
        self.rows, self.row_colors, self.audio_texts = rows, colors, audio
        if reset:
            self.page = 0
        self.render()

    def toggle(self):
        self.expanded = not self.expanded
        self.toggle_button.configure(text='Ocultar' if self.expanded else 'Mostrar')
        if self.expanded:
            self.body.pack(fill='x', padx=12, pady=(0, 14))
            self.render()
        else:
            self.body.pack_forget()

    def _page_event(self, direction):
        self.change_page(direction)
        return 'break'

    def change_page(self, direction):
        self.page += direction
        self.render()

    def jump_to_page(self, event=None):
        pages = max(1, (len(self.rows)+self.PAGE_SIZE-1)//self.PAGE_SIZE)
        try:
            target = parse_count(self.page_var.get(), pages)
        except ValueError:
            self.page_feedback.configure(text=f'Escribe una página entre 1 y {pages} y pulsa Enter.')
            self.page_entry.configure(border_color=theme.ACCENT_RED_HOVER)
        else:
            self.page = target-1
            self.render()
        return 'break'

    def _audio_for(self, index, column):
        if index >= len(self.audio_texts): return ''
        payload = self.audio_texts[index]
        if isinstance(payload, dict): return payload.get(column, '')
        if isinstance(payload, (tuple, list)): return payload[column] if column < len(payload) else ''
        return payload if self.audio_columns and column == self.audio_columns[0] else ''

    def render(self):
        pages = max(1, (len(self.rows)+self.PAGE_SIZE-1)//self.PAGE_SIZE)
        self.page = max(0, min(self.page, pages-1))
        self.title_label.configure(text=f'{self.title} · {len(self.rows)}')
        if self.page_var.get() != str(self.page+1): self.page_var.set(str(self.page+1))
        self.page_label.configure(text=f'de {pages}')
        self.page_feedback.configure(text='')
        self.page_entry.configure(border_color=theme.BORDER_COLOR)
        self.previous_button.configure(state='normal' if self.page else 'disabled')
        self.next_button.configure(state='normal' if self.page+1 < pages else 'disabled')
        start = self.page*self.PAGE_SIZE
        height = self.header['height']
        for offset, row in enumerate(self.row_pool):
            index = start+offset
            if index >= len(self.rows):
                row['frame'].pack_forget()
                continue
            values = self.rows[index]
            color = self.row_colors[index] if index < len(self.row_colors) else theme.TEXT_INNER
            signature = (tuple(values), color, index, tuple(self._audio_for(index, c) for c in self.audio_columns))
            if signature != row['signature']:
                row['index'], row['color'], row['signature'] = index, color, signature
                for column, cell in enumerate(row['cells']):
                    cell.configure(text=str(values[column]) if column < len(values) else '')
                for column, control in row['audios'].items():
                    term = self._audio_for(index, column)
                    control.configure(state='normal' if term else 'disabled', command=lambda text=term:self.speak(text))
                row['height'] = self._row_height(values)
                row['frame'].configure(height=row['height'])
                self._paint_row(row)
            row['frame'].pack(fill='x')
            height += row['height']
        if self.rows:
            self.empty_label.pack_forget()
        else:
            self.empty_label.pack(fill='x', pady=18)
            height += 70
        self._render_height = height
        self.viewport.configure(height=height, scrollregion=(0, 0, max(self._total_width,
                                getattr(self, '_last_viewport_width', 0) or 0), height))
        self._paint_row(self.header)

    @staticmethod
    def _badge_color(category):
        value = category.strip().lower()
        if value in ('verb', 'verbo'): return theme.BADGE_VERB
        if value in ('noun', 'sustantivo'): return theme.BADGE_NOUN
        if 'adj' in value: return theme.BADGE_ADJECTIVE
        if 'adv' in value: return theme.BADGE_ADVERB
        return theme.BADGE_OTHER

    def _cancel_search(self):
        if self.search_job is not None:
            self.after_cancel(self.search_job)
            self.search_job = None

    def suspend_pending(self):
        self._cancel_search()
        if self.layout_job is not None:
            self.after_cancel(self.layout_job)
            self.layout_job = None

    def destroy(self):
        self.suspend_pending()
        super().destroy()
