"""Pruebas de comportamiento: python -m unittest discover -s tests -v."""

import json
import random
import shutil
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw
from pypdf import PdfWriter

from core.answer_utils import answer_variants, answers_match, normalize_answer
from core.exam_engine import VERB_MODES, build_choices, build_verb_questions, filter_verbs
from core import pdf_parser
from core.pdf_parser import (GENERAL_RANGES, filter_vocabulary, generate_gerund,
                             load_verbs, parse_verbs_pdf, selected_lessons,
                             specific_lesson_options, word_lessons)
from core.profile_store import (circular_image, load_profile, load_profile_photo,
                                record_exam, set_profile_photo, update_profile)
from core.storage import write_json

ROOT = Path(__file__).resolve().parents[1]


class AnswerTests(unittest.TestCase):
    def test_formatting_is_ignored(self):
        self.assertEqual(normalize_answer('  ÁRBOL\t  GRANDE  '), 'arbol grande')
        self.assertTrue(answers_match('  SELECCIO\u0301N ', 'selección'))
        self.assertTrue(answers_match('  PEDIR   PRESTADO ', 'Pedir prestado.'))

    def test_explicit_synonyms_and_optional_suffixes(self):
        for answer in ('elegir', 'ESCOGER', 'escoger / elegir'):
            self.assertTrue(answers_match(answer, 'elegir, escoger'))
        self.assertTrue(answers_match('congelarse', 'congelar(se)'))
        self.assertTrue(answers_match('congelar', 'congelar(se)'))
        self.assertTrue(answers_match('were', 'was / were'))

    def test_substrings_negation_and_bad_alternatives_fail(self):
        for answer in ('', ' ', 'e', 'no elegir', 'elegir basura', 'elegir / inventar'):
            self.assertFalse(answers_match(answer, 'elegir, escoger'))

    def test_choices_unique_and_correct_position_varies(self):
        positions = set()
        for seed in range(40):
            choices = build_choices('elegir, escoger',
                                    ['escoger', ' ELEGIR ', 'caminar', 'caminar', 'nadar', 'oír', 'oir'],
                                    random.Random(seed))
            self.assertEqual(len(choices), 4)
            positions.add(choices.index('elegir, escoger'))
            for other in choices:
                if other != 'elegir, escoger':
                    self.assertFalse(answer_variants(other) & answer_variants('elegir, escoger'))
            self.assertEqual(len({normalize_answer(c) for c in choices}), 4)
        self.assertEqual(positions, {0, 1, 2, 3})

    def test_tiny_catalog_still_has_four_choices(self):
        self.assertEqual(len(build_choices('correr', [])), 4)


class LessonTests(unittest.TestCase):
    def test_all_blocks_offer_singles_pairs_and_halves(self):
        for general, first in zip(GENERAL_RANGES[1:], (1, 11, 21)):
            options = specific_lesson_options(general)
            self.assertEqual(options[0], f'Todas del bloque ({first}-{first+9})')
            for number in range(first, first + 10):
                self.assertIn(f'Solo Lección {number}', options)
                self.assertEqual(selected_lessons(general, f'Solo Lección {number}'), {number})
            for number in range(first, first + 9, 2):
                self.assertEqual(selected_lessons(general, f'Lecciones {number} y {number+1}'), {number, number+1})
            self.assertEqual(selected_lessons(general, f'Lecciones {first}-{first+4}'), set(range(first, first+5)))

    def test_invalid_cross_block_filter_rejected(self):
        with self.assertRaises(ValueError):
            selected_lessons('Lecciones 11-20', 'Solo Lección 1')

    def test_shared_pdf_lessons_are_available_without_duplicates(self):
        rows = [{'word': 'x', 'lesson': 21, 'block': 'Bloque 01 - Lessons 21–22'},
                {'word': 'y', 'lesson': 23, 'block': 'Lesson 23'}]
        self.assertEqual(word_lessons(rows[0]), {21, 22})
        self.assertEqual(filter_vocabulary(rows, 'Lecciones 21-30', 'Solo Lección 22'), rows[:1])
        self.assertEqual(len(filter_vocabulary(rows, 'Lecciones 21-30', 'Lecciones 21 y 22')), 1)

    def test_shipped_catalog_all_specific_filters_stay_in_scope(self):
        words = json.loads((ROOT / 'data/vocabulary.json').read_text(encoding='utf-8'))['words']
        for general in GENERAL_RANGES:
            for specific in specific_lesson_options(general):
                wanted = selected_lessons(general, specific)
                filtered = filter_vocabulary(words, general, specific)
                self.assertTrue(all(word_lessons(word) & wanted for word in filtered))
        self.assertTrue(filter_vocabulary(words, 'Lecciones 21-30'))
        row = {'word': 'fictional sample', 'lesson': 30}
        self.assertEqual(filter_vocabulary(words + [row], 'Lecciones 21-30', 'Solo Lección 30'), [row])


class VerbTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.verbs = load_verbs()

    def test_all_modes_and_filters(self):
        for verb_type in ('Regulares', 'Irregulares', 'Ambos'):
            for block in ('Bloque 1', 'Bloque 2', 'Todos'):
                filtered = filter_verbs(self.verbs, verb_type, block)
                self.assertTrue(filtered, (verb_type, block))
                if block != 'Todos':
                    self.assertTrue(all(v['block'] == block for v in filtered))
                if verb_type != 'Ambos':
                    expected = 'Regular' if verb_type == 'Regulares' else 'Irregular'
                    self.assertTrue(all(v['type'] == expected for v in filtered))
                for mode, fields in VERB_MODES.items():
                    questions = build_verb_questions(filtered[:3], mode, self.verbs, random.Random(12))
                    self.assertEqual(len(questions), len(filtered[:3]) * len(fields))
                    self.assertEqual(set(q['field'] for q in questions), set(fields))
                    self.assertTrue(all(q['correct_answer'] in q['options'] for q in questions))
                    self.assertTrue(all(len(q['options']) == 4 for q in questions))

    def test_questions_and_alternatives_both_change(self):
        signatures = set()
        options = set()
        for seed in range(8):
            questions = build_verb_questions(self.verbs[:3], 'Modo Completo', self.verbs, random.Random(seed))
            signatures.add(tuple((q['verb']['id'], q['field']) for q in questions))
            options.add(tuple(next(q for q in questions if q['verb']['id'] == self.verbs[0]['id'] and q['field'] == 'gerund')['options']))
        self.assertGreater(len(signatures), 1)
        self.assertGreater(len(options), 1)

    def test_gerunds(self):
        for base, past, expected in [('swim', 'swam', 'swimming'), ('begin', 'began', 'beginning'),
                                      ('die', 'died', 'dying'), ('lie', 'lay', 'lying'),
                                      ('be', 'was', 'being'), ('see', 'saw', 'seeing'),
                                      ('jog', 'jogged', 'jogging'), ('write', 'wrote', 'writing'),
                                      ('play', 'played', 'playing')]:
            self.assertEqual(generate_gerund(base, past), expected)

    def test_missing_json_is_created_with_initial_data(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'verbs.json'
            with patch.object(pdf_parser, 'VERBS_JSON', str(path)), patch.object(pdf_parser, 'PDFS_DIR', directory):
                verbs = load_verbs()
                self.assertTrue(path.exists())
                self.assertGreaterEqual(len(verbs), 12)
                self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['total'], len(verbs))

    def test_existing_json_is_authoritative_and_missing_gerund_is_generated(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'verbs.json'
            row = dict(self.verbs[0]); row.pop('gerund')
            write_json(path, {'verbs': [row]})
            before = path.read_bytes()
            with patch.object(pdf_parser, 'VERBS_JSON', str(path)):
                self.assertEqual(len(load_verbs()), 1)
                self.assertTrue(load_verbs()[0]['gerund'])
            self.assertEqual(path.read_bytes(), before)

    @unittest.skipUnless((ROOT / "data/pdfs/Irregular_Verbs.pdf").exists() and
                         (ROOT / "data/pdfs/Regular_Verbs.pdf").exists(),
                         "Los PDF originales son opcionales y no se incluyen en el ZIP de fuentes.")
    def test_both_source_pdfs_parse_and_import_merges(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'verbs.json'
            irregular = parse_verbs_pdf(ROOT/'data/pdfs/Irregular_Verbs.pdf', target)
            regular = parse_verbs_pdf(ROOT/'data/pdfs/Regular_Verbs.pdf', target)
            data = json.loads(target.read_text(encoding='utf-8'))['verbs']
            self.assertGreater(len(irregular), 100)
            self.assertGreater(len(regular), 100)
            self.assertGreater(len(data), max(len(irregular), len(regular)))
            self.assertEqual({v['block'] for v in data}, {'Bloque 1', 'Bloque 2'})
            meet = next(v for v in data if v['infinitive'] == 'meet')
            notice = next(v for v in data if v['infinitive'] == 'notice')
            self.assertIn('Encontrar a alguien', meet['translation'])
            self.assertIn('cuenta', notice['translation'])
            self.assertFalse(any(v['infinitive'] in ('infinitive', 'imperative') for v in data))

    def test_invalid_pdf_does_not_replace_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'verbs.json'; write_json(target, {'verbs': self.verbs})
            blank = Path(directory) / 'blank.pdf'
            writer = PdfWriter(); writer.add_blank_page(width=100, height=100)
            with blank.open('wb') as stream: writer.write(stream)
            before = target.read_bytes()
            with self.assertRaises(ValueError): parse_verbs_pdf(blank, target)
            self.assertEqual(target.read_bytes(), before)

    def test_unknown_missing_required_verb_field_is_reported(self):
        with self.assertRaises(ValueError):
            pdf_parser.normalize_verbs([{'infinitive': 'test'}])


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'data/profile.json'

    def tearDown(self):
        self.temp.cleanup()

    def test_real_average_and_idempotent_completion(self):
        record_exam('one', 'vocabulary', 1, 1, 3, self.path)
        record_exam('two', 'verbs', 0, 9, 5, self.path)
        record_exam('two', 'verbs', 0, 9, 5, self.path)
        stats = load_profile(self.path)['stats']
        self.assertEqual(stats['completed_exams'], 2)
        self.assertEqual(stats['global_accuracy'], 50.0)
        self.assertEqual(stats['answer_accuracy'], 10.0)
        self.assertEqual(stats['study_seconds'], 8.0)
        self.assertEqual(stats['total_questions'], 10)

    def test_edit_preserves_statistics_and_persists(self):
        record_exam('a', 'verbs', 3, 4, path=self.path)
        update_profile(self.path, name='  Aldo   García ', level='C1')
        profile = load_profile(self.path)
        self.assertEqual(profile['name'], 'Aldo García')
        self.assertEqual(profile['level'], 'C1')
        self.assertEqual(profile['stats']['completed_exams'], 1)
        with self.assertRaises(ValueError): update_profile(self.path, name='   ')
        self.assertEqual(load_profile(self.path)['name'], 'Aldo García')

    def test_bad_result_cannot_change_profile(self):
        original = load_profile(self.path)
        with self.assertRaises(ValueError): record_exam('bad', 'verbs', 4, 0, path=self.path)
        self.assertEqual(load_profile(self.path), original)

    def test_corrupt_json_is_not_silently_reset(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text('not json', encoding='utf-8')
        with self.assertRaises(ValueError): load_profile(self.path)
        self.assertEqual(self.path.read_text(), 'not json')

    def test_circular_crop_is_centered_and_not_stretched(self):
        original = Image.new('RGB', (300, 100), 'red')
        ImageDraw.Draw(original).rectangle((100, 0, 199, 99), fill='blue')
        avatar = circular_image(original, 100)
        self.assertEqual(avatar.size, (100, 100))
        self.assertEqual(avatar.mode, 'RGBA')
        for point in ((0, 0), (99, 0), (0, 99), (99, 99)):
            self.assertEqual(avatar.getpixel(point)[3], 0)
        self.assertEqual(avatar.getpixel((50, 50)), (0, 0, 255, 255))
        self.assertEqual(avatar.getpixel((10, 50))[:3], (0, 0, 255))
        self.assertEqual(avatar.getpixel((90, 50))[:3], (0, 0, 255))

    def test_photo_is_portable_and_original_not_modified(self):
        source = Path(self.temp.name) / 'source.jpg'
        Image.new('RGB', (160, 90), '#3B82F6').save(source)
        before = source.read_bytes()
        profile = set_profile_photo(source, self.path)
        self.assertFalse(Path(profile['photo']).is_absolute())
        self.assertEqual(before, source.read_bytes())
        moved = Path(self.temp.name) / 'moved'
        shutil.copytree(self.path.parent, moved)
        reloaded = load_profile(moved / 'profile.json')
        avatar = load_profile_photo(reloaded, 80, moved / 'profile.json')
        self.assertEqual(avatar.size, (80, 80))
        self.assertEqual(avatar.getpixel((0, 0))[3], 0)
        self.assertTrue((self.path.parent / profile['photo']).exists())

    def test_exif_orientation_and_transparency_are_preserved(self):
        image = Image.new('RGBA', (50, 100), (10, 20, 30, 128))
        result = circular_image(image, 80)
        self.assertEqual(result.getpixel((40, 40))[3], 128)
        self.assertEqual(result.getpixel((0, 0))[3], 0)

    def test_missing_photo_uses_fallback(self):
        profile = load_profile(self.path)
        profile['photo'] = 'missing.png'
        self.assertIsNone(load_profile_photo(profile, 80, self.path))


if __name__ == '__main__':
    unittest.main()
