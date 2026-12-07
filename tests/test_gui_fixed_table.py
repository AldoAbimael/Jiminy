"""Regresiones necesarias para la cuadrícula experimental, sin datos personales."""
import sys
import tkinter as tk
import unittest
from unittest.mock import Mock
from fixed_table_prototype import FixedPagedTable, records_for_comparison
from canvas_table_prototype import Record


class FixedTableTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk();self.root.geometry('1100x740+20+20')
        self.errors = []
        self.root.report_callback_exception = lambda *error:self.errors.append(str(error))
        self.speak = Mock()
        self.table = FixedPagedTable(self.root,records_for_comparison(),speak=self.speak)
        self.table.pack(fill='both',expand=True)
        self.root.update();self.root.focus_force()

    def tearDown(self):
        self.root.destroy()
        self.assertFalse(self.errors,self.errors)

    def geometry(self):
        return [(str(w),w.winfo_x(),w.winfo_y(),w.winfo_width(),w.winfo_height())
                for row in self.table.cells for w in row]

    def test_pages_reuse_widgets_and_geometry_and_skip_unchanged_data(self):
        t = self.table
        self.assertFalse(t.overflow,'No debe quedar el aviso transitorio de la geometría inicial.')
        before = self.geometry()
        for _ in range(15):
            t.change_page(1);self.root.update()
            self.assertEqual(self.geometry(),before)
            self.assertEqual([tuple(cell.get('1.0','end-1c') for cell in row) for row in t.cells],
                             [record.cells for record in t.page_rows])
        writes = t.data_writes
        t.render_page();self.root.update()
        self.assertEqual(t.data_writes,writes)
        self.assertEqual(len(t.cells),10)
        page=t.page;t.pack_forget();self.root.update();t.pack(fill='both',expand=True);self.root.update()
        self.assertEqual(t.page,page);self.assertEqual(self.geometry(),before)

    def test_filter_jump_empty_and_audio_follow_records(self):
        t = self.table
        t.page_entry.focus_set();t.page_var.set('3');t.page_entry.event_generate('<Return>');self.root.update()
        self.assertEqual(t.page_rows[0].ident,20)
        t.buttons[0][0].invoke();self.speak.assert_called_once_with('learn 20')
        t.category.set('Irregular');t.category_menu.event_generate('<<ComboboxSelected>>');self.root.update()
        self.assertEqual(len(t.filtered),50)
        t.query.set('no existe');t.search.focus_set();t.search.event_generate('<Return>');self.root.update()
        self.assertFalse(t.page_rows)
        self.assertEqual(t.buttons[0][0].cget('state'),'disabled')
        self.assertEqual(t.cells[0][0].get('1.0','end-1c'),'')
        t.category.set('Todos');t.query.set('099');t.apply_filter();self.root.update()
        self.assertEqual([r.ident for r in t.page_rows],[99])
        self.assertEqual(t.cells[1][0].get('1.0','end-1c'),'')
        self.assertEqual(t.buttons[1][0].cget('state'),'disabled')

    def test_keyboard_copy_details_and_focus_restoration(self):
        t = self.table;cell=t.cells[0][0]
        cell.focus_set();self.root.update()
        cell.event_generate('<Control-a>');cell.event_generate('<Control-c>');self.root.update()
        self.assertEqual(self.root.clipboard_get(),t.page_rows[0].cells[0])
        cell.event_generate('<Alt-Down>');self.root.update()
        self.assertIs(self.root.focus_get(),t.cells[1][0])
        t.cells[1][0].event_generate('<Control-space>');self.root.update()
        self.speak.assert_called_with('learn 1')
        t.cells[1][0].event_generate('<Return>');self.root.update()
        self.assertTrue(t.popup.winfo_ismapped())
        t.popup.event_generate('<Escape>');self.root.update()
        self.assertIsNone(t.popup)
        self.assertIs(self.root.focus_get(),t.cells[1][0])

    def test_wheel_does_not_move_or_change_records_and_destroy_cancels_jobs(self):
        t = self.table;before=self.geometry();writes=t.data_writes
        for delta in (120,-120,120,-240):
            t.cells[0][0].event_generate('<MouseWheel>',delta=delta);self.root.update()
        self.assertEqual(self.geometry(),before)
        self.assertEqual(t.data_writes,writes)
        t._queue_layout();job=t.job;t.destroy();self.root.update()
        self.assertNotIn(job,self.root.tk.call('after','info'))

    def test_resize_dpi_and_long_content_is_detected_and_available_in_detail(self):
        t = self.table
        long='Texto largo sin perder contenido. '*100
        t.filtered = (Record(1,('learn','past','part','gerund',long,'Regular'),('learn','','','','','')),)
        t.render_page()
        identities = [str(cell) for row in t.cells for cell in row]
        for scale,size in ((1,'1100x740'),(1.5,'800x550'),(2,'650x450')):
            t.set_scale(scale);self.root.geometry(size);self.root.update()
            self.assertIn((0,4),t.inspect_overflow())
            self.assertEqual([str(cell) for row in t.cells for cell in row],identities)
        t.select(0,4);t.open_detail();self.root.update()
        text=next(child for child in t.popup.winfo_children() if isinstance(child,tk.Text))
        self.assertEqual(text.get('1.0','end-1c'),long)

    @unittest.skipUnless(sys.platform=='win32','Clic nativo Windows')
    def test_windows_click_audio_and_text_selection(self):
        import test_gui_dropdown_clicks as native
        self.app=self.root;self.native_clicks=0
        control=self.table.buttons[2][1]
        native.DropdownClickTests.windows_click(self,control,control.winfo_width()//2,control.winfo_height()//2)
        self.speak.assert_called_once_with('learned 2')
        cell=self.table.cells[2][1]
        native.DropdownClickTests.windows_click(self,cell,8,8)
        self.assertIs(self.root.focus_get(),cell)
