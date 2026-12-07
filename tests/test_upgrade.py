"""Regresiones del motor, reloj, temas, audio y bóveda de la actualización 2."""
import copy
import importlib
import json
import random
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from core.answer_utils import answers_match, answer_variants
from core.config_store import load_config, update_config, THEMES
from core.context_examples import context_sentence
from core.difficult_store import load_vault, record_answer, pending_errors
from core.exam_engine import (build_verb_choices, build_verb_questions, filter_verbs,
                              selected_fields, secondary_options, FIELD_LABELS)
from core.pdf_parser import load_vocabulary, load_verbs
from core.profile_store import (load_profile, checkpoint_study, record_exam, reset_statistics,
                                study_streak, export_progress, set_profile_photo, update_profile)
from core.storage import write_json
from core.learning_integration import LearningIntegration, capture_answer
from core.learning_store import SQLiteLearningStore
from core.audio_service import SpeechService, native_command, pronunciation_text
from core.speech_worker import english_voice
from gui import theme
from gui.app import ModernEnglishApp
from gui.views.exam_view import ExamView
from gui.views.vocabulary_view import VocabularyView
from gui.views.verbs_view import VerbsView
from gui.widgets import current_color
from test_flow import Widget


class TemporaryData(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.profile = self.root / 'profile.json'
        self.config = self.root / 'config.json'
        self.vault = self.root / 'difficult_words.json'


class ConfigAndWritingTests(TemporaryData):
    def test_config_roundtrip_and_validation_preserves_previous_file(self):
        load_config(self.config)
        update_config(self.config, theme='Púrpura Neón', daily_goal_minutes=30, writing_strictness='Estricto')
        self.assertEqual(load_config(self.config)['theme'], 'Tema Morado')
        saved = self.config.read_bytes()
        for change in ({'daily_goal_minutes': 15}, {'theme':'missing'}, {'writing_strictness':'missing'}):
            with self.assertRaises(ValueError): update_config(self.config, **change)
            self.assertEqual(self.config.read_bytes(), saved)

    def test_invalid_catalog_is_reported_without_overwriting_it(self):
        from core import pdf_parser
        words_path=self.root/'vocabulary.json'
        verbs_path=self.root/'verbs.json'
        with patch.object(pdf_parser,'VOCABULARY_JSON',str(words_path)), \
             patch.object(pdf_parser,'VERBS_JSON',str(verbs_path)), \
             patch.object(pdf_parser,'init_default_data'), patch.object(pdf_parser,'ensure_directories'):
            for payload in ('{broken','42','{"words": [{"word":"test"}]}'):
                words_path.write_text(payload)
                with self.assertRaises(ValueError): load_vocabulary()
                self.assertEqual(words_path.read_text(),payload)
            verbs_path.write_text('42')
            with self.assertRaises(ValueError): load_verbs()
            self.assertEqual(verbs_path.read_text(),'42')

    def test_all_three_strictness_levels(self):
        self.assertTrue(answers_match('  ÁRBOL   VERDE! ', 'árbol verde', 'Tolerante'))
        self.assertTrue(answers_match('  ÁRBOL   VERDE ', 'árbol verde', 'Estándar'))
        self.assertFalse(answers_match('arbol verde', 'árbol verde', 'Estándar'))
        self.assertFalse(answers_match('Árbol verde', 'árbol verde', 'Estricto'))
        self.assertFalse(answers_match('árbol  verde', 'árbol verde', 'Estricto'))
        self.assertTrue(answers_match(' árbol verde ', 'árbol verde', 'Estricto'))
        self.assertTrue(answers_match('congelarse', 'congelar(se)', 'Estricto'))
        self.assertFalse(answers_match('no hablar', 'hablar', 'Tolerante'))

    def test_custom_vocabulary_count_is_exact_and_rejects_invalid_input(self):
        view = SimpleNamespace(filtered_words=list(range(30)), qty_mode=Widget('Personalizado'),
                               custom_count_var=Widget('17'))
        self.assertEqual(VocabularyView._selected_count(view), 17)
        for raw in ('', '0', '-1', '31', '2.5', 'hola', '999999999999999'):
            view.custom_count_var.set(raw)
            with self.assertRaises(ValueError): VocabularyView._selected_count(view)
        view.qty_mode.set('Mitad (50%)')
        self.assertEqual(VocabularyView._selected_count(view), 15)


class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.words, cls.verbs = load_vocabulary(), load_verbs()

    def test_every_shipped_record_has_authored_context(self):
        for word in self.words:
            # La semilla distribuible declara los ejemplos en la propia fila.
            authored = context_sentence(word['word'], translation=word['translation'])
            if authored:
                self.assertEqual(word['example'], authored)
            self.assertTrue(word['example'])
        for verb in self.verbs:
            self.assertEqual(verb['example'], context_sentence(verb['infinitive'], 'verbs'))
            self.assertTrue(verb['example'])
        self.assertEqual(context_sentence('nonexistent-imported-term'), '')

    def test_live_search_applies_with_type_block_and_accents(self):
        rows=[{'infinitive':'fly','past_simple':'flew','past_participle':'flown','gerund':'flying',
               'translation':'volar, avión', 'type':'Irregular', 'block':'Bloque 2'},
              {'infinitive':'walk','translation':'caminar', 'type':'Regular','block':'Bloque 1'}]
        self.assertEqual(filter_verbs(rows, 'Irregulares','Bloque 2','  AVION '), rows[:1])
        self.assertEqual(filter_verbs(rows, query='FLEW'), rows[:1])
        self.assertEqual(filter_verbs(rows,'Regulares', query='flew'), [])

    def test_slots_never_duplicate_and_support_one_field(self):
        for primary in ('Significado','Gerundio','Pasado','Participio'):
            self.assertNotIn(primary, secondary_options(primary))
            self.assertIn('Ninguna', secondary_options(primary))
            self.assertEqual(len(selected_fields(primary)),1)
            with self.assertRaises(ValueError): selected_fields(primary,primary)
        self.assertEqual(selected_fields('Pasado','Participio'), ('past_simple','past_participle'))
        questions=build_verb_questions(self.verbs[:3],fields=('gerund',),all_verbs=self.verbs,rng=random.Random(1))
        self.assertEqual(len(questions),3)
        self.assertTrue(all(q['field']=='gerund' and q['translation'] and q['context'] for q in questions))

    def test_changing_first_slot_removes_conflicting_second_selection(self):
        view=SimpleNamespace(primary_menu=Widget('Pasado'),secondary_menu=Widget('Pasado'),
                             eval_mode=Widget(),_update_count=lambda:None)
        VerbsView._primary_changed(view,'Pasado')
        self.assertEqual(view.secondary_menu.get(),'Ninguna')
        self.assertNotIn('Pasado',view.secondary_menu.options['values'])
        self.assertEqual(view.eval_mode.get(),'Personalizado')

    def test_verb_distractors_have_no_equivalent_answers(self):
        for verb in self.verbs[::12]:
            for field in FIELD_LABELS:
                choices=build_verb_choices(verb,field,self.verbs,random.Random(5))
                self.assertEqual(len(choices),4)
                self.assertIn(verb[field],choices)
                seen=set()
                for option in choices:
                    variants=answer_variants(option)
                    self.assertFalse(seen.intersection(variants))
                    seen.update(variants)
                self.assertFalse(any(option.startswith('No ') for option in choices))

    def test_related_verb_family_is_prioritized(self):
        verbs=[{'infinitive':a,'past_simple':b,'type':'Irregular'} for a,b in
               [('sing','sang'),('ring','rang'),('drink','drank'),('swim','swam'),('eat','ate'),('go','went')]]
        choices=build_verb_choices(verbs[0],'past_simple',verbs,random.Random(6))
        self.assertIn('sang', choices)
        self.assertIn('singed', choices)
        self.assertTrue(set(choices).intersection({'rang', 'drank', 'swam'}))
        self.assertFalse(set(choices).intersection({'ate', 'went'}))


class VaultTests(TemporaryData):
    def question(self):
        return {'term':'write','correct_answer':'wrote','field':'past_simple','prompt':'Pasado',
                'context':'Please write your name here.'}

    def test_mistake_is_persisted_before_exam_completion_and_deduplicated(self):
        q=self.question()
        record_answer('verbs',q,'written',False,'a:0',self.vault)
        record_answer('verbs',q,'written',False,'a:0',self.vault)
        rows=pending_errors(path=self.vault)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['mistakes'],1)
        self.assertEqual(rows[0]['last_answer'],'written')
        self.assertFalse(self.profile.exists())

    def test_review_requires_two_successes_and_new_error_reopens(self):
        q=self.question()
        record_answer('verbs',q,'x',False,'a:0',self.vault)
        saved=pending_errors(path=self.vault)[0]
        review={**q,'source_module':'verbs','review_key':saved['key']}
        record_answer('review',review,'wrote',True,'b:0',self.vault)
        self.assertEqual(pending_errors(path=self.vault)[0]['correct_streak'],1)
        record_answer('review',review,'wrote',True,'c:0',self.vault)
        self.assertEqual(pending_errors(path=self.vault),[])
        record_answer('verbs',q,'x',False,'d:0',self.vault)
        self.assertEqual(pending_errors(path=self.vault)[0]['correct_streak'],0)
        self.assertEqual(pending_errors(path=self.vault)[0]['mistakes'],2)

    def test_fields_are_separate_and_correct_normal_answers_do_not_enter_vault(self):
        q=self.question()
        record_answer('verbs',q,'wrote',True,'a:0',self.vault)
        self.assertEqual(load_vault(self.vault)['items'],[])
        record_answer('verbs',q,'x',False,'b:0',self.vault)
        record_answer('verbs',{**q,'field':'past_participle','correct_answer':'written'},'x',False,'b:1',self.vault)
        self.assertEqual(len(pending_errors('verbs',self.vault)),2)
        self.assertEqual(pending_errors('vocabulary',self.vault),[])


