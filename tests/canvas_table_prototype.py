"""Prototipo independiente: no importado por EnglishFlow ni conectado a sus datos.

Viewport fijo, elementos Canvas reutilizados y cero create_window en las filas.
Los controles nativos permanecen fuera del área que cambia durante el scroll.
La navegación por teclado NO equivale a implementar un proveedor UI Automation.
"""
from bisect import bisect_right
from collections import deque
from dataclasses import dataclass
import math
import time
import tkinter as tk
from tkinter import font as tkfont, ttk


@dataclass(frozen=True)
class Record:
    ident: int
    cells: tuple
    audio: tuple


COLUMNS = ('Infinitivo', 'Pasado', 'Participio', 'Gerundio', 'Significado', 'Tipo / bloque')


def sample_records(count):
    """Datos sintéticos, identificadores legibles para detectar duplicaciones."""
    return tuple(Record(i, (f'FILA {i:05d} learn', 'learned', 'learned', 'learning',
                            'Aprender inglés; ejemplo de texto legible',
                            ('Regular' if i % 2 else 'Irregular') + f' · Bloque {i//10+1}'),
                        ('learn', 'learned', 'learned', 'learning', '', '')) for i in range(count))


def wrapped(text, font, width):
    """Envuelve también palabras largas sin cortar caracteres ni añadir elipsis."""
    lines = []
    for paragraph in str(text).split('\n'):
        line = ''
        for word in paragraph.split(' '):
            candidate = (line + ' ' + word) if line else word
            if font.measure(candidate) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
            line = ''
            for char in word:
                if line and font.measure(line + char) > width:
                    lines.append(line)
                    line = ''
                line += char
        lines.append(line)
    return '\n'.join(lines)


