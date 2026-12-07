"""Regresiones de ejemplos: todos los catálogos y PDF se crean en temporales."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import patch

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from core import catalog_actions, context_examples, pdf_parser
from core.catalog_cache import clear_cache
from core.storage import write_json


class VocabularyExampleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='EnglishFlow-examples-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.catalog = self.root / 'vocabulary.json'
        self.examples = self.root / 'examples.json'
        self.pdfs = self.root / 'pdfs'
        self.pdfs.mkdir()
        patches = ExitStack()
        self.addCleanup(patches.close)
        for module, name, value in (
            (pdf_parser, 'DATA_DIR', str(self.root)),
            (pdf_parser, 'PDFS_DIR', str(self.pdfs)),
            (pdf_parser, 'VOCABULARY_JSON', str(self.catalog)),
            (pdf_parser, 'VERBS_JSON', str(self.root / 'verbs.json')),
            (pdf_parser, 'EXAMPLES_JSON', self.examples),
            (context_examples, 'EXAMPLES_JSON', self.examples),
        ):
            patches.enter_context(patch.object(module, name, value))
        clear_cache()
        self.addCleanup(clear_cache)
        write_json(self.root / 'verbs.json', {'verbs': []})
        write_json(self.examples, {'vocabulary': {'apple': 'The editorial apple is fresh.'},
                                  'verbs': {}, 'senses': {}})
        self.save_words([])

    def word(self, **changes):
        row = {'id': 1, 'word': 'apple', 'translation': 'manzana', 'lesson': 1,
               'lessons': [1], 'shared_lessons': False, 'book': 'Libro 1',
               'lesson_range': '1-10', 'block': 'Lesson 1', 'category': 'Noun',
               'phonetic': '', 'example': 'My own apple example.'}
        row.update(changes)
        return row

    def save_words(self, rows, legacy_list=False):
        write_json(self.catalog, rows if legacy_list else
                   {'version': '2.2', 'total': len(rows), 'words': rows})

    def stored_words(self):
        return json.loads(self.catalog.read_text(encoding='utf-8'))['words']

    def make_pdf(self, name='Vocabulary_Lessons_1-10.pdf', lines=('apple - manzana',)):
        """PDF mínimo real, con texto extraíble y sin archivos del usuario."""
        path = self.root / name
        writer = PdfWriter()
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject({NameObject('/Type'): NameObject('/Font'),
                                 NameObject('/Subtype'): NameObject('/Type1'),
                                 NameObject('/BaseFont'): NameObject('/Helvetica')})
        page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'):
            DictionaryObject({NameObject('/F1'): writer._add_object(font)})})
        content = DecodedStreamObject()
        content.set_data(('BT /F1 12 Tf 50 760 Td (Lesson 1) Tj\n'
                          + '\n'.join(f'0 -20 Td ({line}) Tj' for line in lines)
                          + '\nET').encode('ascii'))
        page[NameObject('/Contents')] = writer._add_object(content)
        with path.open('wb') as stream:
            writer.write(stream)
        return path

    def test_existing_text_wins_over_editorial_without_changing_it(self):
        for example in ('My own apple example.', '  Keep my spacing.\n',
                        'An older example with unknown provenance.'):
            with self.subTest(example=example):
                row = self.word(example=example)
                original = copy.deepcopy(row)
                pdf_parser.add_lesson_metadata([row])
                self.assertEqual(row, original)

    def test_custom_example_survives_without_an_editorial_entry(self):
        row = self.word(word='new-term', example='My new term in context.')
        pdf_parser.add_lesson_metadata([row])
        self.assertEqual(row['example'], 'My new term in context.')

    def test_missing_blank_or_invalid_example_uses_editorial_fallback(self):
        for value in ('', ' \t\n', None, 12, [], {}):
            with self.subTest(value=value):
                row = self.word(example=value)
                pdf_parser.add_lesson_metadata([row])
                self.assertEqual(row['example'], 'The editorial apple is fresh.')
        row = self.word()
        del row['example']
        pdf_parser.add_lesson_metadata([row])
        self.assertEqual(row['example'], 'The editorial apple is fresh.')

    def test_missing_examples_remain_valid_without_editorial_fallback(self):
        rows = [self.word(id=17, word='unknown', example='')]
        self.save_words(rows)
        before = self.catalog.read_bytes()
        self.assertEqual(pdf_parser.load_vocabulary(), rows)
        self.assertEqual(self.catalog.read_bytes(), before)

    def test_repeated_loads_preserve_files_ids_metadata_and_isolate_callers(self):
        rows = [self.word(id=42, lessons=[1, 2], shared_lessons=True,
                          source_note='Preserve this metadata.'),
                self.word(id=109, word='unknown', translation='desconocido', example='')]
        self.save_words(rows)
        before = self.catalog.read_bytes()
        first = pdf_parser.load_vocabulary()
        self.assertEqual(first, rows)
        first[0]['example'] = 'A consumer changed its own copy.'
        first[0]['lessons'].append(99)
        self.assertEqual(pdf_parser.load_vocabulary(), rows)
        clear_cache()
        self.assertEqual(pdf_parser.load_vocabulary(), rows)
        self.assertEqual(self.catalog.read_bytes(), before)

    def test_legacy_list_catalog_preserves_examples_and_nonsequential_ids(self):
        rows = [self.word(id=53), self.word(id=901, word='pear', translation='pera')]
        self.save_words(rows, legacy_list=True)
        before = self.catalog.read_bytes()
        self.assertEqual(pdf_parser.load_vocabulary(), rows)
        self.assertEqual(self.catalog.read_bytes(), before)

    def test_metadata_enrichment_keeps_list_records_and_unrelated_fields(self):
        rows = [self.word(id=42), self.word(id=107, word='pear', translation='pera')]
        original = copy.deepcopy(rows)
        records = list(rows)
        self.assertIs(pdf_parser.add_lesson_metadata(rows), rows)
        self.assertEqual(rows, original)
        self.assertTrue(all(before is after for before, after in zip(records, rows)))

    def test_importing_another_word_keeps_existing_example_and_ids(self):
        original = self.word()
        self.save_words([original])
        source = self.make_pdf(lines=('pear - pera',))
        result = catalog_actions.import_vocabulary(source)
        self.assertEqual(len(result), 2)
        self.assertEqual([row['id'] for row in result], [1, 2])
        self.assertEqual(result[0], original)
        self.assertEqual(result[1]['example'], '')
        self.assertEqual(self.stored_words(), result)

    def test_reimporting_same_pdf_preserves_custom_example_without_duplicates(self):
        source = self.make_pdf()
        rows = pdf_parser.parse_vocabulary_pdf(str(source), auto_save=False)
        rows[0]['example'] = 'A personal example saved before reimporting.'
        self.save_words(rows)
        before_source = source.read_bytes()
        for _ in range(2):
            self.assertEqual(catalog_actions.import_vocabulary(source), rows)
            self.assertEqual(self.stored_words(), rows)
        self.assertEqual(source.read_bytes(), before_source)

    def test_sync_preserves_custom_example_of_overlapping_record(self):
        source = self.make_pdf()
        catalog_actions.import_vocabulary(source)
        rows = self.stored_words()
        rows[0]['example'] = 'My example after the first import.'
        self.save_words(rows)
        self.assertEqual(catalog_actions.sync_vocabulary(), rows)
        self.assertEqual(self.stored_words(), rows)

    def test_merge_preserves_example_even_when_incoming_example_is_empty(self):
        rows = [self.word(word='unknown')]
        self.save_words(rows)
        imported = [self.word(word='unknown', example='')]
        untouched = copy.deepcopy(imported)
        self.assertEqual(catalog_actions._merge(imported), rows)
        self.assertEqual(imported, untouched)

    def test_new_import_without_custom_example_uses_editorial(self):
        result = catalog_actions.import_vocabulary(self.make_pdf())
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['id'], 1)
        self.assertEqual(result[0]['example'], 'The editorial apple is fresh.')
        self.assertEqual(self.stored_words(), result)


if __name__ == '__main__':
    unittest.main()
