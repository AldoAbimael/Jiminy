"""Cantidad de reactivos sincronizada y validación."""
import customtkinter as ctk
from gui import theme
from gui.components.common import font, label

def parse_count(value, maximum):
    raw=str(value).strip()
    if not raw.isascii() or not raw.isdigit() or len(raw)>7 or not 1<=int(raw)<=maximum:
        raise ValueError(f'Escribe un número entero entre 1 y {maximum}.' if maximum else 'No hay elementos para este filtro.')
    return int(raw)


class StudySlider(ctk.CTkSlider):
    def _mouse_scroll_event(self, event):
        # El gesto desplaza la página; la cantidad se cambia al arrastrar o escribir.
        return None


class QuantityControl(ctk.CTkFrame):
    """Slider y Entry en la misma fila, sincronizados sin bucles de trace."""
    def __init__(self, master, command=None, initial=10):
        super().__init__(master,fg_color='transparent')
        self.command=command
        self.maximum=0
        self._updating=False
        self.editing=False
        self.validation_message=''
        self.variable=ctk.StringVar(value=str(initial))
        self.grid_columnconfigure(0,weight=1)
        self.slider=StudySlider(self,from_=1,to=2,number_of_steps=1,
                                 progress_color=theme.ACCENT_BLUE,command=self._from_slider)
        self.slider.grid(row=0,column=0,sticky='ew',padx=(0,14),pady=8)
        self.entry=ctk.CTkEntry(self,width=88,height=44,font=font(15,True),textvariable=self.variable,justify='center')
        self.entry.grid(row=0,column=1)
        self.limit_label=label(self,'',12,color=theme.TEXT_SECONDARY)
        self.limit_label.grid(row=1,column=0,columnspan=2,sticky='w',pady=(2,6))
        self._trace_id=self.variable.trace_add('write',self._from_entry)
        self.entry.bind('<Return>',self._enter)
        self.entry.bind('<FocusOut>',self._commit_on_blur,add='+')

    def set_total(self, total):
        self.maximum=max(0,int(total))
        self.slider.configure(from_=1 if self.maximum>1 else 0,to=max(1,self.maximum),number_of_steps=max(1,self.maximum-1),
                              state='normal' if self.maximum>1 else 'disabled')
        self.entry.configure(state='normal' if self.maximum else 'disabled')
        self.commit(notify=False)

    def set(self,value):
        self.editing=False
        self._updating=True
        try:
            if self.variable.get()!=str(value):self.variable.set(str(value))
        finally: self._updating=False
        self._sync_visuals()

    def get(self):
        return parse_count(self.variable.get(),self.maximum)

    def _sync_visuals(self):
        try:
            value=self.get()
            if self.slider.get()!=value:self.slider.set(value)
            self.validation_message=''
            self.entry.configure(border_color=theme.BORDER_COLOR)
            self.limit_label.configure(text=f'Disponibles: {self.maximum} · Cantidad: {value}',text_color=theme.TEXT_SECONDARY)
        except ValueError as error:
            pending=self.editing and self.maximum>0
            self.validation_message=(f'Disponibles: {self.maximum}. Confirma la cantidad con Enter.'
                                     if pending else str(error))
            self.entry.configure(border_color=theme.BORDER_COLOR if pending else theme.ACCENT_RED_HOVER)
            self.limit_label.configure(text=self.validation_message,
                                       text_color=theme.TEXT_SECONDARY if pending else theme.ACCENT_RED)

    def commit(self,notify=True):
        """Acota enteros al confirmar; nunca reescribe una edición parcial."""
        raw=self.variable.get().strip()
        digits=raw[1:] if raw[:1] in ('+','-') else raw
        if not self.maximum:
            self.set(0)
            self.slider.set(0)
        elif digits and digits.isascii() and digits.isdigit():
            # Comparar por longitud evita convertir entradas de miles de cifras.
            significant=digits.lstrip('0') or '0'
            value=(self.maximum if len(significant)>len(str(self.maximum)) else int(significant))
            if raw.startswith('-'):value=0
            self.set(min(self.maximum,max(1,value)))
        else:
            self.editing=False
            self._sync_visuals()
        if notify and self.command:self.command()

    def _commit_on_blur(self,event=None):
        if self.editing:self.commit()

    def _from_slider(self,value):
        self.set(int(round(value)))
        if self.command: self.command()

    def _from_entry(self,*_):
        if self._updating:return
        self.editing=True
        self._sync_visuals()
        if self.command:self.command()

    def _enter(self,event=None):
        self.commit()
        return 'break'

    def destroy(self):
        self.variable.trace_remove('write',self._trace_id)
        super().destroy()