class CanvasTablePrototype(tk.Frame):
    """Modelo paginado separado de un pool de filas limitado por el viewport."""
    def __init__(self, master, records, speak=None, page_size=10, scale=1.0):
        super().__init__(master, bg='#0f172a')
        self.records = tuple(records)
        self.filtered = self.records
        self.speak = speak or (lambda text: None)
        self.page_size, self.page = page_size, 0
        self.scale = scale
        self.offset_x = self.offset_y = 0.0
        self.active = (0, 0)
        self.selection = None  # (record id, column, first character, last character)
        self.drag_item = None
        self.pool, self.visible = [], {}
        self.job = None
        self.render_samples = deque(maxlen=4096)
        self.render_count = 0
        self.font = tkfont.Font(self, family='Segoe UI', size=-round(15*scale))
        self.rowconfigure(2, weight=1)
        self.columnconfigure(0, weight=1)
        top = ttk.Frame(self)
        top.grid(row=0, column=0, columnspan=2, sticky='ew')
        ttk.Label(top, text='Buscar:').pack(side='left')
        self.query = tk.StringVar(self)
        self.search_entry = ttk.Entry(top, textvariable=self.query)
        self.search_entry.pack(side='left', fill='x', expand=True)
        self.search_entry.bind('<Return>', lambda event: self.apply_filter())
        self.category = tk.StringVar(self, 'Todos')
        self.category_menu = ttk.Combobox(top, textvariable=self.category,
                                         values=('Todos', 'Regular', 'Irregular'), state='readonly', width=12)
        self.category_menu.pack(side='left')
        self.category_menu.bind('<<ComboboxSelected>>', lambda event: self.apply_filter())
        self.header = tk.Canvas(self, height=round(42*scale), bg='#233b60', highlightthickness=0)
        self.header.grid(row=1, column=0, sticky='ew')
        self.canvas = tk.Canvas(self, bg='#0f172a', highlightthickness=2,
                                highlightbackground='#475569', highlightcolor='#60a5fa',
                                takefocus=True, selectbackground='#2563eb', selectforeground='white')
        self.canvas.grid(row=2, column=0, sticky='nsew')
        self.vbar = ttk.Scrollbar(self, orient='vertical', command=self.yview)
        self.vbar.grid(row=2, column=1, sticky='ns')
        self.hbar = ttk.Scrollbar(self, orient='horizontal', command=self.xview)
        self.hbar.grid(row=3, column=0, sticky='ew')
        footer = ttk.Frame(self)
        footer.grid(row=4, column=0, columnspan=2, sticky='ew')
        self.previous = ttk.Button(footer, text='Anterior', command=lambda: self.change_page(-1))
        self.previous.pack(side='left')
        self.next = ttk.Button(footer, text='Siguiente', command=lambda: self.change_page(1))
        self.next.pack(side='left')
        self.status = ttk.Label(footer)
        self.status.pack(side='left', padx=8)
        self.audio_button = ttk.Button(footer, text='Pronunciar celda', command=self.pronounce)
        self.audio_button.pack(side='right')
        self.detail_var = tk.StringVar(self)
        self.detail = ttk.Entry(self, textvariable=self.detail_var, state='readonly', takefocus=True)
        self.detail.grid(row=5, column=0, columnspan=2, sticky='ew')
        self.detail.bind('<Escape>', lambda event: self.canvas.focus_set())
        self.canvas.bind('<Configure>', self._viewport_changed)
        self.canvas.bind('<Button-1>', self._press)
        self.canvas.bind('<B1-Motion>', self._drag)
        self.canvas.bind('<Control-c>', self.copy_selection)
        self.canvas.bind('<Control-a>', self.select_cell)
        self.canvas.bind('<KeyPress>', self._key)
        self.canvas.bind('<MouseWheel>', self._wheel)
        self.canvas.bind('<Button-4>', lambda event: self.scroll_pixels(0, -48*self.scale))
        self.canvas.bind('<Button-5>', lambda event: self.scroll_pixels(0, 48*self.scale))
        self.header_items = [self.header.create_text(0, 0, anchor='w', fill='white', font=self.font, text=c)
                             for c in COLUMNS]
        self._layout_width = None
        self._rebuild()

    def apply_filter(self):
        query = self.query.get().casefold().strip()
        category = self.category.get()
        self.filtered = tuple(r for r in self.records
                              if (not query or query in ' '.join(r.cells).casefold())
                              and (category == 'Todos' or r.cells[-1].split(' · ')[0] == category))
        self.page = 0
        self._reset_page()

    def change_page(self, delta):
        self.page = max(0, min(self.page + delta, max(0, (len(self.filtered)-1)//self.page_size)))
        self._reset_page()

    def _reset_page(self):
        self.offset_y = 0
        self.active = (0, 0)
        self.selection = None
        self._rebuild()

    def set_scale(self, scale):
        if scale <= 0:
            raise ValueError('La escala debe ser positiva.')
        fraction = self.offset_y / max(1, self.heights[-1])
        self.scale = scale
        self.font.configure(size=-round(15*scale))
        self.header.configure(height=round(42*scale))
        self._rebuild()
        self.offset_y = fraction*self.heights[-1]
        self.request_render()

    def _viewport_changed(self, event):
        if self._layout_width != event.width:
            self._layout_width = event.width
            self._rebuild()
        else:
            self.request_render()

    def _rebuild(self):
        minimums = (190, 170, 180, 180, 250, 170)
        available = max(1, self.canvas.winfo_width())
        extra = max(0, min(available, 1400*self.scale) - sum(minimums)*self.scale)
        self.widths = [round(w*self.scale + extra/6) for w in minimums]
        self.edges = [0]
        for width in self.widths:
            self.edges.append(self.edges[-1]+width)
        start = self.page*self.page_size
        self.page_rows = self.filtered[start:start+self.page_size]
        self.lines, self.heights = [], [0]
        for record in self.page_rows:
            lines = tuple(wrapped(value, self.font, self.widths[c] - round((54 if record.audio[c] else 18)*self.scale))
                          for c, value in enumerate(record.cells))
            self.lines.append(lines)
            height = max(round(64*self.scale), max(s.count('\n')+1 for s in lines)*self.font.metrics('linespace')+round(18*self.scale))
            self.heights.append(self.heights[-1]+height)
        self._update_detail()
        self.request_render()

    def request_render(self):
        if self.job is None:
            self.job = self.after_idle(self.render)

    def _new_slot(self):
        c = self.canvas
        return {'background': c.create_rectangle(0, 0, 1, 1, outline='#475569'),
                'texts': [c.create_text(0, 0, anchor='w', fill='white', font=self.font) for _ in COLUMNS],
                'buttons': [(c.create_rectangle(0, 0, 1, 1, fill='#2563eb', outline=''),
                             c.create_polygon(0, 0, 1, 1, 0, 1, fill='white')) for _ in range(4)],
                'signature': None}

    def render(self):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None
        started = time.perf_counter()
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        total = self.heights[-1]
        self.offset_y = min(max(0, self.offset_y), max(0, total-h))
        self.offset_x = min(max(0, self.offset_x), max(0, self.edges[-1]-w))
        self.origin_x = max(0, (w-self.edges[-1])/2) - self.offset_x
        first = max(0, bisect_right(self.heights, self.offset_y)-1)
        last = min(len(self.page_rows), bisect_right(self.heights, self.offset_y+h))
        needed = max(0, last-first)
        while len(self.pool) < needed:
            self.pool.append(self._new_slot())
        self.canvas.select_clear()
        self.visible.clear()
        for slot_index, slot in enumerate(self.pool):
            ids = [slot['background'], *slot['texts'], *(i for pair in slot['buttons'] for i in pair)]
            if slot_index >= needed:
                for ident in ids:
                    self.canvas.itemconfigure(ident, state='hidden')
                slot['signature'] = None
                continue
            row = first+slot_index
            record = self.page_rows[row]
            y0, y1 = self.heights[row]-self.offset_y, self.heights[row+1]-self.offset_y
            signature = (record.ident, self.lines[row], row == self.active[0], self.scale)
            if slot['signature'] != signature:
                self.canvas.itemconfigure(slot['background'], state='normal', fill=(
                    '#36577c' if row == self.active[0] else '#1e293b' if row % 2 else '#293c53'))
                for column, ident in enumerate(slot['texts']):
                    self.canvas.itemconfigure(ident, text=self.lines[row][column], state='normal')
                for column, pair in enumerate(slot['buttons']):
                    for ident in pair:
                        self.canvas.itemconfigure(ident, state='normal' if record.audio[column] else 'hidden')
                slot['signature'] = signature
            x0 = self.origin_x
            self.canvas.coords(slot['background'], x0, y0, x0+self.edges[-1], y1)
            for column, ident in enumerate(slot['texts']):
                self.canvas.coords(ident, x0+self.edges[column]+8*self.scale, (y0+y1)/2)
                self.visible[ident] = (row, column)
                if self.selection and self.selection[:2] == (record.ident, column):
                    self.canvas.select_from(ident, self.selection[2])
                    self.canvas.select_to(ident, self.selection[3])
            for column, (box, triangle) in enumerate(slot['buttons']):
                bx, by, s = x0+self.edges[column+1]-40*self.scale, (y0+y1)/2, self.scale
                self.canvas.coords(box, bx, by-16*s, bx+32*s, by+16*s)
                self.canvas.coords(triangle, bx+11*s, by-7*s, bx+23*s, by, bx+11*s, by+7*s)
        for column, ident in enumerate(self.header_items):
            self.header.coords(ident, self.origin_x+self.edges[column]+8*self.scale, 21*self.scale)
        self.vbar.set(self.offset_y/max(1,total), min(1, (self.offset_y+h)/max(1,total)))
        self.hbar.set(self.offset_x/self.edges[-1], min(1,(self.offset_x+w)/self.edges[-1]))
        self.render_count += 1
        self.render_samples.append((time.perf_counter()-started)*1000)

    def scroll_pixels(self, x, y):
        self.offset_x += x
        self.offset_y += y
        self.request_render()
        return 'break'

    def _wheel(self, event):
        amount = -event.delta*48*self.scale/120
        return self.scroll_pixels(amount if event.state & 1 else 0, 0 if event.state & 1 else amount)

    def _view(self, horizontal, *args):
        total = self.edges[-1] if horizontal else self.heights[-1]
        viewport = self.canvas.winfo_width() if horizontal else self.canvas.winfo_height()
        current = self.offset_x if horizontal else self.offset_y
        if args[0] == 'moveto':
            value = float(args[1])*total
        else:
            value = current+int(args[1])*(viewport*.9 if args[2] == 'pages' else 48*self.scale)
        if horizontal:
            self.offset_x = value
        else:
            self.offset_y = value
        self.request_render()

    def yview(self, *args):
        self._view(False, *args)

    def xview(self, *args):
        self._view(True, *args)

    def _hit(self, x, y):
        row = bisect_right(self.heights, y+self.offset_y)-1
        column = bisect_right(self.edges, x-self.origin_x)-1
        return (row, column) if 0 <= row < len(self.page_rows) and 0 <= column < len(COLUMNS) else None

    def _press(self, event):
        hit = self._hit(event.x, event.y)
        self.canvas.focus_set()
        self.selection = None
        self.drag_item = None
        if hit is None:
            return 'break'
        self.active = hit
        self._update_detail()
        row, column = hit
        center_y = (self.heights[row]+self.heights[row+1])/2-self.offset_y
        button_left = self.origin_x+self.edges[column+1]-40*self.scale
        if (column < 4 and button_left <= event.x <= button_left+32*self.scale
                and abs(event.y-center_y) <= 16*self.scale):
            self.pronounce()
        else:
            item = next((i for i, cell in self.visible.items() if cell == hit), None)
            if item:
                index = self.canvas.index(item, f'@{event.x},{event.y}')
                self.drag_item = (item, index, self.page_rows[row].ident, column)
        self.request_render()
        return 'break'

    def _drag(self, event):
        if self.drag_item:
            item, start, ident, column = self.drag_item
            # Una fila reciclada no puede convertirse en otra selección.
            cell = self.visible.get(item)
            if cell and self.page_rows[cell[0]].ident == ident:
                end = self.canvas.index(item, f'@{event.x},{event.y}')
                self.selection = (ident, column, min(start,end), max(start,end))
                self.canvas.select_from(item, start)
                self.canvas.select_to(item, end)
        return 'break'

    def select_cell(self, event=None):
        if self.page_rows:
            row, column = self.active
            self.selection = (self.page_rows[row].ident, column, 0, len(self.lines[row][column])-1)
            self.request_render()
        return 'break'

    def copy_selection(self, event=None):
        if self.selection:
            ident, column, first, last = self.selection
            row = next((i for i, r in enumerate(self.page_rows) if r.ident == ident), None)
            if row is not None:
                text = self.lines[row][column][first:last+1]
                self.clipboard_clear()
                self.clipboard_append(text)
        return 'break'

    def pronounce(self):
        if self.page_rows:
            row, column = self.active
            text = self.page_rows[row].audio[column]
            if text:
                self.speak(text)

    def _update_detail(self):
        pages = max(1, math.ceil(len(self.filtered)/self.page_size))
        row, column = self.active
        valid = bool(self.page_rows)
        self.detail_var.set(self.page_rows[row].cells[column] if valid else 'No hay registros para estos filtros.')
        self.status.configure(text=f'Página {self.page+1}/{pages} · {len(self.filtered)} registros · {COLUMNS[column]}')
        self.previous.configure(state='normal' if self.page else 'disabled')
        self.next.configure(state='normal' if self.page+1 < pages else 'disabled')
        self.audio_button.configure(state='normal' if valid and self.page_rows[row].audio[column] else 'disabled')

    def _key(self, event):
        key = event.keysym
        if key not in ('Up','Down','Left','Right','Home','End','Prior','Next','space','Return','Escape'):
            return None  # Tab/Shift+Tab conservan el recorrido nativo.
        if not self.page_rows:
            return 'break'
        row, column = self.active
        if key == 'space':
            self.pronounce()
            return 'break'
        if key == 'Return':
            self.detail.focus_set()
            self.detail.selection_range(0, 'end')
            return 'break'
        if key == 'Escape':
            self.selection = None
        elif key in ('Prior','Next'):
            self.change_page(-1 if key == 'Prior' else 1)
            return 'break'
        else:
            row = max(0,min(len(self.page_rows)-1,row+{'Up':-1,'Down':1}.get(key,0)))
            column = max(0,min(5,column+{'Left':-1,'Right':1}.get(key,0)))
            if key == 'Home': row = 0
            if key == 'End': row = len(self.page_rows)-1
            self.active = row, column
            self.selection = None
        h,w = self.canvas.winfo_height(),self.canvas.winfo_width()
        self.offset_y = min(self.offset_y,self.heights[row])
        self.offset_y = max(self.offset_y,self.heights[row+1]-h)
        self.offset_x = min(self.offset_x,self.edges[column])
        self.offset_x = max(self.offset_x,self.edges[column+1]-w)
        self._update_detail()
        self.request_render()
        return 'break'

    def destroy(self):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None
        super().destroy()


if __name__ == '__main__':
    import argparse
    import customtkinter as ctk
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rows', type=int, default=1000)
    parser.add_argument('--page-size', type=int, default=10)
    parser.add_argument('--scale', type=float, default=1.0)
    args = parser.parse_args()
    if args.rows < 0 or args.page_size < 1 or args.scale <= 0:
        parser.error('Cantidad no negativa, página y escala positivas.')
    root = ctk.CTk()
    root.geometry('960x650')
    root.title('EnglishFlow · prototipo independiente · datos ficticios')
    ctk.set_widget_scaling(args.scale)
    root.update()  # Inicialización de la ventana; no forma parte del scrolling.
    # Adaptador de la demostración, no una dependencia del componente Canvas.
    effective_scale = ctk.ScalingTracker.get_widget_scaling(root)
    table = CanvasTablePrototype(root, sample_records(args.rows), page_size=args.page_size, scale=effective_scale,
                                 speak=lambda text: root.title('Pronunciación solicitada (sin audio real): '+text))
    table.pack(fill='both', expand=True)
    root.mainloop()
