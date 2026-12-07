"""Regresiones del motor y límites de trabajo, sin umbrales de reloj frágiles.

Ejecutar con tests/run_isolated.py. Los catálogos usados son copias temporales.
Los tiempos reproducibles se miden por separado con benchmark_engine.py.
"""
import copy
import json
import random
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from core import difficult_store, exam_engine as engine, profile_store
from core.answer_utils import answer_variants, normalize_answer
from gui.views.review_view import ReviewView
from gui.views.verbs_view import VerbsView
from gui.views.vocabulary_view import VocabularyView


def exhaustive_choices(verb, field, candidates, rng):
    """Oráculo: ordenación exhaustiva anterior, sin descarte por puntuación."""
    target, form = normalize_answer(verb['infinitive']), normalize_answer(verb[field])
    families = engine.MEANING_FAMILIES if field == 'translation' else engine.FORM_FAMILIES
    family = next((group for group in families if target in group), set())
    ranked = []
    for other in candidates:
        name, value = normalize_answer(other.get('infinitive', '')), other.get(field, '').strip()
        if not value or name == target:
            continue
        normalized = normalize_answer(value)
        score = 5 * (name in family)
        score += 1.5 * (other.get('type') == verb.get('type'))
        score += 2 * (normalized[-3:] == form[-3:])
        score += engine._similarity(target, name)
        score += engine._similarity(form, normalized)
        ranked.append((score, rng.random(), value))
    ranked.sort(reverse=True)
    own = [] if field == 'translation' else engine._distinct_distractors(
        verb[field], engine._form_confusions(verb, field), limit=2)
    pool = own + [row[2] for row in ranked] + list(engine.GRAMMAR_FALLBACK[field])
    choices = [verb[field]] + engine._distinct_distractors(verb[field], pool)
    rng.shuffle(choices)
    return choices


class MainThreadValue:
    def __init__(self, value):
        self.value, self.owner = value, threading.get_ident()

    def get(self):
        if threading.get_ident() != self.owner:
            raise AssertionError('El trabajador intentó leer un control gráfico.')
        return self.value


class EnginePerformanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='EnglishFlow-engine-')
        cls.addClassCleanup(cls.temporary.cleanup)
        catalog = Path(cls.temporary.name) / 'verbs.json'
        catalog.write_bytes((Path(__file__).resolve().parents[1] / 'data' / 'verbs.json').read_bytes())
        cls.catalog = json.loads(catalog.read_text(encoding='utf-8'))['verbs']
        # Amplía la carga con filas ficticias para conservar las pruebas de volumen.
        for index in range(36):
            term = f'sampleverb{index:02d}'
            cls.catalog.append(dict(id=1000 + index, infinitive=term, past_simple=f'{term}ed',
                past_participle=f'{term}ed', gerund=f'{term}ing',
                translation=f'acción ficticia {index}', type='Regular',
                block=f'Bloque {1 + index % 2}', example='Synthetic performance record.'))

    def setUp(self):
        self.verbs = copy.deepcopy(self.catalog)

    def assert_valid_options(self, questions):
        for question in questions:
            self.assertEqual(len(question['options']), 4)
            self.assertIn(question['correct_answer'], question['options'])
            used = set()
            for option in question['options']:
                variants = set(answer_variants(option))
                self.assertTrue(variants)
                self.assertFalse(used.intersection(variants), question)
                used.update(variants)

    def test_writing_large_session_does_not_rank_or_read_candidates(self):
        candidates = Mock()
        with patch.object(engine, '_prepare_verb_candidates', side_effect=AssertionError), \
                patch.object(engine, '_similarity', side_effect=AssertionError):
            questions = engine.build_verb_questions(self.verbs, all_verbs=candidates,
                                                    include_options=False)
        self.assertEqual(len(questions), len(self.verbs) * 4)
        self.assertTrue(all(q['options'] == [] for q in questions))
        candidates.assert_not_called()

    def test_full_multiple_choice_matches_exhaustive_order_and_rng_state(self):
        expected_rng, actual_rng = random.Random(123), random.Random(123)
        with patch.object(engine, '_build_verb_choices',
                          side_effect=lambda verb, field, _, rng: exhaustive_choices(verb, field, self.verbs, rng)):
            expected = engine.build_verb_questions(self.verbs, rng=expected_rng)
        actual = engine.build_verb_questions(self.verbs, rng=actual_rng)
        self.assertEqual(actual, expected)
        self.assertEqual(actual_rng.getstate(), expected_rng.getstate())
        self.assert_valid_options(actual)

    def test_ties_duplicates_synonyms_missing_candidates_and_fallback_match(self):
        target = dict(self.verbs[0], infinitive='invented', translation='mirar / ver',
                      gerund='inventing', past_simple='invented', past_participle='invented')
        candidates = [dict(target, infinitive=f'item {i}', translation=value,
                           past_simple=value, past_participle=value, gerund=value,
                           type='regular' if i % 2 else 'irregular')
                      for i, value in enumerate(('', ' ', 'MÍRAR', 'ver / observar', 'saltar',
                                               'saltar / brincar', 'brincar', 'correr', 'correr', 'andar'))]
        for rows in ([], [target], candidates, candidates[::-1]):
            for field in engine.FIELD_LABELS:
                for seed in range(4):
                    with self.subTest(size=len(rows), field=field, seed=seed):
                        first, second = random.Random(seed), random.Random(seed)
                        # Fuerza empates de puntuación y de desempate aleatorio.
                        if seed == 0:
                            first.random = second.random = lambda: 0.5
                        expected = exhaustive_choices(target, field, rows, first)
                        self.assertEqual(engine.build_verb_choices(target, field, rows, second), expected)
                        self.assertEqual(first.getstate(), second.getstate())

    def test_random_catalogs_match_exhaustive_selection(self):
        rng = random.Random(608)
        for _ in range(20):
            rows = rng.sample(self.verbs, rng.randint(2, 30))
            target = rng.choice(rows)
            for field in engine.FIELD_LABELS:
                seed = rng.randrange(100000)
                self.assertEqual(engine.build_verb_choices(target, field, rows, random.Random(seed)),
                                 exhaustive_choices(target, field, rows, random.Random(seed)))

    def test_synonym_bridge_can_require_reopening_lower_scoring_groups(self):
        target = {'infinitive': 'target', 'translation': 'target aaa', 'type': 'regular'}
        rows = [dict(target, infinitive=name, translation=value) for name, value in
                (('one', 'a aaa'), ('two', 'b aaa'), ('three', 'c aaa'), ('four', 'd bbb'))]
        rows.append(dict(target, infinitive='bridge', translation='a aaa / b aaa', type='irregular'))
        # El grupo inicial ofrece tres distractores; uno mejor, con sinónimos,
        # sustituye a dos y obliga a buscar otro en un grupo de menor puntuación.
        def similarity(_first, second):
            return 1.0 if second in ('bridge', 'a aaa / b aaa') else 0.1
        with patch.object(engine, '_similarity', side_effect=similarity):
            expected = exhaustive_choices(target, 'translation', rows, random.Random(9))
            actual = engine.build_verb_choices(target, 'translation', rows, random.Random(9))
        self.assertIn('d bbb', expected)
        self.assertEqual(actual, expected)

    def test_writing_preserves_payload_and_shuffles_reproducibly(self):
        rows = self.verbs[:12]
        writing = engine.build_verb_questions(rows, rng=random.Random(55), include_options=False)
        multiple = engine.build_verb_questions(rows, rng=random.Random(55))
        def payload(questions):
            return { (q['term'], q['field']): {k: v for k, v in q.items() if k != 'options'}
                     for q in questions }
        self.assertEqual(payload(writing), payload(multiple))
        self.assertEqual(writing, engine.build_verb_questions(rows, rng=random.Random(55), include_options=False))
        self.assertNotEqual(writing, engine.build_verb_questions(rows, rng=random.Random(56), include_options=False))

    def test_filters_custom_fields_and_small_large_counts(self):
        for verb_type in ('Regulares', 'Irregulares', 'Ambos'):
            for block in ('Todos', 'Bloque 1', 'Bloque 2'):
                rows = engine.filter_verbs(self.verbs, verb_type, block, 'a')
                for count in (1, min(10, len(rows)), len(rows)):
                    if not rows:
                        continue
                    chosen = random.Random(17).sample(rows, count)
                    for options in (False, True):
                        questions = engine.build_verb_questions(chosen, all_verbs=self.verbs,
                            fields=('past_participle',), include_options=options, rng=random.Random(18))
                        self.assertEqual(len(questions), count)
                        self.assertEqual({q['verb']['id'] for q in questions}, {v['id'] for v in chosen})
                        self.assertTrue(all(q['field'] == 'past_participle' for q in questions))
        self.assertEqual(engine.build_verb_questions([], include_options=False), [])

    def test_writing_keeps_validation(self):
        for fields in ((), ('unknown',), ('gerund', 'gerund')):
            with self.assertRaises(ValueError):
                engine.build_verb_questions(self.verbs[:1], fields=fields, include_options=False)
        for options in (False, True):
            with self.assertRaises(ValueError):
                engine.build_verb_questions([dict(self.verbs[0], gerund=' ')], include_options=options)

    def test_new_session_sees_catalog_edits_and_does_not_mutate_records(self):
        before = copy.deepcopy(self.verbs)
        engine.build_verb_questions(self.verbs[:3], all_verbs=self.verbs)
        self.assertEqual(self.verbs, before)
        self.verbs[0].update(translation='Mi traducción', example='My custom example.')
        for options in (False, True):
            questions = engine.build_verb_questions(self.verbs[:1], all_verbs=self.verbs,
                fields=('translation',), include_options=options)
            self.assertEqual(questions[0]['correct_answer'], 'Mi traducción')
            self.assertEqual(questions[0]['context'], 'My custom example.')
            self.assertEqual(questions[0]['verb'], self.verbs[0])
            self.assertIsNot(questions[0]['verb'], self.verbs[0])
            json.dumps(questions)
        self.verbs[1]['translation'] = 'Otra traducción'
        self.assertEqual(engine.build_verb_choices(self.verbs[0], 'translation', self.verbs[:2], random.Random(1)),
                         exhaustive_choices(self.verbs[0], 'translation', self.verbs[:2], random.Random(1)))

    def test_normalization_and_similarity_work_is_reduced(self):
        engine._similarity.cache_clear()
        with patch.object(engine, 'normalize_answer', wraps=normalize_answer) as normalize, \
                patch.object(engine, '_similarity', wraps=engine._similarity) as similarity:
            engine.build_verb_questions(self.verbs, rng=random.Random(123))
        # El algoritmo anterior normaliza al menos dos veces por candidato/pregunta
        # y solicita dos similitudes: más de 540 000 de cada operación con 261 verbos.
        exhaustive_work = len(self.verbs) * (len(self.verbs) - 1) * 4 * 2
        self.assertLess(normalize.call_count, exhaustive_work // 3)
        self.assertLess(similarity.call_count, exhaustive_work // 2)

    def test_vocabulary_writing_does_not_generate_options(self):
        words = [{'id': 7, 'word': 'tree', 'translation': 'árbol', 'lesson': 1,
                  'example': 'My own tree.'}]
        with patch.object(engine, 'build_choices', side_effect=AssertionError):
            questions = engine.build_vocabulary_questions(words, None, include_options=False)
        self.assertEqual(questions[0]['options'], [])
        self.assertEqual(questions[0]['context'], 'My own tree.')
        self.assert_valid_options(engine.build_vocabulary_questions(words, words))

    def test_preparation_preserves_persistent_progress_and_error_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            profile, vault = Path(folder) / 'profile.json', Path(folder) / 'errors.json'
            profile_store.record_exam('earlier', 'verbs', 1, 2, 7, path=profile)
            first = engine.build_verb_questions(self.verbs[:1], fields=('past_simple',))[0]
            difficult_store.record_answer('verbs', first, 'wrong', False, 'first', path=vault)
            before = profile.read_bytes(), vault.read_bytes()
            writing = engine.build_verb_questions(self.verbs[:1], fields=('past_simple',), include_options=False)[0]
            self.assertEqual(before, (profile.read_bytes(), vault.read_bytes()))
            self.assertEqual(difficult_store.question_key('verbs', first), difficult_store.question_key('verbs', writing))
            item = difficult_store.pending_errors(path=vault)[0]
            writing.update(review_key=item['key'], source_module='verbs')
            for number in (1, 2):
                difficult_store.record_answer('review', writing, writing['correct_answer'], True,
                                              f'review-{number}', path=vault)
            self.assertEqual(difficult_store.pending_errors(path=vault), [])
            profile_store.record_exam('new', 'verbs', 1, 1, 3, path=profile)
            self.assertEqual(profile_store.load_profile(profile)['stats']['completed_exams'], 2)

    def test_views_capture_response_mode_before_worker_and_allow_reconfiguration(self):
        jobs = []
        common = dict(_apply_filters=lambda: None, _selected_count=lambda: 2,
                      test_mode=MainThreadValue('Escritura Libre'),
                      prepare_exam=lambda work, mode, **kwargs: jobs.append((work, mode)))
        verbs = SimpleNamespace(**common, filtered_verbs=self.verbs, all_verbs=self.verbs,
            _fields=lambda: ('past_simple',), eval_mode=MainThreadValue('Personalizado'),
            timer_verb_switch=MainThreadValue(False), sudden_death_switch=MainThreadValue(False))
        words = [{'word': f'tree{i}', 'translation': f'árbol{i}', 'lesson': 1} for i in range(5)]
        vocabulary = SimpleNamespace(**common, filtered_words=words, all_words=words)
        with ThreadPoolExecutor(max_workers=1) as pool:
            for view, controller in ((verbs, VerbsView), (vocabulary, VocabularyView)):
                for mode in ('Escritura Libre', 'Opción Múltiple', 'Escritura Libre'):
                    view.test_mode.value = mode
                    controller.start_exam(view)
                    work, captured = jobs.pop()
                    view.test_mode.value = 'cambiado antes de ejecutar el trabajador'
                    questions = pool.submit(work).result(timeout=5)
                    self.assertEqual(captured, mode)
                    self.assertEqual(len(questions), 2)
                    self.assertTrue(all(bool(q['options']) == (mode == 'Opción Múltiple') for q in questions))

    def test_review_writing_skips_catalogs_and_preserves_snapshot(self):
        question = engine.build_verb_questions(self.verbs[:1], fields=('past_simple',), include_options=False)[0]
        items = [{'key': 'test-key', 'module': 'verbs', 'question': question}]
        before, jobs = copy.deepcopy(items), []
        view = SimpleNamespace(refresh_data=lambda: None, items=items, visible=True, current_mode='config',
            app=SimpleNamespace(answers=SimpleNamespace(pending={}, needs_delivery=False),
                                jobs=SimpleNamespace(busy=lambda _: False)),
            module_menu=MainThreadValue('Todos'),
            quantity_menu=MainThreadValue('Todos'), test_mode=MainThreadValue('Escritura Libre'),
            prepare_exam=lambda work, mode: jobs.append((work, mode)))
        with patch('gui.views.review_view.load_vocabulary', side_effect=AssertionError), \
                patch('gui.views.review_view.load_verbs', side_effect=AssertionError):
            ReviewView.start_exam(view)
            view.test_mode.value = 'Opción Múltiple'
            with ThreadPoolExecutor(max_workers=1) as pool:
                questions = pool.submit(jobs[0][0]).result(timeout=5)
        self.assertEqual(questions[0]['options'], [])
        self.assertEqual(questions[0]['review_key'], 'test-key')
        self.assertEqual(questions[0]['source_module'], 'verbs')
        self.assertEqual(items, before)

    def test_review_multiple_choice_keeps_both_sources_and_snapshot_answers(self):
        verb_question = engine.build_verb_questions(self.verbs[:1], fields=('past_simple',), include_options=False)[0]
        words = [{'word': 'tree', 'translation': 'árbol', 'lesson': 1}]
        word_question = engine.build_vocabulary_questions(words, words, include_options=False)[0]
        items = [{'key': module, 'module': module, 'question': question}
                 for module, question in (('verbs', verb_question), ('vocabulary', word_question))]
        jobs = []
        view = SimpleNamespace(refresh_data=lambda: None, items=items, visible=True, current_mode='config',
            app=SimpleNamespace(answers=SimpleNamespace(pending={}, needs_delivery=False),
                                jobs=SimpleNamespace(busy=lambda _: False)),
            module_menu=MainThreadValue('Todos'),
            quantity_menu=MainThreadValue('Todos'), test_mode=MainThreadValue('Opción Múltiple'),
            prepare_exam=lambda work, mode: jobs.append(work))
        with patch('gui.views.review_view.load_vocabulary', return_value=words), \
                patch('gui.views.review_view.load_verbs', return_value=self.verbs):
            ReviewView.start_exam(view)
            with ThreadPoolExecutor(max_workers=1) as pool:
                questions = pool.submit(jobs[0]).result(timeout=5)
        self.assert_valid_options(questions)
        self.assertEqual({q['source_module'] for q in questions}, {'verbs', 'vocabulary'})
        self.assertEqual({q['review_key']: q['correct_answer'] for q in questions},
                         {item['key']: item['question']['correct_answer'] for item in items})


if __name__ == '__main__':
    unittest.main()