class TimeAndExportTests(TemporaryData):
    def test_checkpoints_cancelled_session_and_finish_do_not_double_count(self):
        checkpoint_study('cancelled',30,self.profile,day='2026-10-20')
        checkpoint_study('finished',10,self.profile,day='2026-10-20')
        checkpoint_study('finished',20,self.profile,day='2026-10-21')
        checkpoint_study('finished',20,self.profile,day='2026-10-21')
        result=record_exam('finished','verbs',2,4,20,self.profile)
        self.assertEqual(result['stats']['study_seconds'],50)
        self.assertEqual(result['stats']['completed_exams'],1)
        self.assertEqual(result['daily_study'],{'2026-10-20':40,'2026-10-21':10})
        self.assertEqual(record_exam('finished','verbs',2,4,20,self.profile)['stats']['study_seconds'],50)

    def test_old_profile_time_survives_migration(self):
        old=load_profile(self.profile)
        for key in ('study_sessions','daily_study','legacy_study_seconds'): old.pop(key)
        old['stats']['study_seconds']=120
        write_json(self.profile,old)
        result=checkpoint_study('new',30,self.profile)
        self.assertEqual(result['stats']['study_seconds'],150)
        self.assertEqual(load_profile(self.profile)['stats']['study_seconds'],150)

    def test_streak_allows_yesterday_and_breaks_after_gap(self):
        p={'daily_study':{'2026-10-18':60,'2026-10-19':65,'2026-10-20':90,'2026-10-21':20}}
        self.assertEqual(study_streak(p,date(2026,10,21)),3)
        self.assertEqual(study_streak(p,date(2026,10,23)),0)

    def test_pause_checkpoints_exact_active_duration(self):
        saved=[]
        view=SimpleNamespace(study_job='job',session_id='s',clock_started=100.0,elapsed_seconds=12,
                             after_cancel=lambda _:None,app=SimpleNamespace(checkpoint_study=lambda *a:saved.append(a)))
        view._clock_total=lambda:ExamView._clock_total(view)
        with patch('gui.views.exam_view.time.monotonic',return_value=108.5):
            ExamView._pause_clock(view)
        self.assertEqual(saved,[('s',20.5)])
        self.assertIsNone(view.clock_started)
        with patch('gui.views.exam_view.time.monotonic',return_value=9000):
            self.assertEqual(ExamView._clock_total(view),20.5)

    def test_export_roundtrip_contains_portable_photo_and_all_data(self):
        source=self.root/'portrait.png'
        Image.new('RGB',(300,150),'blue').save(source)
        set_profile_photo(source,self.profile)
        record_exam('a','vocabulary',1,2,25,self.profile)
        update_config(self.config,theme='Soft Light Mode')
        record_answer('vocabulary',{'term':'tree','correct_answer':'árbol'},'x',False,'e',self.vault)
        original=self.profile.read_bytes()
        exported=export_progress(self.root/'backup.zip',self.profile,self.config,self.vault)
        with ZipFile(exported) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(json.loads(archive.read('data/profile.json'))['photo'],'avatar.png')
            self.assertEqual(json.loads(archive.read('data/config.json'))['theme'],'Tema Oscuro Alternativo')
            self.assertEqual(len(json.loads(archive.read('data/difficult_words.json'))['items']),1)
            archive.extractall(self.root/'restored')
        self.assertEqual(self.profile.read_bytes(),original)
        self.assertEqual(load_profile(self.root/'restored/data/profile.json')['stats']['completed_exams'],1)
        image=Image.open(self.root/'restored/data/avatar.png')
        self.assertEqual(image.getpixel((0,0))[3],0)
        image.close()

    def test_reset_preserves_identity_photo_level_and_vault(self):
        update_profile(self.profile,name='Ana',level='C1',photo='avatar.png')
        record_exam('a','review',1,2,60,self.profile)
        record_answer('vocabulary',{'term':'tree','correct_answer':'árbol'},'x',False,'e',self.vault)
        before=self.vault.read_bytes()
        p=reset_statistics(self.profile)
        self.assertEqual((p['name'],p['level'],p['photo']),('Ana','C1','avatar.png'))
        self.assertEqual(p['stats']['completed_exams'],0)
        self.assertEqual(p['stats']['study_seconds'],0)
        self.assertEqual(p['daily_study'],{})
        self.assertEqual(self.vault.read_bytes(),before)

    def test_io_failure_retains_queue_and_retry_is_idempotent(self):
        app=SimpleNamespace(pending_study={'s':20},storage_status=Widget(),refresh_profile_views=lambda _:None)
        integration = LearningIntegration(self.root / 'learning.sqlite3', self.vault)
        word = {'word': 'tree', 'translation': 'árbol', 'lesson': 1}
        result = capture_answer('vocabulary', {'term':'tree', 'correct_answer':'árbol', 'word':word},
                                'x', False, 'evt')
        integration.save([result])
        with patch('core.difficult_store.write_json', side_effect=OSError('read-only')):
            with self.assertRaises(OSError): integration.deliver()
        with SQLiteLearningStore(integration.database) as store:
            self.assertEqual(len(store.pending_deliveries()), 1)
        integration.deliver()
        integration.deliver()
        with patch('gui.app.checkpoint_study',side_effect=lambda *a:checkpoint_study(*a,path=self.profile)):
            ModernEnglishApp.flush_pending(app)
            ModernEnglishApp.flush_pending(app)
        with SQLiteLearningStore(integration.database) as store:
            self.assertEqual(store.pending_deliveries(), ())
            self.assertEqual(store.attempts, (result.attempt,))
        self.assertEqual(app.pending_study,{})
        self.assertEqual(pending_errors(path=self.vault)[0]['mistakes'],1)
        self.assertEqual(load_profile(self.profile)['stats']['study_seconds'],20)


