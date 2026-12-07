"""Regresiones de la v4; controladores y API real de CTk sin servidor gráfico."""
import ast
import inspect
import random
import textwrap
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import customtkinter as ctk
from core.achievements import achievement_status, best_streak
from core.exam_engine import build_verb_choices, build_verb_questions, VERB_MODES
from core.profile_store import default_profile
from gui import theme
from gui.animations import mix_hex
from gui.sidebar import NAV_ITEMS
from gui.widgets import PagedTable, QuantityControl
from test_flow import Widget


class LayoutLogicTests(unittest.TestCase):
    def table(self, rows, audio=None):
        pool = [{'frame': Widget(), 'cells': [Widget() for _ in range(4)],
                 'audios': {i: Widget() for i in range(4)} if audio else {}, 'signature': None} for _ in range(10)]
        table = SimpleNamespace(PAGE_SIZE=10, page=0, rows=rows, row_colors=[], title='Tabla',
            title_label=Widget(), page_label=Widget(), page_var=Widget('1'), page_entry=Widget(),
            page_feedback=Widget(), previous_button=Widget(), next_button=Widget(),
            row_pool=pool, empty_label=Widget(), badge_column=None, audio_texts=audio or [],
            audio_columns=(0, 1, 2, 3), speak=lambda _: None, header={"height": 48},
            viewport=Widget(), _total_width=600, _row_height=lambda values: 64, _paint_row=lambda row: None)
        table.render=lambda: PagedTable.render(table)
        table._audio_for=lambda i, c: PagedTable._audio_for(table, i, c)
        return table

    def test_page_entry_jumps_and_rejects_invalid_targets(self):
        table=self.table([(i,) for i in range(23)])
        table.page_var.set('3')
        self.assertEqual(PagedTable.jump_to_page(table), 'break')
        self.assertEqual(table.page, 2)
        self.assertEqual(sum(row['frame'].visible for row in table.row_pool), 3)
        for value in ('0', '4', 'abc', '-1', '2.5', ''):
            table.page_var.set(value)
            PagedTable.jump_to_page(table)
            self.assertEqual(table.page, 2)
            self.assertTrue(table.page_feedback.options['text'])
        table.page_var.set('1'); PagedTable.jump_to_page(table)
        self.assertEqual(table.page, 0)
        self.assertEqual(table.page_feedback.options['text'], '')

    def test_four_audio_commands_follow_the_current_page(self):
        forms=[tuple(f'{name}-{i}' for name in ('base','past','participle','gerund')) for i in range(13)]
        table=self.table(forms, forms)
        spoken=[]; table.speak=spoken.append
        table.render()
        first_ids=[id(row) for row in table.row_pool]
        for control in table.row_pool[0]['audios'].values(): control.options['command']()
        self.assertEqual(spoken, list(forms[0]))
        table.page=1; table.render(); spoken.clear()
        for control in table.row_pool[0]['audios'].values(): control.options['command']()
        self.assertEqual(spoken, list(forms[10]))
        self.assertEqual(first_ids, [id(row) for row in table.row_pool])
        self.assertEqual(sum(row['frame'].visible for row in table.row_pool), 3)

    def test_quantity_slider_and_entry_are_bidirectional_without_recursive_callbacks(self):
        # Tcl variables execute real write traces without loading the Tk display subsystem.
        control=QuantityControl.__new__(QuantityControl)
        control.maximum=0; control._updating=False
        control.variable=tk.StringVar(master=tk.Tcl(), value='10')
        control.slider=Widget(); control.entry=Widget(); control.limit_label=Widget()
        calls=[]; control.command=lambda: calls.append(control.variable.get())
        control.variable.trace_add('write', control._from_entry)
        control.set_total(30)
        control._from_slider(17.3)
        self.assertEqual(control.variable.get(), '17')
        self.assertEqual(control.slider.value, 17)
        self.assertEqual(calls, ['17'])
        control.variable.set('23')
        self.assertEqual(control.slider.value, 23)
        self.assertEqual(calls, ['17','23'])
        control.variable.set('99')
        with self.assertRaises(ValueError): control.get()
        self.assertEqual(control.slider.value, 23)
        control.set_total(0)
        self.assertEqual(control.entry.options['state'], 'disabled')
        control.set_total(1); control.set(1)
        self.assertEqual(control.get(), 1)
        self.assertEqual(control.slider.options['state'], 'disabled')

    def test_navigation_has_exactly_six_destinations_in_order(self):
        self.assertEqual([key for key, _ in NAV_ITEMS],
                         ['dashboard', 'vocabulary', 'verbs', 'grammar', 'learning', 'settings'])


