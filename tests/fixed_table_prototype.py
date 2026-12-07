"""Etapa 5B: cuadrícula fija de diez filas; solo datos ficticios, sin Canvas.

La rueda no cambia páginas ni mueve filas. Alt+flechas cambia de celda,
RePág/AvPág cambia página, Enter abre el texto completo, Ctrl+Espacio audio.
No se presenta este prototipo como una implementación UI Automation completa.
"""
import tkinter as tk
from tkinter import font as tkfont, ttk
from canvas_table_prototype import COLUMNS, Record


def records_for_comparison(count=100):
    # Cada celda identifica registro/columna: permite detectar mezclas por página.
    return tuple(Record(i, (f'{i:03d} learn',f'{i:03d} learned',f'{i:03d} learnt',
                            f'{i:03d} learning',f'{i:03d} Aprender',
                            f'{"Regular" if i%2 else "Irregular"} / {i//10+1}'),
                        (f'learn {i}',f'learned {i}',f'learnt {i}',f'learning {i}','',''))
                 for i in range(count))


class FixedPagedTable(tk.Frame):
    PAGE_SIZE = 10

    def __init__(self, master, records, scale=1, speak=None):
        super().__init__(master,bg='#0f172a')
        self.records = tuple(records)
        self.filtered = self.records
        self.page = 0
        self.scale = scale
        self.speak = speak or (lambda text:None)
        self.active = (0,0)
        self.data_writes = self.layout_passes = 0
        self.job = None
        self.popup = None
        self.font = tkfont.Font(self,family='Segoe UI',size=-round(13*scale))
        self.columnconfigure(0,weight=1)
        self.rowconfigure(2,weight=1)
        self.toolbar = ttk.Frame(self)
        self.toolbar.grid(row=0,column=0,sticky='ew')
        ttk.Label(self.toolbar,text='Buscar:').pack(side='left')
        self.query = tk.StringVar(self)
        self.search = ttk.Entry(self.toolbar,textvariable=self.query)
        self.search.pack(side='left',fill='x',expand=True)
        self.search.bind('<Return>',lambda event:self.apply_filter())
        self.category = tk.StringVar(self,'Todos')
        self.category_menu = ttk.Combobox(self.toolbar,textvariable=self.category,
                                        values=('Todos','Regular','Irregular'),state='readonly',width=12)
        self.category_menu.pack(side='right')
        self.category_menu.bind('<<ComboboxSelected>>',lambda event:self.apply_filter())
        self.notice = ttk.Label(self,text='Alt+flechas: celda · Enter: texto completo · Ctrl+Espacio: audio')
        self.notice.grid(row=1,column=0,sticky='ew')
        self.grid_area = tk.Frame(self,bg='#475569')
        self.grid_area.grid(row=2,column=0,sticky='nsew')
        self.grid_area.grid_propagate(False)
        self.headers = []
        for c,name in enumerate(COLUMNS):
            self.grid_area.columnconfigure(c,weight=(2 if c==4 else 1),uniform='column')
            header = tk.Label(self.grid_area,text=name,font=self.font,bg='#233b60',fg='white',anchor='w')
            header.grid(row=0,column=c,sticky='nsew',padx=1,pady=1)
            self.headers.append(header)
        self.cells, self.buttons, self.boxes = [],[],[]
        for r in range(10):
            self.grid_area.rowconfigure(r+1,weight=1,uniform='row')
            row,buttons,boxes = [],[],[]
            for c in range(6):
                bg = '#1e293b' if r%2 else '#293c53'
                box = tk.Frame(self.grid_area,bg=bg)
                box.grid(row=r+1,column=c,sticky='nsew',padx=1,pady=1)
                box.grid_propagate(False)
                box.columnconfigure(0,weight=1); box.rowconfigure(0,weight=1)
                cell = tk.Text(box,width=1,height=1,wrap='word',font=self.font,state='disabled',
                               bg=bg,fg='white',selectbackground='#2563eb',borderwidth=0,
                               highlightthickness=1,highlightbackground=bg,highlightcolor='#60a5fa',
                               padx=4,pady=2,takefocus=True,exportselection=False)
                cell.grid(row=0,column=0,sticky='nsew')
                cell.bind('<FocusIn>',lambda event,r=r,c=c:self.select(r,c))
                cell.bind('<Return>',lambda event:self.open_detail())
                cell.bind('<Control-space>',lambda event,r=r,c=c:self.pronounce(r,c))
                cell.bind('<Control-a>',lambda event,cell=cell:self.select_all(cell))
                cell.bind('<Control-c>',lambda event,cell=cell:self.copy(cell))
                cell.bind('<MouseWheel>',lambda event:'break')
                for key,dr,dc in (('Up',-1,0),('Down',1,0),('Left',0,-1),('Right',0,1)):
                    cell.bind('<Alt-'+key+'>',lambda event,dr=dr,dc=dc:self.move_focus(dr,dc))
                cell.bind('<Prior>',lambda event:self.change_page(-1))
                cell.bind('<Next>',lambda event:self.change_page(1))
                control = None
                if c<4:
                    control = tk.Button(box,text='▶',font=self.font,takefocus=True,bd=0,
                                        bg='#2563eb',fg='white',command=lambda r=r,c=c:self.pronounce(r,c))
                    control.grid(row=0,column=1,sticky='e',padx=3)
                row.append(cell);buttons.append(control);boxes.append(box)
            self.cells.append(row);self.buttons.append(buttons);self.boxes.append(boxes)
        footer = ttk.Frame(self)
        footer.grid(row=3,column=0,sticky='ew')
        self.previous = ttk.Button(footer,text='Anterior',command=lambda:self.change_page(-1))
        self.previous.pack(side='left')
        self.page_var = tk.StringVar(self,'1')
        self.page_entry = ttk.Entry(footer,textvariable=self.page_var,width=5)
        self.page_entry.pack(side='left')
        self.page_entry.bind('<Return>',lambda event:self.jump())
        self.next = ttk.Button(footer,text='Siguiente',command=lambda:self.change_page(1))
        self.next.pack(side='left')
        self.status = ttk.Label(footer)
        self.status.pack(side='left',padx=5)
        self.detail = ttk.Button(footer,text='Texto completo',command=self.open_detail)
        self.detail.pack(side='right')
        self.grid_area.bind('<Configure>',self._queue_layout)
        self.render_page()

    def _queue_layout(self,event=None):
        if self.job is None:self.job = self.after_idle(self._layout)

    def _layout(self):
        self.job = None
        self.layout_passes += 1
        changed=False
        for header in self.headers:
            width=max(20,header.winfo_width()-8)
            if int(header.cget('wraplength'))!=width:
                header.configure(wraplength=width);changed=True
        if changed:
            # El wrap puede cambiar la altura del encabezado. Medir las celdas
            # después de la geometría pendiente, no con alturas transitorias.
            self._queue_layout()
        else:self.inspect_overflow()

    def inspect_overflow(self):
        """Detectar, nunca ocultar silenciosamente, contenido que no cabe."""
        self.overflow = []
        for r,record in enumerate(self.page_rows):
            for c,cell in enumerate(self.cells[r]):
                lines = cell.count('1.0','end','displaylines')
                required = (lines[0] if lines else 1)*self.font.metrics('linespace')+4
                if required>cell.winfo_height():self.overflow.append((r,c))
        message = ('Texto extenso o ventana pequeña: Enter abre el contenido completo.' if self.overflow else
                   'Alt+flechas: celda · Enter: texto completo · Ctrl+Espacio: audio')
        if self.notice.cget('text')!=message:self.notice.configure(text=message)
        return tuple(self.overflow)

    def set_scale(self,scale):
        if scale<=0:raise ValueError('Escala positiva requerida')
        self.scale = scale
        self.font.configure(size=-round(13*scale))
        self._queue_layout()

    def render_page(self):
        writes_before=self.data_writes
        pages = max(1,(len(self.filtered)+9)//10)
        self.page = max(0,min(self.page,pages-1))
        self.page_rows = self.filtered[self.page*10:self.page*10+10]
        for r,row in enumerate(self.cells):
            for c,cell in enumerate(row):
                value = self.page_rows[r].cells[c] if r<len(self.page_rows) else ''
                if cell.get('1.0','end-1c')!=value:
                    cell.configure(state='normal')
                    cell.delete('1.0','end');cell.insert('1.0',value)
                    cell.configure(state='disabled')
                    self.data_writes += 1
                control = self.buttons[r][c]
                if control:
                    state = 'normal' if r<len(self.page_rows) and self.page_rows[r].audio[c] else 'disabled'
                    if control.cget('state')!=state:control.configure(state=state)
        self.page_var.set(str(self.page+1))
        self.previous.configure(state='normal' if self.page else 'disabled')
        self.next.configure(state='normal' if self.page+1<pages else 'disabled')
        self.status.configure(text=f'/ {pages} · {len(self.filtered)} registros')
        if self.data_writes!=writes_before:self._queue_layout()
        # El diagnóstico puede medir separadamente la inspección después de geometría.
        # Los widgets no se reposicionan ni se recrean al cambiar el contenido.

    def change_page(self,delta):
        target = max(0,min(self.page+delta,max(0,(len(self.filtered)-1)//10)))
        if target!=self.page:
            self.page = target
            self.render_page()
        return 'break'

    def jump(self):
        raw = self.page_var.get().strip()
        pages = max(1,(len(self.filtered)+9)//10)
        if not raw.isascii() or not raw.isdecimal() or len(raw)>8 or not 1<=int(raw)<=pages:
            self.status.configure(text=f'Página entre 1 y {pages}')
            return 'break'
        return self.change_page(int(raw)-1-self.page)

    def apply_filter(self):
        q,category = self.query.get().casefold().strip(),self.category.get()
        self.filtered = tuple(r for r in self.records if
                              (not q or q in ' '.join(r.cells).casefold()) and
                              (category=='Todos' or r.cells[-1].split(' / ')[0]==category))
        self.page = 0
        self.render_page()
        self._queue_layout()

    def select(self,row,column):
        self.active = row,column

    def move_focus(self,dr,dc):
        r,c = self.active
        r,c = max(0,min(9,r+dr)),max(0,min(5,c+dc))
        self.cells[r][c].focus_set()
        return 'break'

    def pronounce(self,row,column):
        if row<len(self.page_rows) and self.page_rows[row].audio[column]:
            self.speak(self.page_rows[row].audio[column])
        return 'break'

    @staticmethod
    def select_all(cell):
        cell.tag_add('sel','1.0','end-1c')
        return 'break'

    @staticmethod
    def copy(cell):
        if cell.tag_ranges('sel'):
            cell.clipboard_clear();cell.clipboard_append(cell.get('sel.first','sel.last'))
        return 'break'

    def open_detail(self):
        if self.popup is not None:
            self.popup.destroy();self.popup = None
        r,c = self.active
        if r>=len(self.page_rows):return 'break'
        win = self.popup = tk.Toplevel(self)
        win.title(COLUMNS[c]+' · texto completo')
        win.geometry('650x300')
        win.transient(self.winfo_toplevel())
        text = tk.Text(win,wrap='word',font=self.font)
        bar = ttk.Scrollbar(win,command=text.yview)
        text.configure(yscrollcommand=bar.set)
        bar.pack(side='right',fill='y');text.pack(fill='both',expand=True)
        text.insert('1.0',self.page_rows[r].cells[c]);text.configure(state='disabled')
        text.bind('<Control-a>',lambda event:self.select_all(text))
        text.bind('<Control-c>',lambda event:self.copy(text))
        def close(event=None):
            win.destroy();self.popup = None
            self.cells[r][c].focus_set()
            return 'break'
        win.protocol('WM_DELETE_WINDOW',close)
        win.bind('<Escape>',close)
        text.focus_set()
        return 'break'

    def destroy(self):
        if self.job is not None:self.after_cancel(self.job);self.job = None
        if self.popup is not None:self.popup.destroy();self.popup = None
        super().destroy()


if __name__=='__main__':
    import argparse
    import sys
    from pathlib import Path
    import customtkinter as ctk
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--outer',action='store_true',help='Mover el prototipo dentro de SmoothScrollableFrame.')
    parser.add_argument('--scale',type=float,default=1)
    args=parser.parse_args()
    if args.scale<=0:parser.error('Escala positiva requerida')
    root = ctk.CTk();root.geometry('1100x740')
    root.title('Etapa 5B · tabla fija ficticia')
    ctk.set_widget_scaling(args.scale)
    root.update()
    master=root
    if args.outer:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        from gui.scrolling import SmoothScrollableFrame
        outer=SmoothScrollableFrame(root);outer.pack(fill='both',expand=True)
        master=tk.Frame(outer,height=1600);master.pack(fill='x');master.pack_propagate(False)
    table = FixedPagedTable(master,records_for_comparison(),scale=ctk.ScalingTracker.get_widget_scaling(root),
                           speak=lambda word:root.title('Audio simulado: '+word))
    table.pack(fill='both',expand=True)
    root.mainloop()
