"""Regresiones gr?ficas de la etapa 4; reutilizan el aislamiento de escritorio."""
import unittest
import json
from types import SimpleNamespace
from unittest.mock import patch

import customtkinter as ctk
from core import exam_engine, pdf_parser, profile_store, difficult_store
import test_gui_smoke as desktop
from gui.components.option_menu import popup_bounds
from gui.components.common import menu


class Stage4InteractionTests(unittest.TestCase):
    setUpClass = classmethod(desktop.DesktopInteractionTests.setUpClass.__func__)
    setUp = desktop.DesktopInteractionTests.setUp
    close_app = desktop.DesktopInteractionTests.close_app
    click = desktop.DesktopInteractionTests.click
    until = desktop.DesktopInteractionTests.until

    def start_one_question(self, module='verbs'):
        self.app.show_view(module); self.app.update()
        view = self.app.views['learning'].review if module == 'review' else self.app.views[module]
        if module == 'vocabulary':
            words = pdf_parser.load_vocabulary()
            question = exam_engine.build_vocabulary_questions(words[:1], words)[0]
        else:
            question = exam_engine.build_verb_questions(
                pdf_parser.load_verbs()[:1], fields=('past_simple',), include_options=True)[0]
        if module == 'review':
            question['source_module'] = 'verbs'
        view.start_session([question], 'Opción Múltiple')
        self.app.update()
        return view

    def test_exam_focus_hides_sidebar_blocks_navigation_and_confirms_exit(self):
        sidebar = self.app.sidebar
        view = self.start_one_question()
        completed = profile_store.load_profile()['stats']['completed_exams']
        view._submit_answer('respuesta sintética incorrecta')
        self.until(lambda: not self.app.answers.needs_delivery and not self.app.answers.pending)
        pending = difficult_store.pending_errors()
        self.assertEqual(len(pending), 1)
        self.assertIs(self.app.exam_view, view)
        self.assertFalse(sidebar.winfo_ismapped())
        self.assertTrue(view.exit_exam_button.winfo_ismapped())
        for destination in self.app.view_classes:
            self.app.show_view(destination)
            self.app.sidebar.nav_buttons[destination].invoke()
            self.assertEqual(self.app.active_view, 'verbs')
        self.assertEqual(self.app._focus_search(), 'break')
        self.assertEqual(self.app._page_shortcut(1), 'break')
        with patch('gui.views.exam_view.messagebox.askyesno', return_value=False) as confirm:
            view.exit_exam_button.invoke()
            self.assertEqual(view.current_mode, 'exam')
            self.assertFalse(sidebar.winfo_ismapped())
            confirm.assert_called_once()
        with patch('gui.views.exam_view.messagebox.askyesno', return_value=True):
            self.app._exit_exam_shortcut()
        self.app.update()
        self.assertEqual(view.current_mode, 'config')
        self.assertIsNone(self.app.exam_view)
        self.assertTrue(sidebar.winfo_ismapped())
        self.assertIs(self.app.sidebar, sidebar)
        self.assertEqual(difficult_store.pending_errors(), pending)
        self.assertEqual(profile_store.load_profile()['stats']['completed_exams'], completed)

    def test_all_exam_modules_restore_sidebar_on_completion(self):
        for module in ('vocabulary', 'verbs', 'review'):
            before = profile_store.load_profile()['stats']['completed_exams']
            view = self.start_one_question(module)
            view._submit_answer(view.questions[0]['correct_answer'])
            view._advance_to_next_question(); self.app.update()
            self.assertEqual(view.current_mode, 'results')
            self.assertTrue(view.stats_saved)
            self.assertTrue(self.app.sidebar.winfo_ismapped())
            self.assertIsNone(self.app.exam_view)
            self.assertEqual(profile_store.load_profile()['stats']['completed_exams'], before + 1)
            view.cancel_exam()

    def test_exam_dpi_resize_and_exit_preserve_sidebar_identity(self):
        sidebar = self.app.sidebar
        view = self.start_one_question()
        for size, scaling in (('1000x700', 1.5), ('1500x850', 1.0), ('1100x750', 1.25)):
            self.app.geometry(size); ctk.set_widget_scaling(scaling); self.app.update()
            self.assertFalse(sidebar.winfo_ismapped())
            self.assertTrue(view._parent_frame.winfo_ismapped())
            self.assertLessEqual(view.answer_card.winfo_rootx() + view.answer_card.winfo_width(),
                                 self.app.winfo_rootx() + self.app.winfo_width())
            self.assertEqual(view._stacked_exam, view._reverse_widget_scaling(view.exam_container.winfo_width()) < 880)
            self.assertLessEqual(view.exam_body.winfo_width(), round(view._apply_widget_scaling(1180)) + 2)
        view.cancel_exam(); self.app.update()
        self.assertIs(self.app.sidebar, sidebar)
        self.assertTrue(sidebar.winfo_ismapped())
        self.assertFalse(self.errors, self.errors)

    def test_failed_exam_render_restores_configuration_and_navigation(self):
        self.app.show_view('verbs'); self.app.update()
        view = self.app.views['verbs']
        with patch.object(view, '_render_current_question', side_effect=RuntimeError('render interrumpido')):
            with self.assertRaisesRegex(RuntimeError, 'render interrumpido'):
                view.start_session([{}], 'Escritura Libre')
        self.app.update()
        self.assertEqual(view.current_mode, 'config')
        self.assertTrue(self.app.sidebar.winfo_ismapped())
        self.assertIsNone(view.timer_id)
        self.assertIsNone(view.study_job)
        self.assertIsNone(self.app.exam_view)
        self.app.show_view('dashboard')
        self.assertEqual(self.app.active_view, 'dashboard')

    def test_hidden_view_cannot_start_exam_and_window_close_can_be_declined(self):
        view = self.start_one_question()
        session_id, questions = view.session_id, view.questions
        view.start_session([{}], 'Escritura Libre')
        self.assertEqual(view.session_id, session_id)
        self.assertIs(view.questions, questions)
        with patch('gui.views.exam_view.messagebox.askyesno', return_value=False):
            self.app._close_app()
        self.assertFalse(self.app.closed)
        self.assertIs(self.app.exam_view, view)
        view.cancel_exam()
        self.app.show_view('dashboard')
        view.start_session([{}], 'Escritura Libre')
        self.assertEqual(view.current_mode, 'config')
        self.assertIsNone(self.app.exam_view)

    def test_complete_switch_hides_fields_and_restores_individual_selections(self):
        self.app.show_view('verbs'); self.app.update()
        view = self.app.views['verbs']
        self.assertEqual(view.complete_switch.get(),0)
        self.assertEqual(view._fields(),('past_simple','past_participle'))
        self.assertEqual(view.test_mode.get(), 'Escritura Libre')
        self.assertTrue(all(box.winfo_manager() for box, _ in view._field_boxes))
        view.primary_menu.set('Gerundio'); view._primary_changed('Gerundio')
        view.secondary_menu.set('Significado'); view._secondary_changed('Significado')
        self.assertEqual(view._fields(), ('gerund', 'translation'))
        for _ in range(4):
            view.complete_switch.toggle(); self.app.update()
            self.assertEqual(view._fields(), exam_engine.VERB_MODES['Modo Completo'])
            self.assertEqual(view.primary_menu.cget('state'), 'disabled')
            self.assertTrue(all(not box.winfo_manager() for box, _ in view._field_boxes))
            ctk.set_widget_scaling(1.25); self.app.update()
            self.assertTrue(all(not box.winfo_manager() for box, _ in view._field_boxes))
            view.complete_switch.toggle(); self.app.update()
            self.assertEqual(view._fields(), ('gerund', 'translation'))
            self.assertTrue(all(box.winfo_manager() for box, _ in view._field_boxes))
        view.primary_menu.set('Ninguna'); view._update_count()
        self.assertEqual(view.start_button.cget('state'), 'disabled')
        with self.assertRaises(ValueError):view._fields()

    def test_custom_quantity_defaults_and_edits_survive_filters(self):
        self.app.show_view('verbs'); self.app.update()
        view = self.app.views['verbs']
        self.assertEqual(view.quantity_menu.get(), 'Personalizado')

        view.quantity_menu.set('20'); view._quantity_preset('20')
        view._apply_filters()
        self.assertEqual(view.quantity_menu.get(), '20')
        for invalid in ('', 'texto'):
            view.quantity_control.variable.set(invalid)
            view._apply_filters()
            self.assertEqual(view.quantity_control.variable.get(), invalid)
            self.assertEqual(view.start_button.cget('state'), 'disabled')
        for raw, expected in (('-1',1),('0',1),(str(len(view.all_verbs)+1),len(view.all_verbs))):
            view.quantity_control.variable.set(raw)
            view._apply_filters()
            self.assertEqual(view.quantity_control.get(),expected)
            self.assertEqual(view.start_button.cget('state'),'normal')
        view.quantity_control.variable.set('3')
        view.verb_type_selector.set('Regulares'); view._apply_filters()
        self.assertEqual(view.quantity_control.get(), 3)
        self.assertTrue(all(v['type'] == 'Regular' for v in view.filtered_verbs))
        view.quantity_menu.set('10'); view._quantity_preset('10')
        self.start_one_question()
        view.cancel_exam(); self.app.update()
        self.assertEqual(view.quantity_menu.get(), 'Personalizado')
        view.quantity_control.set(1)
        view.complete_switch.deselect(); view._complete_toggled()
        view.secondary_menu.set('Ninguna')
        view.start_exam(); self.until(lambda:view.current_mode == 'exam')
        self.assertEqual(len(view.questions), 1)
        self.assertIn(view.questions[0]['term'], {v['infinitive'] for v in view.filtered_verbs})
        view._submit_answer(view.questions[0]['correct_answer']); view._advance_to_next_question()
        self.app.update()
        self.assertEqual(view.current_mode, 'results')
        self.assertEqual(view.quantity_menu.get(), 'Personalizado')


    def test_tables_fit_center_and_keep_rows_audio_and_pagination_after_resize(self):
        measurements = []
        for module in ('vocabulary', 'verbs'):
            self.app.show_view(module); self.app.update()
            table = self.app.views[module].preview_table
            identities = [id(row['frame']) for row in table.row_pool]
            table.change_page(1)
            for size, scaling in (('1000x700', 1.0), ('1500x850', 1.25), ('1700x900', 1.0), ('1100x750', 1.5)):
                ctk.set_widget_scaling(scaling); self.app.geometry(size); self.app.update()
                self.assertEqual(table.page, 1)
                self.assertEqual(identities, [id(row['frame']) for row in table.row_pool])
                width = table.viewport.winfo_width()
                minimum = sum(round(table._apply_widget_scaling(v)) for v in table.column_widths)
                maximum = round(table._apply_widget_scaling(1180))
                self.assertEqual(table._total_width, max(minimum, min(width, maximum)))
                offset = table.viewport.coords(table._window_id)[0]
                self.assertAlmostEqual(offset, max(0, (width - table._total_width) // 2), delta=1)
                self.assertEqual(bool(table.horizontal_bar.winfo_manager()), width < minimum)
                header = [(box.winfo_x(), box.winfo_width()) for box in table.header['boxes']]
                self.assertEqual(header, [(box.winfo_x(), box.winfo_width()) for box in table.row_pool[0]['boxes']])
                measurements.append({'module':module,'window':size,'scaling':scaling,
                                     'viewport':width,'table':table._total_width,'offset':offset})
            for column, control in table.row_pool[0]['audios'].items():
                control.invoke()
                expected = table._audio_for(table.page * table.PAGE_SIZE, column)
                self.app.speak.assert_called_with(expected)
            table.search_var.set('a'); table._search_now(); self.app.update()
            self.assertEqual(table.page, 0)
        print('TABLE_STAGE4 ' + json.dumps(measurements), flush=True)
        self.assertFalse(self.errors, self.errors)

    def test_table_resize_callbacks_are_coalesced_and_cancelled_when_hidden(self):
        self.app.show_view('verbs'); self.app.update()
        table = self.app.views['verbs'].preview_table
        for width in range(600, 620):
            table._viewport_changed(SimpleNamespace(width=width))
        job = table.layout_job
        self.assertIsNotNone(job)
        self.assertIn(job, self.app.tk.splitlist(self.app.tk.call('after', 'info')))
        table.search_var.set('a')
        self.assertEqual(table.layout_job, job, 'Buscar no debe cancelar un ajuste de tamaño pendiente.')
        self.app.show_view('dashboard')
        self.assertIsNone(table.layout_job)
        self.assertIsNone(table.search_job)
        self.assertNotIn(job, self.app.tk.splitlist(self.app.tk.call('after', 'info')))
        self.app.show_view('verbs'); self.app.update()
        self.assertIsNone(table.layout_job)
        self.assertFalse(self.errors, self.errors)

    def test_unexpected_callback_restores_layout_and_keeps_recorded_errors(self):
        view = self.start_one_question()
        view._submit_answer('respuesta sintética incorrecta')
        self.until(lambda: not self.app.answers.needs_delivery and not self.app.answers.pending)
        before = difficult_store.pending_errors()
        self.assertEqual(len(before), 1)
        failure = RuntimeError('fallo simulado de interfaz')
        desktop.ModernEnglishApp.report_callback_exception(self.app, type(failure), failure, None)
        self.app.update()
        self.assertEqual(view.current_mode, 'config')
        self.assertIsNone(self.app.exam_view)
        self.assertTrue(self.app.sidebar.winfo_ismapped())
        self.assertEqual(difficult_store.pending_errors(), before)

    def test_dropdown_width_tracks_control_and_screen_placement(self):
        samples = []
        self.app.show_view('verbs'); self.app.update()
        control = self.app.views['verbs'].verb_type_selector
        for size, scaling in (('1000x700', 1.0), ('1500x850', 1.0), ('1100x750', 1.5)):
            ctk.set_widget_scaling(scaling); self.app.geometry(size); self.app.update()
            sample = []
            def capture():
                popup = control._popup
                sample.append({'control':control.winfo_width(),'popup':popup.winfo_width(),
                               'rect':(popup.winfo_rootx(),popup.winfo_rooty(),
                                       popup.winfo_rootx()+popup.winfo_width(),
                                       popup.winfo_rooty()+popup.winfo_height()),
                               'work_area':popup_bounds(control)})
                control.suspend_pending()
            self.app.after(100, capture)
            control._open_dropdown_menu()
            self.until(lambda:bool(sample))
            value = sample[0]
            print('DROPDOWN_SAMPLE ' + json.dumps(value), flush=True)
            self.assertEqual(value['popup'], value['control'])
            left, top, right, bottom = value['rect']
            wl, wt, wr, wb = value['work_area']
            self.assertGreaterEqual(left, wl)
            self.assertGreaterEqual(top, wt)
            self.assertLessEqual(right, wr)
            self.assertLessEqual(bottom, wb)
            samples.append(value)
        print('DROPDOWN_STAGE4 ' + json.dumps(samples), flush=True)

    def test_dropdown_keyboard_escape_mouse_selection_and_navigation_cleanup(self):
        self.app.show_view('verbs'); self.app.update()
        view = self.app.views['verbs']
        control = view.verb_type_selector
        bindings = self.app.bind('<Configure>')
        control._keyboard_open()
        self.app.update()
        control._listbox.event_generate('<Down>')
        control._listbox.event_generate('<Return>')
        self.app.update()
        self.assertEqual(control.get(), 'Regulares')
        self.assertTrue(all(v['type'] == 'Regular' for v in view.filtered_verbs))
        before = control.get()
        control._keyboard_open(); self.app.update()
        control._listbox.event_generate('<Escape>'); self.app.update()
        self.assertEqual(control.get(), before)
        control._keyboard_open(); self.app.update()
        box = control._listbox
        x, y, width, height = box.bbox(2)
        box.event_generate('<ButtonPress-1>', x=x+3, y=y+height//2)
        box.event_generate('<ButtonRelease-1>', x=x+3, y=y+height//2)
        self.app.update()
        self.assertEqual(control.get(), 'Irregulares')
        control._keyboard_open(); self.app.update()
        control._popup.event_generate('<ButtonPress-1>', x=-12, y=-12)
        self.app.update()
        self.assertIsNone(control._popup)
        self.assertEqual(control.get(), 'Irregulares')
        control._open_dropdown_menu()
        self.app.show_view('dashboard')
        self.until(lambda:self.app.active_view == 'dashboard')
        self.assertIsNone(control._popup)
        self.assertIsNone(control._focus_job)
        # Tkinter.unbind deja separadores vacíos, pero elimina el comando Tcl.
        self.assertEqual(self.app.bind('<Configure>').strip(), bindings.strip())
        self.assertIsNone(control._root_binding)
        self.assertFalse(self.errors, self.errors)

    def test_long_table_text_wraps_without_losing_cells_or_audio(self):
        self.app.show_view('verbs'); self.app.update()
        table = self.app.views['verbs'].preview_table
        values = ('counterrevolutionary'*4, 'walked / travelled', 'walked', 'walking',
                  'Una traducción de prueba con varias palabras. '*15, 'Regular\nBloque 1')
        identities = [id(row['frame']) for row in table.row_pool]
        table.set_rows([values], audio_texts=[('counterrevolutionary', 'walked', 'walked', 'walking')])
        self.app.update()
        for cell, value in zip(table.row_pool[0]['cells'], values):
            self.assertEqual(cell.cget('text'), value)
            self.assertGreaterEqual(cell.winfo_height() + 2, cell.winfo_reqheight())
        self.assertEqual(identities, [id(row['frame']) for row in table.row_pool])
        table.row_pool[0]['audios'][0].invoke()
        self.app.speak.assert_called_with('counterrevolutionary')

    def test_long_dropdown_is_bounded_scrollable_and_destroyed_cleanly(self):
        self.app.show_view('verbs'); self.app.update()
        values = ['Una opción muy larga ' * 30] + [f'Opción {i}' for i in range(40)]
        control = menu(self.app.views['verbs'].config_container, values)
        control.pack(fill='x'); self.app.update()
        control._open_dropdown_menu(); self.app.update()
        popup, box = control._popup, control._listbox
        self.assertEqual(box.get(0, 'end'), tuple(values))
        self.assertLessEqual(len(popup.winfo_children()), 3)
        self.assertLess(box.yview()[1], 1)
        self.assertLess(box.xview()[1], 1)
        box.see(len(values)-1)
        self.assertEqual(box.nearest(box.winfo_height()-1), len(values)-1)
        bounds = popup_bounds(control)
        self.assertLessEqual(popup.winfo_rootx()+popup.winfo_width(), bounds[2])
        self.assertLessEqual(popup.winfo_rooty()+popup.winfo_height(), bounds[3])
        control.destroy(); self.app.update()
        self.assertIsNone(control._popup)
        self.assertIsNone(control._focus_job)
        self.assertIsNone(control._root_binding)
        self.assertFalse(self.errors, self.errors)
