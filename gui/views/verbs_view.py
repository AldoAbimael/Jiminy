"""Verbos: dos modos, casillas excluyentes, cantidad y audio por cada forma."""
import random
from tkinter import filedialog
import customtkinter as ctk

from core.exam_engine import VERB_MODES,SLOT_LABELS,build_verb_questions,filter_verbs,selected_fields,secondary_options
from core.pdf_parser import PDFS_DIR,load_verbs,parse_verbs_pdf
from gui import theme
from gui.views.exam_view import ExamView
from gui.widgets import PagedTable,QuantityControl,button,card,font,label,menu,page_header


class VerbsView(ExamView):
    def __init__(self,master,app_controller,**kwargs):
        super().__init__(master,app_controller,'verbs','Verbos',**kwargs)
        self.all_verbs,self.filtered_verbs=[],[]
        self._build_config();self.refresh_data()

    def _build_config(self):
        parent=self.config_container
        page_header(parent,'Verbos en inglés','Practica formas verbales y escucha cada pronunciación.').pack(fill='x',pady=(0,16))
        self.import_button=button(parent,'Importar PDF de verbos',self._import_pdf_action)
        self.import_button.pack(anchor='w',pady=(0,16))
        panel=card(parent);panel.pack(fill='x',pady=(0,18))
        inner=ctk.CTkFrame(panel,fg_color='transparent');inner.pack(fill='x',padx=20,pady=18)
        label(inner,'Configurar evaluación',18,True).pack(anchor='w',pady=(0,14))
        grid=ctk.CTkFrame(inner,fg_color='transparent');grid.pack(fill='x')
        grid.grid_columnconfigure((0,1),weight=1,uniform='settings')
        self.eval_mode=ctk.StringVar(value='Personalizado')
        self.complete_switch=ctk.CTkSwitch(grid,text='Modo completo',font=font(13,True),
            progress_color=theme.ACCENT_BLUE,command=self._complete_toggled)
        self.complete_switch.deselect()
        self.complete_switch.grid(row=1,column=0,sticky='w',pady=(0,14))
        self._field_boxes=[]
        specs=[('Tipo de verbo',['Ambos','Regulares','Irregulares'],'verb_type_selector',self._apply_filters),
               ('Bloque',['Todos','Bloque 1','Bloque 2'],'block_menu',self._apply_filters),
               ('Modalidad de respuesta',['Escritura Libre','Opción Múltiple'],'test_mode',None),
               ('Casilla 1',list(SLOT_LABELS),'primary_menu',self._primary_changed),
               ('Casilla 2',secondary_options('Pasado'),'secondary_menu',self._secondary_changed),
               ('Verbos a evaluar',['10','20','50','Todos','Personalizado'],'quantity_menu',self._quantity_preset)]
        for index,(title,values,attr,callback) in enumerate(specs):
            if index>=2:index+=1  # La celda del interruptor sustituye al antiguo menú.
            row,col=divmod(index,2)
            box=ctk.CTkFrame(grid,fg_color='transparent');box.grid(row=row,column=col,sticky='ew',
                padx=(0,8) if col==0 else (8,0),pady=(0,14))
            label(box,title,bold=True,color=theme.TEXT_SECONDARY).pack(anchor='w',pady=(0,6))
            control=menu(box,values,callback);control.pack(fill='x');setattr(self,attr,control)
            if attr in ('primary_menu','secondary_menu'):
                self._field_boxes.append((box,dict(row=row,column=col,sticky='ew',
                    padx=(0,8) if col==0 else (8,0),pady=(0,14))))
        self.primary_menu.set('Pasado');self.secondary_menu.set('Participio')
        self.quantity_menu.set('Personalizado')
        self._initial_quantity=True
        self.quantity_control=QuantityControl(inner,self._count_edited)
        self.quantity_control.pack(fill='x',pady=(0,10))
        switches=ctk.CTkFrame(inner,fg_color='transparent');switches.pack(fill='x',pady=(0,12))
        self.sudden_death_switch=ctk.CTkSwitch(switches,text='Muerte súbita',font=font(12),progress_color=theme.ACCENT_BLUE)
        self.sudden_death_switch.pack(side='left',padx=(0,18))
        self.timer_verb_switch=ctk.CTkSwitch(switches,text='10 segundos por pregunta',font=font(12),progress_color=theme.ACCENT_BLUE)
        self.timer_verb_switch.pack(side='left')
        label(inner,'Modo completo incluye significado, gerundio, pasado y participio. Desactívalo para elegir uno o dos campos; «Ninguna» deja solo la Casilla 1.',
              12,color=theme.TEXT_SECONDARY,wraplength=740).pack(fill='x')
        self.verb_feedback=label(inner,'',12,color=theme.TEXT_SECONDARY,wraplength=740)
        self.verb_feedback.pack(fill='x',pady=(8,12))
        self.start_button=button(inner,'Iniciar examen de verbos',self.start_exam)
        self.start_button.pack(fill='x')
        self.preview_table=PagedTable(parent,'Muestrario de verbos',
            ['Infinitivo','Pasado','Participio','Gerundio','Significado','Tipo / bloque'],weights=[3,3,3,3,5,2],
            column_widths=[125,125,135,135,200,115],expanded=True,speak=self.app.speak,audio_columns=(0,1,2,3),
            search_command=self._apply_filters,search_placeholder='Buscar infinitivo, forma verbal o significado…')
        self.preview_table.pack(fill='x');self.search_var=self.preview_table.search_var

    def _mode_changed(self,value):
        complete=value=='Modo Completo'
        self.eval_mode.set(value)
        if complete:self.complete_switch.select()
        else:self.complete_switch.deselect()
        for box,geometry in self._field_boxes:
            if complete:box.grid_forget()
            else:box.grid(**geometry)
        for control in (self.primary_menu,self.secondary_menu):control.configure(state='disabled' if complete else 'normal')
        self._update_count()

    def _complete_toggled(self):
        self._mode_changed('Modo Completo' if self.complete_switch.get() else 'Personalizado')

    def _switch_mode(self,mode):
        super()._switch_mode(mode)
        if mode in ('config','results') and hasattr(self,'quantity_menu'):
            self.quantity_menu.set('Personalizado')
            if mode=='config':self._mode_changed('Personalizado')

    def _primary_changed(self,value):
        options=secondary_options(value);previous=self.secondary_menu.get()
        self.secondary_menu.configure(values=options)
        self.secondary_menu.set(previous if previous in options else 'Ninguna')
        self.eval_mode.set('Personalizado');self._update_count()

    def _secondary_changed(self,_value):
        self.eval_mode.set('Personalizado');self._update_count()

    def _fields(self):
        if self.eval_mode.get()=='Modo Completo':return VERB_MODES['Modo Completo']
        return selected_fields(self.primary_menu.get(),self.secondary_menu.get())

    def refresh_data(self):
        try:
            self.all_verbs=load_verbs()
            options=['Todos']+sorted({v['block'] for v in self.all_verbs}|{'Bloque 1','Bloque 2'},key=lambda value:int(value.split()[-1]))
            previous=self.block_menu.get();self.block_menu.configure(values=options)
            self.block_menu.set(previous if previous in options else 'Todos');self._apply_filters()
        except (OSError,ValueError,TypeError) as error:
            self.all_verbs,self.filtered_verbs=[],[];self.preview_table.set_rows([])
            self.quantity_control.set_total(0);self.start_button.configure(state='disabled')
            self.verb_feedback.configure(text=f'No se pudo cargar el catálogo: {error}',text_color=theme.ACCENT_RED)

    def _apply_filters(self,*_):
        self.filtered_verbs=filter_verbs(self.all_verbs,self.verb_type_selector.get(),self.block_menu.get(),self.search_var.get())
        self.quantity_control.set_total(len(self.filtered_verbs))
        if self._initial_quantity and self.filtered_verbs:
            self._initial_quantity=False
            self.quantity_control.set(min(10,len(self.filtered_verbs)))
        self._quantity_preset(self.quantity_menu.get())
        self.preview_table.set_rows([(v['infinitive'],v['past_simple'],v['past_participle'],v['gerund'],v['translation'],
                                     f"{v['type']}\n{v['block']}") for v in self.filtered_verbs],
            audio_texts=[(v['infinitive'],v['past_simple'],v['past_participle'],v['gerund']) for v in self.filtered_verbs])

    def _quantity_preset(self,value):
        if value!='Personalizado':
            self.quantity_control.set(len(self.filtered_verbs) if value=='Todos' else min(int(value),len(self.filtered_verbs)))
        self._update_count()

    def _count_edited(self):
        self.quantity_menu.set('Personalizado');self._update_count()

    def _selected_count(self):
        return self.quantity_control.get() if self.filtered_verbs else 0

    def _update_count(self):
        try:
            count=self._selected_count();questions=count*len(self._fields())
        except ValueError as error:
            message=self.quantity_control.validation_message or str(error)
            self.verb_feedback.configure(text=message,text_color=theme.TEXT_SECONDARY if self.quantity_control.editing else theme.ACCENT_RED)
            self.start_button.configure(state='disabled');return
        self.verb_feedback.configure(text=f'{len(self.filtered_verbs)} verbos disponibles · {count} verbos / {questions} preguntas. La búsqueda también filtra el examen.',
                                      text_color=theme.TEXT_SECONDARY)
        self.start_button.configure(state='normal' if count and not self._preparing else 'disabled')

    def start_exam(self):
        self._apply_filters()
        if not self.filtered_verbs:return
        try:
            selected = random.sample(self.filtered_verbs, self._selected_count())
            fields = self._fields()
        except ValueError as error:
            self.verb_feedback.configure(text=str(error), text_color=theme.ACCENT_RED)
            return
        mode, candidates = self.eval_mode.get(), list(self.all_verbs)
        answer_mode = self.test_mode.get()
        self.prepare_exam(lambda: build_verb_questions(selected, mode, candidates, fields=fields,
                                                      include_options=answer_mode == 'Opción Múltiple'),
                          answer_mode, timer=self.timer_verb_switch.get(),
                          sudden_death=self.sudden_death_switch.get())

    def _start_verbs_action(self):self.start_exam()

    def _import_pdf_action(self):
        if self.app.jobs.busy('catalog_write'):
            return
        path = filedialog.askopenfilename(parent=self.winfo_toplevel(), title="Seleccionar PDF de verbos", initialdir=PDFS_DIR,
                                          filetypes=[("Archivos PDF", "*.pdf")])
        if not path:
            return
        def ready(records):
            self.refresh_data()
            self.app.refresh_dashboard()
            self.verb_feedback.configure(text=f'Importación terminada: {len(records)} verbos.', text_color=theme.TEXT_SECONDARY)
        self.app.run_background('catalog_write', lambda: parse_verbs_pdf(path), ready,
                                self.verb_feedback, control=self.import_button, message='Importando verbos…')
