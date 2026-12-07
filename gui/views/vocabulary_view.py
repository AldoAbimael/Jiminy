"""Vocabulario: filtros de lección, cantidad sincronizada y muestrario buscable."""
import random
from tkinter import filedialog

import customtkinter as ctk

from core.answer_utils import normalize_answer
from core.exam_engine import build_vocabulary_questions
from core.pdf_parser import (GENERAL_RANGES, PDFS_DIR, filter_vocabulary, lesson_label,
                             load_vocabulary,
                             specific_lesson_options, word_lessons)
from core.catalog_actions import import_vocabulary, sync_vocabulary
from gui import theme
from gui.views.exam_view import ExamView
from gui.widgets import PagedTable, QuantityControl, button, card, font, label, menu, page_header, parse_count


class VocabularyView(ExamView):
    def __init__(self,master,app_controller,**kwargs):
        super().__init__(master,app_controller,'vocabulary','Vocabulario',**kwargs)
        self.all_words,self.filtered_words=[],[]
        self.selected_book='Libro 1'
        self._build_config_mode()
        self.refresh_data()

    def _build_config_mode(self):
        parent=self.config_container
        page_header(parent,'Vocabulario en inglés','Selecciona tus lecciones, ajusta la cantidad y comienza.').pack(fill='x',pady=(0,16))
        actions=ctk.CTkFrame(parent,fg_color='transparent')
        actions.pack(fill='x',pady=(0,14))
        self.import_button=button(actions,'Importar PDF',self._import_pdf_action)
        self.import_button.pack(side='left',padx=(0,8))
        self.sync_button=button(actions,'Sincronizar PDF',self._sync_pdfs_action)
        self.sync_button.pack(side='left')
        self.book_tab_selector=ctk.CTkSegmentedButton(parent,values=['Libro 1','Libro 2','Libro 3','Extra'],
            selected_color=theme.ACCENT_BLUE,selected_hover_color=theme.ACCENT_BLUE_HOVER,
            unselected_color=theme.BG_INNER,unselected_hover_color=theme.BG_INNER,
            text_color=theme.TEXT_INNER,height=42,font=font(),command=self._on_book_tab_selected)
        self.book_tab_selector.set('Libro 1')
        self.book_tab_selector.pack(fill='x',pady=(0,16))
        panel=card(parent);panel.pack(fill='x',pady=(0,18))
        inner=ctk.CTkFrame(panel,fg_color='transparent');inner.pack(fill='x',padx=20,pady=18)
        label(inner,'Configurar examen',18,True).pack(anchor='w',pady=(0,14))
        controls=ctk.CTkFrame(inner,fg_color='transparent');controls.pack(fill='x')
        controls.grid_columnconfigure((0,1),weight=1,uniform='filters')
        specs=[('Rango general',GENERAL_RANGES,'range_menu',self._on_range_changed),
               ('Filtro específico',specific_lesson_options(GENERAL_RANGES[0]),'specific_menu',lambda _:self._apply_filters()),
               ('Cantidad de palabras',['Todas (100%)','Mitad (50%)','Personalizado'],'qty_mode',self._quantity_preset),
               ('Modalidad de respuesta',['Opción Múltiple','Escritura Libre'],'test_mode',None)]
        for index,(title,values,attr,callback) in enumerate(specs):
            row,column=divmod(index,2)
            box=ctk.CTkFrame(controls,fg_color='transparent')
            box.grid(row=row,column=column,sticky='ew',padx=(0,8) if column==0 else (8,0),pady=(0,14))
            label(box,title,bold=True,color=theme.TEXT_SECONDARY).pack(anchor='w',pady=(0,6))
            control=menu(box,values,callback);control.pack(fill='x');setattr(self,attr,control)
        self.quantity_control=QuantityControl(inner,self._count_edited)
        self.quantity_control.pack(fill='x',pady=(0,10))
        self.custom_count_var=self.quantity_control.variable
        self.count_label=label(inner,'',12,color=theme.TEXT_SECONDARY,wraplength=720)
        self.count_label.pack(fill='x')
        self.status_feedback=label(inner,'',12,color=theme.ACCENT_EMERALD,wraplength=720)
        self.status_feedback.pack(fill='x',pady=(6,12))
        self.start_button=button(inner,'Iniciar examen de vocabulario',self.start_exam)
        self.start_button.pack(fill='x')
        self.preview_table=PagedTable(parent,'Muestrario de palabras',['Inglés','Significado','Categoría','Lección'],
            weights=[3,5,2,2],column_widths=[175,240,120,110],expanded=True,speak=self.app.speak,audio_columns=(0,),badge_column=2,
            search_command=lambda _:self._apply_filters(),search_placeholder='Buscar palabra, significado o categoría…')
        self.preview_table.pack(fill='x')
        self.search_var=self.preview_table.search_var

    def refresh_data(self):
        try:
            self.all_words=load_vocabulary();self._apply_filters()
        except (OSError,ValueError,TypeError,KeyError) as error:
            self.all_words,self.filtered_words=[],[]
            self.preview_table.set_rows([]);self.quantity_control.set_total(0)
            self.start_button.configure(state='disabled')
            self.status_feedback.configure(text=f'No se pudo cargar el vocabulario: {error}',text_color=theme.ACCENT_RED)

    def _on_book_tab_selected(self,choice):
        self.selected_book=choice
        state='normal' if choice=='Libro 1' else 'disabled'
        self.range_menu.configure(state=state);self.specific_menu.configure(state=state)
        self._apply_filters()

    def _on_range_changed(self,choice):
        options=specific_lesson_options(choice)
        self.specific_menu.configure(values=options);self.specific_menu.set(options[0]);self._apply_filters()

    def _apply_filters(self):
        if self.selected_book=='Libro 1':
            words=filter_vocabulary(self.all_words,self.range_menu.get(),self.specific_menu.get())
        else:words=[word for word in self.all_words if word.get('book')==self.selected_book]
        query=normalize_answer(self.search_var.get())
        self.filtered_words=[word for word in words if not query or query in normalize_answer(' '.join(
            str(word.get(key,'')) for key in ('word','translation','category')))]
        self.quantity_control.set_total(len(self.filtered_words))
        self._quantity_preset(self.qty_mode.get())
        self.preview_table.set_rows([(w['word'],w['translation'],w.get('category',''),lesson_label(w))
                                    for w in self.filtered_words],audio_texts=[w['word'] for w in self.filtered_words])
        message=f'{len(self.filtered_words)} palabras disponibles. La búsqueda también filtra el examen.'
        if any(len(word_lessons(w))>1 for w in self.filtered_words):
            message+=' La fuente agrupa algunas lecciones en parejas.'
        self.status_feedback.configure(text=message,text_color=theme.TEXT_SECONDARY)

    def _quantity_preset(self,value):
        total=len(self.filtered_words)
        if value!='Personalizado':
            self.quantity_control.set(max(1,total//2) if value.startswith('Mitad') and total else total)
        self._update_count()

    def _count_edited(self):
        self.qty_mode.set('Personalizado');self._update_count()

    def _selected_count(self):
        total=len(self.filtered_words)
        if not total:return 0
        if self.qty_mode.get().startswith('Mitad'):return max(1,total//2)
        if self.qty_mode.get()=='Personalizado':return parse_count(self.custom_count_var.get(),total)
        return total

    def _update_count(self):
        try:count=self._selected_count()
        except ValueError as error:
            self.count_label.configure(text=self.quantity_control.validation_message or str(error),
                text_color=theme.TEXT_SECONDARY if self.quantity_control.editing else theme.ACCENT_RED)
            self.start_button.configure(state='disabled');return
        self.count_label.configure(text=f'Examen: {count} palabras · Preguntas y alternativas en orden aleatorio.',text_color=theme.TEXT_SECONDARY)
        self.start_button.configure(state='normal' if count and not self._preparing else 'disabled')

    def start_exam(self):
        self._apply_filters()
        if not self.filtered_words:return
        try:count=self._selected_count()
        except ValueError:self._update_count();return
        words = random.sample(self.filtered_words, count)
        candidates = list(self.all_words)
        answer_mode = self.test_mode.get()
        self.prepare_exam(lambda: build_vocabulary_questions(words, candidates,
                                                             include_options=answer_mode == 'Opción Múltiple'), answer_mode)

    def _start_exam_action(self):self.start_exam()

    def _sync_pdfs_action(self):
        def ready(words):
            self.refresh_data()
            self.app.refresh_dashboard()
            self.status_feedback.configure(text=f'Sincronización terminada: {len(words)} palabras.', text_color=theme.TEXT_SECONDARY)
        self.app.run_background('catalog_write', sync_vocabulary, ready, self.status_feedback,
                                control=self.sync_button, message='Sincronizando PDF…')

    def _import_pdf_action(self):
        if self.app.jobs.busy('catalog_write'):
            return
        source = filedialog.askopenfilename(title="Seleccionar vocabulario PDF", parent=self.winfo_toplevel(),
                                            initialdir=PDFS_DIR, filetypes=[("PDF", "*.pdf")])
        if not source:
            return
        def ready(words):
            self.refresh_data()
            self.app.refresh_dashboard()
            self.status_feedback.configure(text=f'Importación terminada: {len(words)} palabras disponibles.', text_color=theme.TEXT_SECONDARY)
        self.app.run_background('catalog_write', lambda: import_vocabulary(source), ready,
                                self.status_feedback, control=self.import_button, message='Importando vocabulario…')
