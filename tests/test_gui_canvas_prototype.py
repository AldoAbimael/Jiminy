"""Interacción del prototipo aislado; no importa ni cambia las vistas educativas."""
import sys
import json
import statistics
import time
import tkinter as tk
import unittest
from unittest.mock import Mock

from canvas_table_prototype import CanvasTablePrototype, Record, sample_records


class CanvasPrototypeTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.geometry('960x650+30+30')
        self.errors = []
        self.root.report_callback_exception = lambda *args: self.errors.append(str(args))
        self.speak = Mock()
        self.table = CanvasTablePrototype(self.root, sample_records(1000), speak=self.speak)
        self.table.pack(fill='both', expand=True)
        self.root.update()
        self.root.focus_force()

    def tearDown(self):
        self.root.destroy()
        self.assertFalse(self.errors, self.errors)

    def click(self, x, y):
        for event in ('<ButtonPress-1>', '<ButtonRelease-1>'):
            self.table.canvas.event_generate(event, x=round(x), y=round(y))
        self.root.update()

    def key(self, key, **kwargs):
        self.table.canvas.focus_set()
        self.table.canvas.event_generate(key, **kwargs)
        self.root.update()

    def test_click_audio_keyboard_copy_and_native_detail(self):
        t = self.table
        self.click(t.edges[1]-24, t.heights[1]/2)
        self.speak.assert_called_once_with('learn')
        self.key('<KeyPress-Down>')
        self.assertEqual(t.active, (1,0))
        self.key('<KeyPress-space>')
        self.assertEqual(self.speak.call_count, 2)
        self.key('<Control-a>')
        self.key('<Control-c>')
        self.assertEqual(self.root.clipboard_get(), t.lines[1][0])
        self.key('<KeyPress-Return>')
        self.assertIs(self.root.focus_get(), t.detail)
        self.assertEqual(t.detail.get(), t.page_rows[1].cells[0])
        t.detail.event_generate('<Escape>'); self.root.update()
        self.assertIs(self.root.focus_get(), t.canvas)

    def test_drag_selection_survives_scroll_without_selecting_recycled_row(self):
        t = self.table
        self.click(10, t.heights[1]/2)
        t.canvas.event_generate('<B1-Motion>', x=72, y=round(t.heights[1]/2))
        self.root.update()
        self.assertIsNotNone(t.selection)
        selected = t.selection
        self.key('<Control-c>')
        copied = self.root.clipboard_get()
        self.assertTrue(copied)
        t.scroll_pixels(0,500); self.root.update()
        self.assertEqual(t.selection, selected)
        t.scroll_pixels(0,-500); self.root.update()
        self.key('<Control-c>')
        self.assertEqual(self.root.clipboard_get(), copied)

    def test_filter_page_buttons_and_empty_results(self):
        t = self.table
        t.next.invoke(); self.root.update()
        self.assertEqual(t.page_rows[0].ident, 10)
        t.category.set('Irregular'); t.category_menu.event_generate('<<ComboboxSelected>>')
        self.root.update()
        self.assertEqual(len(t.filtered), 500)
        self.assertTrue(all(r.ident % 2 == 0 for r in t.page_rows))
        t.search_entry.insert(0, '00020'); t.search_entry.event_generate('<Return>')
        # Return targets the focused entry, as it does on a real keyboard.
        t.search_entry.focus_set(); t.search_entry.event_generate('<Return>'); self.root.update()
        self.assertEqual([r.ident for r in t.page_rows], [20])
        t.query.set('no existe'); t.apply_filter(); self.root.update()
        self.assertFalse(t.page_rows)
        self.assertIn('No hay registros', t.detail.get())
        self.assertIn('disabled', t.audio_button.state())

    def test_bounded_pool_reuse_large_data_and_horizontal_wheel(self):
        t = self.table
        t.page_size = 1000; t._reset_page(); self.root.update()
        count = len(t.canvas.find_all())
        for index in range(30):
            t.yview('moveto', (index%10)/10); self.root.update()
            self.assertLessEqual(len(t.pool), t.canvas.winfo_height()//64+2)
            self.assertFalse(t.canvas.winfo_children())
        self.assertLessEqual(len(t.canvas.find_all()), count+15)
        t.canvas.event_generate('<MouseWheel>', delta=-120, state=1); self.root.update()
        self.assertGreater(t.offset_x, 0)
        self.assertEqual(len(t.records),1000)

    def test_resize_scale_long_text_and_pending_callback_cleanup(self):
        t = self.table
        t.configure(height=480)  # No ocultar el método interno Frame._configure.
        long = 'palabra_muy_larga_'*20
        t.records = (Record(7,(long,'past','part','gerund','significado','Regular'),('audio','','','','','')),)
        t.filtered = t.records
        for scale, geometry in ((1,'650x450'),(1.25,'1050x700'),(1.5,'800x550'),(2,'700x500')):
            t.set_scale(scale); self.root.geometry(geometry); self.root.update()
            self.assertEqual(t.lines[0][0].replace('\n',''), long)
            self.assertGreater(t.heights[-1], 64*scale)
            t.yview('moveto',1); self.root.update()
            self.assertAlmostEqual(t.offset_y, max(0,t.heights[-1]-t.canvas.winfo_height()))
        t.request_render(); job = t.job
        t.destroy(); self.root.update()
        self.assertNotIn(job,self.root.tk.call('after','info'))

    def test_render_requests_coalesce_and_keyboard_does_not_trap_tab(self):
        t = self.table
        before = t.render_count
        for _ in range(100): t.scroll_pixels(0,1)
        self.root.update()
        self.assertEqual(t.render_count, before+1)
        self.key('<Tab>')
        self.assertIsNot(self.root.focus_get(), t.canvas)
        self.key('<KeyPress-Next>')
        self.assertEqual(t.page,1)

    def test_queued_wheel_latency_and_real_scrollbar_click(self):
        t = self.table
        t.page_size = 1000; t._reset_page(); self.root.update()
        timings = []
        def delivered(event):
            result = t._wheel(event)
            # Se registra después del render que solicita el manejador.
            self.root.after_idle(lambda:done.set(True))
            return result
        t.canvas.bind('<MouseWheel>',delivered)
        for _ in range(10):
            before = t.offset_y
            started = time.perf_counter()
            done = tk.BooleanVar(self.root,False)
            t.canvas.event_generate('<MouseWheel>',delta=-120,when='tail',x=20,y=20)
            self.root.wait_variable(done)
            timings.append((time.perf_counter()-started)*1000)
            self.assertGreater(t.offset_y,before)
        # Recorrido de eventos del scrollbar, no llamada directa a su comando.
        before = t.offset_y
        x,y = max(2,t.vbar.winfo_width()//2),t.vbar.winfo_height()-30
        t.vbar.event_generate('<ButtonPress-1>',x=x,y=y)
        t.vbar.event_generate('<ButtonRelease-1>',x=x,y=y)
        self.root.update()
        self.assertGreater(t.offset_y,before)
        print('CANVAS_WHEEL_EVENT_TO_IDLE_MS '+json.dumps({'samples':timings,
              'median':statistics.median(timings),'max':max(timings)}),flush=True)

    @unittest.skipUnless(sys.platform == 'win32','Entrada nativa disponible en Windows')
    def test_windows_native_audio_and_keyboard_selection(self):
        # Reutilizar la protección HWND y restauración del cursor del proyecto.
        import test_gui_dropdown_clicks as native
        self.app = self.root
        self.native_clicks = 0
        t = self.table
        native.DropdownClickTests.windows_click(self, t.canvas, round(t.edges[1]-24), round(t.heights[1]/2))
        self.speak.assert_called_once_with('learn')
        self.assertIs(self.root.focus_get(), t.canvas)
        import ctypes
        api = ctypes.WinDLL('user32', use_last_error=True)
        # El clic protegido anterior dejó el foco en nuestra ventana.
        api.keybd_event(0x28,0,0,0); api.keybd_event(0x28,0,2,0)  # Down
        self.root.update()
        self.assertEqual(t.active,(1,0))
        api.keybd_event(0x20,0,0,0); api.keybd_event(0x20,0,2,0)  # Space
        self.root.update()
        self.assertEqual(self.speak.call_count,2)
