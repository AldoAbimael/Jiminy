"""Interacción de cantidades y entradas; ejecutar con run_isolated.py --gui."""
import json
import sys
import unittest
from unittest.mock import Mock

import customtkinter as ctk
from gui.components.quantity import QuantityControl

import test_gui_dropdown_clicks as dropdown


class QuantityInteractionTests(unittest.TestCase):
    setUpClass = classmethod(dropdown.DropdownClickTests.setUpClass.__func__)
    setUp = dropdown.DropdownClickTests.setUp
    close_app = dropdown.DropdownClickTests.close_app
    until = dropdown.DropdownClickTests.until
    show = dropdown.DropdownClickTests.show
    reveal = dropdown.DropdownClickTests.reveal
    windows_click = dropdown.DropdownClickTests.windows_click
    press_mouse = dropdown.DropdownClickTests.press_mouse
    open_by_click = dropdown.DropdownClickTests.open_by_click
    choose = dropdown.DropdownClickTests.choose

    def native_type(self, entry, digits):
        import ctypes
        from ctypes import wintypes
        api = ctypes.WinDLL('user32', use_last_error=True)
        api.GetFocus.restype = wintypes.HWND
        api.GetForegroundWindow.restype = wintypes.HWND
        api.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
        api.GetAncestor.restype = wintypes.HWND
        api.keybd_event.argtypes = (wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t)
        root = api.GetAncestor(self.app.winfo_id(), 2)
        state = {'tk_focus': str(self.app.focus_get()), 'native_focus': api.GetFocus(),
                 'foreground': api.GetForegroundWindow(), 'root': root,
                 'grab': str(self.app.grab_current())}
        print('ENTRY_FOCUS ' + json.dumps(state), flush=True)
        self.assertIs(self.app.focus_get(), entry._entry)
        self.assertEqual(api.GetAncestor(api.GetFocus(), 2), root)
        self.assertEqual(api.GetForegroundWindow(), root)
        def key(code):
            api.keybd_event(code, 0, 0, 0)
            api.keybd_event(code, 0, 2, 0)
        # Seleccionar, borrar y escribir mediante la cola de entrada de Windows.
        api.keybd_event(0x11, 0, 0, 0)
        key(0x41)
        api.keybd_event(0x11, 0, 2, 0)
        key(0x08)
        for digit in digits:
            key(ord(digit))
        self.app.update()
        self.assertEqual(entry.get(), digits)

    @unittest.skipUnless(sys.platform == 'win32', 'Interacción nativa de Windows.')
    def test_native_slider_then_entry_after_popup_and_exam_input(self):
        for module, attr in (('verbs', 'quantity_menu'), ('vocabulary', 'qty_mode')):
            view = self.show(module)
            self.choose(view, getattr(view, attr), 'Personalizado', native=True)
            count = view.quantity_control
            self.reveal(view, count)
            for fraction, value in ((.7, '12'), (.2, '3'), (.8, '21')):
                slider = count.slider._canvas
                self.windows_click(slider, int(slider.winfo_width()*fraction), slider.winfo_height()//2)
                self.assertEqual(count.get(), round(count.slider.get()))
                self.assertIsNone(self.app.grab_current())
                self.windows_click(count.entry._entry, 10, 10)
                self.native_type(count.entry, value)
                self.assertEqual(count.get(), int(value))
                self.assertEqual(round(count.slider.get()), int(value))
            count.set(1)
            view.test_mode.set('Escritura Libre')
            view.start_exam()
            self.until(lambda: view.current_mode == 'exam')
            self.reveal(view, view.entry_field)
            self.windows_click(view.entry_field._entry, 10, 10)
            self.native_type(view.entry_field, '123')
            view.cancel_exam(); self.app.update()
        self.assertFalse(self.errors, self.errors)

    @unittest.skipUnless(sys.platform == 'win32', 'Interacción nativa de Windows.')
    def test_native_entry_padding_accepts_focus_after_slider(self):
        view = self.show('verbs')
        count = view.quantity_control
        self.reveal(view, count)
        self.windows_click(count.slider._canvas, 100, 8)
        self.windows_click(count.entry._canvas, 3, count.entry.winfo_height()//2)
        self.native_type(count.entry, '17')

    def edit(self, count, value):
        # El escritorio puede haber activado otra aplicación entre subcasos.
        # No confundir una tecla sintética en segundo plano con un fallo Entry.
        if self.app.focus_get() is None:
            self.app.focus_force()
        count.entry.focus_set()
        self.app.update()
        count.entry.delete(0, 'end')
        count.entry.insert(0, value)
        self.app.update()

    def test_commit_limits_both_views_without_interrupting_partial_edits(self):
        for name in ('verbs', 'vocabulary'):
            view=self.show(name); count=view.quantity_control
            self.reveal(view,count)
            maximum=count.maximum
            self.edit(count,'')
            self.assertEqual(count.entry.get(),'')
            count.entry.insert(0,'1'); self.app.update()
            self.assertEqual(count.slider.get(),1)
            count.entry.insert('end','2'); self.app.update()
            self.assertEqual(count.entry.get(),'12')
            self.assertEqual(count.slider.get(),12)
            for raw, expected in ((str(maximum+100),maximum),('0',1),('-12',1),('9'*5000,maximum)):
                self.edit(count,raw)
                self.assertEqual(count.entry.get(),raw)
                self.assertTrue(count.editing)
                count.entry._entry.event_generate('<Return>'); self.app.update()
                self.assertEqual(count.get(),expected)
                self.assertEqual(count.slider.get(),expected)
                self.assertEqual(view._selected_count(),expected)
                self.assertEqual(view.start_button.cget('state'),'normal')
                self.assertFalse(count.validation_message)
            self.edit(count,str(maximum+1))
            view.start_button.focus_set(); self.app.update()
            self.assertEqual(count.get(),maximum)
            self.edit(count,'--2')
            count.entry._entry.event_generate('<Return>'); self.app.update()
            self.assertEqual(view.start_button.cget('state'),'disabled')

    def test_filters_reduce_maximum_and_keep_valid_counts_in_both_views(self):
        for name in ('verbs','vocabulary'):
            view=self.show(name); count=view.quantity_control
            control=view.quantity_menu if name=='verbs' else view.qty_mode
            control.set('Personalizado')
            count.set(count.maximum)
            if name=='verbs':
                view.verb_type_selector.set('Irregulares')
                view._apply_filters()
                available=len(view.filtered_verbs)
            else:
                value=view.specific_menu.cget('values')[-1]
                view.specific_menu.set(value); view._apply_filters()
                available=len(view.filtered_words)
            self.assertGreater(available,0)
            self.assertEqual(count.get(),available)
            self.assertEqual(count.slider.cget('to'),available)
            count.set(1); view._apply_filters()
            self.assertEqual(count.get(),1)
            view.search_var.set('zz-no-such-record-zz'); view._apply_filters()
            self.assertEqual(count.maximum,0)
            self.assertEqual(count.slider.get(),0)
            self.assertEqual(count.entry.cget('state'),'disabled')
            self.assertEqual(view.start_button.cget('state'),'disabled')
            self.assertIn('No hay elementos',count.validation_message)
            view.search_var.set(''); view._apply_filters()
            self.assertEqual(count.get(),1)
            self.assertEqual(view.start_button.cget('state'),'normal')

    def test_trace_cleanup_and_callback_count_are_bounded(self):
        view=self.show('verbs')
        calls=Mock()
        count=QuantityControl(view.config_container,command=calls)
        count.pack(); count.set_total(20); self.app.update()
        calls.assert_not_called()
        count.variable.set('99'); calls.assert_called_once()
        count.commit(); self.assertEqual(calls.call_count,2)
        self.assertEqual(count.get(),20)
        count._from_slider(5); self.assertEqual(calls.call_count,3)
        variable=count.variable
        count.destroy(); self.app.update()
        variable.set('7'); self.app.update()
        self.assertEqual(calls.call_count,3)
        self.assertFalse(variable.trace_info())
        self.assertFalse(self.errors,self.errors)

    def test_single_element_disables_slider_and_accepts_entry(self):
        view=self.show('verbs'); count=view.quantity_control
        count.set_total(1)
        self.assertEqual(count.get(),1)
        self.assertEqual(count.slider.cget('to'),1)
        self.assertEqual(count.slider.cget('state'),'disabled')
        count.variable.set('0'); count.commit()
        self.assertEqual(count.get(),1)

    def test_entry_margins_resize_dpi_disabled_and_exam_focus(self):
        view=self.show('verbs'); count=view.quantity_control
        for scale in (1.0,1.25,1.5):
            ctk.set_widget_scaling(scale); self.app.update()
            self.reveal(view,count)
            self.press_mouse(count.slider._canvas,100,8)
            self.press_mouse(count.entry._canvas,3,count.entry.winfo_height()//2)
            self.assertIs(self.app.focus_get(),count.entry._entry)
        count.entry.configure(state='disabled')
        count.slider.focus_set(); self.app.update()
        self.press_mouse(count.entry._canvas,3,10)
        self.assertIs(self.app.focus_get(),count.slider._canvas)
        self.assertFalse(self.errors,self.errors)

    def test_new_configuration_defaults_and_toggling_preserve_fields_and_response(self):
        view=self.show('verbs')
        self.assertEqual(view.complete_switch.get(),0)
        self.assertEqual(view.quantity_menu.get(),'Personalizado')
        self.assertEqual((view.primary_menu.get(),view.secondary_menu.get()),('Pasado','Participio'))
        self.assertTrue(all(box.winfo_manager() for box,_ in view._field_boxes))
        view.primary_menu.set('Gerundio'); view._primary_changed('Gerundio')
        view.secondary_menu.set('Significado'); view._secondary_changed('Significado')
        view.test_mode.set(view.test_mode.cget('values')[1])
        response=view.test_mode.get()
        for _ in range(3):
            view.complete_switch.toggle(); self.app.update()
            self.assertEqual(set(view._fields()),{'translation','gerund','past_simple','past_participle'})
            self.assertTrue(all(not box.winfo_manager() for box,_ in view._field_boxes))
            view.complete_switch.toggle(); self.app.update()
            self.assertEqual(view._fields(),('gerund','translation'))
            self.assertTrue(all(box.winfo_manager() for box,_ in view._field_boxes))
            self.assertEqual(view.test_mode.get(),response)
        # El cambio de vista no es una nueva configuración y respeta la edición.
        view.complete_switch.toggle()
        self.show('dashboard'); self.show('verbs')
        self.assertEqual(view.complete_switch.get(),1)
        view.quantity_control.set(1); view.start_exam()
        self.until(lambda:view.current_mode=='exam')
        self.assertEqual(len(view.questions),4)
        view.cancel_exam(); self.app.update()
        self.assertEqual(view.complete_switch.get(),0)
        self.assertEqual(view._fields(),('gerund','translation'))
        self.assertEqual(view.test_mode.get(),response)
        self.assertEqual(view.quantity_menu.get(),'Personalizado')