class ThemeAndAudioTests(unittest.TestCase):
    def tearDown(self):
        theme.select_theme('Dark Navy')

    def test_three_palettes_share_roles_and_old_colors_resolve(self):
        captured=theme.TEXT_PRIMARY
        roles=set(theme.PALETTES['Dark Navy'])
        for name in THEMES:
            self.assertEqual(set(theme.PALETTES[name]),roles)
            theme.select_theme(name)
            self.assertEqual(current_color(captured),theme.TEXT_PRIMARY)
        self.assertEqual(theme.BG_MAIN,'#212a33')
        # Mismo RGB blanco, roles distintos que divergen al pasar a claro.
        primary,button=theme.TEXT_PRIMARY,theme.BUTTON_TEXT
        theme.select_theme('Soft Light Mode')
        self.assertNotEqual(current_color(primary),current_color(button))

    def test_theme_update_preserves_tree_state_and_changes_roles(self):
        class CTkFrame:
            def __init__(self,color,children=()):
                self.color=color;self.children=children;self.value='unfinished answer'
            def cget(self,key):
                if key!='fg_color': raise ValueError(key)
                return self.color
            def configure(self,**kw): self.color=kw['fg_color']
            def winfo_children(self): return self.children
        child=CTkFrame(theme.BG_CARD)
        root=CTkFrame(theme.BG_MAIN,[child])
        fake=SimpleNamespace(ThemeManager=SimpleNamespace(theme={}),set_appearance_mode=lambda _:None)
        theme.select_theme('Soft Light Mode')
        theme.apply_to_tree(root,fake)
        self.assertEqual(root.color,'#212a33')
        self.assertEqual(child.color,'#5ce1e6')
        self.assertEqual(child.value,'unfinished answer')

    def test_english_voice_selection_never_silently_uses_spanish(self):
        es=SimpleNamespace(id='es',name='Spanish',languages=[b'\x05es'])
        en=SimpleNamespace(id='english-us',name='English United States',languages=[b'\x05en-us'])
        self.assertEqual(english_voice([es,en]),en.id)
        self.assertIsNone(english_voice([es]))

    def test_audio_fallback_is_used_if_python_driver_fails(self):
        calls=[]
        def run(command,text):
            calls.append((command,text))
            if len(calls)==1: raise RuntimeError('driver missing')
            return True
        service=SimpleNamespace(_run=run)
        with patch('core.audio_service.native_command',return_value=['fallback','--stdin']):
            self.assertTrue(SpeechService._speak(service,'write',155))
        self.assertEqual(calls[1],(['fallback','--stdin'],'write'))
        with patch('core.audio_service.shutil.which',return_value=None):
            self.assertIsNone(native_command('linux'))
        self.assertNotIn('write',native_command('win32')[-1])

    def test_pronunciation_cleanup(self):
        self.assertEqual(pronunciation_text(' read / red (past) '),'read')
        self.assertEqual(pronunciation_text('colombus'),'Columbus')

    def test_every_application_module_imports(self):
        root=Path(__file__).resolve().parents[1]
        for directory in ('core','gui'):
            for path in (root/directory).rglob('*.py'):
                importlib.import_module('.'.join(path.relative_to(root).with_suffix('').parts))
        importlib.import_module('main')


if __name__=='__main__': unittest.main()