class CTkCompatibilityTests(unittest.TestCase):
    def tearDown(self): theme.select_theme('Dark Navy')

    def test_actual_segmented_configure_rejects_border_but_theme_never_passes_it(self):
        widget=ctk.CTkSegmentedButton.__new__(ctk.CTkSegmentedButton)
        widget._buttons_dict={}; widget._current_value='Libro 1'
        widget._bg_color='transparent'; widget._border_color=theme.BORDER_COLOR
        fields={'fg_color':theme.BG_CARD, 'selected_color':theme.ACCENT_BLUE,
            'selected_hover_color':theme.ACCENT_BLUE_HOVER, 'unselected_color':theme.BG_INNER,
            'unselected_hover_color':theme.BG_INNER, 'text_color':theme.TEXT_INNER,
            'text_color_disabled':theme.INPUT_PLACEHOLDER}
        for key,value in fields.items(): setattr(widget, '_sb_'+key, value)
        widget.winfo_children=lambda: []
        self.assertEqual(widget.cget('border_color'), theme.BORDER_COLOR)
        with self.assertRaises(ValueError): widget.configure(border_color=theme.BORDER_COLOR)
        with patch.object(ctk, 'set_appearance_mode'):
            for name in theme.PALETTES:
                theme.select_theme(name)
                theme.apply_to_tree(widget, ctk)
                self.assertEqual(widget.cget('fg_color'), theme.BG_CARD)
                self.assertEqual(widget.cget('selected_color'), theme.ACCENT_BLUE)
                self.assertEqual(widget._current_value, 'Libro 1')

    def test_every_theme_property_is_supported_by_installed_ctk_configure(self):
        # Read accepted keyword pops from the actual installed widget implementation.
        def consumed(cls):
            source=ast.parse(textwrap.dedent(inspect.getsource(cls.configure)))
            return {node.args[0].value for node in ast.walk(source) if isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute) and node.func.attr=='pop'
                    and isinstance(node.func.value, ast.Name) and node.func.value.id=='kwargs'
                    and node.args and isinstance(node.args[0], ast.Constant)}
        for name, properties in theme.WIDGET_COLORS.items():
            cls=getattr(ctk, name, None)
            if cls is None: continue
            chain=[cls] if name=='CTkSegmentedButton' else list(cls.__mro__)
            if name=='CTkScrollableFrame': chain += list(ctk.CTkFrame.__mro__)
            accepted=set()
            for parent in chain:
                if parent.__module__.startswith('customtkinter') and 'configure' in parent.__dict__:
                    accepted |= consumed(parent)
            self.assertFalse(set(properties)-accepted, (name, set(properties)-accepted))

    def test_required_palettes_match_each_surface(self):
        roles=('BG_MAIN','BG_SIDEBAR','BG_HEADER','BG_CARD','BG_TABLE','BG_OPTION','ENTRY_BG','ACCENT_BLUE')
        for name, values in {
            'Tema Morado':('#3d0075','#5b0fb0','#742de1','#7c3fc1','#9c7fd9','#9c7fd9','#d2c3ea','#d2c3ea'),
            'Tema Oscuro Alternativo':('#212a33','#3a3d44','#02adb5','#5ce1e6','#5ce1e6','#efefef','#efefef','#efefef'),
        }.items():
            theme.select_theme(name)
            self.assertEqual(tuple(getattr(theme, role) for role in roles), values)
        theme.select_theme('Dark Navy'); self.assertEqual(theme.BG_MAIN, '#0F172A')

    def test_text_contrast_on_all_main_surfaces(self):
        def light(hex_value):
            rgb=[int(hex_value[i:i+2],16)/255 for i in (1,3,5)]
            linear=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in rgb]
            return sum(a*b for a,b in zip(linear,(.2126,.7152,.0722)))
        for name,palette in theme.PALETTES.items():
            for foreground,background in [('TEXT_PRIMARY','BG_MAIN'),('TEXT_CARD','BG_CARD'),
                    ('TEXT_INNER','BG_TABLE'),('HEADER_TEXT','BG_HEADER'),('INPUT_TEXT','ENTRY_BG')]:
                a,b=sorted([light(palette[foreground]),light(palette[background])])
                self.assertGreaterEqual((b+.05)/(a+.05),4.5,(name,foreground,background))

    def test_hover_interpolation_clamps_and_preserves_endpoints(self):
        self.assertEqual(mix_hex('#000000','#ffffff',0), '#000000')
        self.assertEqual(mix_hex('#000000','#ffffff',.5), '#808080')
        self.assertEqual(mix_hex('#000000','#ffffff',2), '#ffffff')


class ExamAndAchievementTests(unittest.TestCase):
    def test_only_complete_and_custom_modes_generate_expected_fields(self):
        self.assertEqual(set(VERB_MODES), {'Modo Completo','Personalizado'})
        verb=dict(infinitive='write',past_simple='wrote',past_participle='written',
                  gerund='writing',translation='escribir')
        self.assertEqual(len(build_verb_questions([verb])), 4)
        self.assertEqual(len(build_verb_questions([verb], 'Personalizado', fields=('gerund',))), 1)

    def test_own_verb_confusions_and_related_family_are_combined(self):
        first=dict(infinitive='write',past_simple='wrote',past_participle='written',gerund='writing',type='Irregular')
        other=dict(infinitive='ride',past_simple='rode',past_participle='ridden',type='Irregular')
        result=build_verb_choices(first,'past_simple',[first, other],random.Random(1))
        self.assertEqual(set(result), {'wrote','written','writed','rode'})
        result2=build_verb_choices(first,'past_simple',[first, other],random.Random(3))
        self.assertNotEqual(result,result2)

    def test_achievements_unlock_from_real_history_and_survive_a_broken_current_streak(self):
        profile=default_profile()
        self.assertFalse(any(a['unlocked'] for a in achievement_status(profile)))
        profile['stats'].update(completed_exams=10,correct_answers=100,study_seconds=3600)
        profile['daily_study']={'2020-01-01':60,'2020-01-02':60,'2020-01-03':60,'2020-01-04':59}
        profile['exam_history']=[{'accuracy':90,'total':10}]
        self.assertEqual(best_streak(profile), 3)
        self.assertTrue(all(a['unlocked'] for a in achievement_status(profile)))
        profile['exam_history']=[{'accuracy':100,'total':1}]
        precision=next(a for a in achievement_status(profile) if a['id']=='precision')
        self.assertFalse(precision['unlocked'])


if __name__ == '__main__': unittest.main()
