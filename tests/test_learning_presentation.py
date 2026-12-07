"""Consulta adaptativa con base temporal, reloj y catálogos ficticios."""
from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from core.learning import LearningPolicy, LearningStatus, verb_content_id, vocabulary_content_id
from core.learning_presentation import build_recommended_questions, load_overview
from core.learning_store import SQLiteLearningStore
from test_learning import VERB, WORD, answer, day


def word(term, translation):
    return dict(WORD, word=term, translation=translation)


def verb(term="write", kind="Irregular"):
    return dict(VERB, infinitive=term, type=kind, translation=term + "-es",
                past_simple=term + "-past", past_participle=term + "-part", gerund=term + "-ing")


class LearningPresentationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "learning.sqlite3"

    def test_fixed_clock_classifies_unique_units_and_prioritizes_due_using_stored_policy(self):
        new = word("tree", "árbol")
        learning = word("rain", "lluvia")
        due = word("desk", "escritorio")
        mastered = word("moon", "luna")
        catalog = [new, dict(new, id=200), learning, due, mastered]
        policy = LearningPolicy((1, 3))
        with SQLiteLearningStore(self.path, policy) as store:
            for index, (row, date) in enumerate(((learning, 3), (due, 1), (mastered, 2), (mastered, 3))):
                store.record_once(answer(index, day(date), content_id=vocabulary_content_id(row)))
            snapshot = store.snapshot()
        before = self.path.read_bytes()

        overview = load_overview(self.path, words=catalog, verbs=[], clock=lambda: day(3))
        group = overview.categories["vocabulary"]
        self.assertEqual(group.counts, dict.fromkeys(LearningStatus, 1))
        self.assertEqual(overview.policy, policy)
        self.assertEqual(overview.attempts, 4)
        self.assertEqual(group.recommended, tuple(map(vocabulary_content_id, (due, learning, new))))
        self.assertEqual([row.term for row in group.pending], ["desk", "rain"])
        self.assertEqual(self.path.read_bytes(), before)
        with SQLiteLearningStore(self.path) as store:
            self.assertEqual(store.snapshot(), snapshot)

    def test_new_catalog_has_no_history_and_does_not_create_database(self):
        overview = load_overview(self.path, words=[WORD], verbs=[verb(), verb("walk", "Regular")],
                                 clock=lambda: day(0))
        self.assertFalse(self.path.exists())
        self.assertIsNone(overview.accuracy)
        counts = [summary.counts[LearningStatus.NEW] for summary in overview.categories.values()]
        self.assertEqual(counts, [1, 4, 4])
        self.assertEqual(overview.attempts, 0)

    def test_history_counts_retired_and_unassigned_separately_from_current_categories(self):
        kept = answer()
        mistaken = answer(1, correct=False, content_id=vocabulary_content_id(word("rain", "lluvia")))
        ambiguous = replace(answer(2), session_module="review", content_id=None)
        with SQLiteLearningStore(self.path) as store:
            for attempt in (kept, mistaken, ambiguous):
                store.record_once(attempt)
        overview = load_overview(self.path, words=[dict(WORD, id=3)], verbs=[], clock=lambda: day(0))
        self.assertEqual((overview.attempts, overview.correct, overview.accuracy), (3, 2, 2/3))
        self.assertEqual((overview.retired_attempts, overview.unassigned_attempts), (1, 1))
        group = overview.categories["vocabulary"]
        self.assertEqual((sum(group.counts.values()), group.attempts, group.correct), (1, 1, 1))

    def test_recommended_verb_questions_use_exact_fields_and_order_in_both_modes(self):
        chosen = verb()
        renamed_id = dict(chosen, id=56)
        fields = ("past_participle", "gerund")
        keys = tuple(verb_content_id(chosen, field) for field in fields)
        catalog = [verb("drink"), renamed_id, verb("walk", "Regular")]
        for include_options in (False, True):
            questions = build_recommended_questions(
                "irregular", keys, words=[], verbs=catalog, include_options=include_options,
            )
            self.assertEqual([q["field"] for q in questions], list(fields))
            self.assertEqual([q["term"] for q in questions], [chosen["infinitive"]] * 2)
            self.assertEqual([q["correct_answer"] for q in questions], [chosen[field] for field in fields])
            self.assertTrue(all(bool(q["options"]) == include_options for q in questions))

    def test_catalog_change_rejects_disappeared_units_and_duplicate_requests(self):
        key = vocabulary_content_id(WORD)
        with self.assertRaisesRegex(ValueError, "catálogo cambió"):
            build_recommended_questions("vocabulary", (key,), words=[dict(WORD, translation="otro")], verbs=[])
        with self.assertRaisesRegex(ValueError, "repetidas"):
            build_recommended_questions("vocabulary", (key, key), words=[WORD], verbs=[])

    def test_corrupt_database_is_reported_without_replacing_it(self):
        self.path.write_bytes(b"damaged SQLite")
        with self.assertRaises(sqlite3.DatabaseError):
            load_overview(self.path, words=[WORD], verbs=[], clock=lambda: day(0))
        self.assertEqual(self.path.read_bytes(), b"damaged SQLite")

    def test_large_catalog_projects_unique_units(self):
        words = [word(f"term {i}", f"translation {i}") for i in range(4500)]
        verbs = [verb(f"verb {i}", "Regular") for i in range(600)]
        overview = load_overview(self.path, words=words + words[:200], verbs=verbs, clock=lambda: day(0))
        counts = [len(group.recommended) for group in overview.categories.values()]
        self.assertEqual(counts, [4500, 2400, 0])
