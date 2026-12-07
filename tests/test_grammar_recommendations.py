"""Proyección gramatical y recomendaciones sobre bases aisladas."""

from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from core import config_store, profile_store
from core.grammar import Selection, grade_answer
from core.grammar_catalog import load_production_catalog
from core.learning import LearningPolicy, LearningStatus, grammar_content_id
from core.learning_integration import LearningIntegration, capture_grammar_answer
from core.learning_presentation import build_grammar_practice, load_overview
from core.learning_store import SQLiteLearningStore
from test_learning import day


class GrammarRecommendationTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "learning.sqlite3"
        self.catalog = load_production_catalog()
        self.exercises = {exercise.id: exercise for topic in self.catalog.topics
                          for lesson in topic.lessons for exercise in lesson.exercises}

    def save(self, key, index, *, assisted=False, removed=False, when=-4):
        exercise = self.exercises[f"exercise.{key}"]
        if removed:
            exercise = replace(exercise, concept_id="concept.removed-from-catalog")
        response = exercise.response
        answer = response.correct_option_id if isinstance(response, Selection) else response.answers[0]
        event = capture_grammar_answer(event_id=f"grammar:{index}", session_id="grammar", exercise=exercise,
                                       grade=grade_answer(exercise, answer, assisted=assisted), captured_at=day(when))
        LearningIntegration(self.database, self.database.with_suffix(".json")).save([event])
        return event.attempt.content_id

    def overview(self):
        return load_overview(self.database, words=[], verbs=[], grammar=self.catalog, clock=lambda: day(0))

    def test_production_catalog_projects_28_keys_in_missing_and_v1_databases_without_writes(self):
        def assert_new():
            overview = self.overview()
            self.assertEqual(overview.categories["grammar"].counts[LearningStatus.NEW], 28)
            self.assertEqual(len(overview.categories["grammar"].recommended), 28)
            self.assertIsNone(overview.accuracy)
            self.assertEqual(overview.assisted_attempts, 0)

        assert_new()
        self.assertFalse(self.database.exists())
        fixture = Path(__file__).parent / "fixtures" / "learning_schema_v1.sql"
        with closing(sqlite3.connect(self.database)) as db, db:
            db.executescript(fixture.read_text(encoding="utf8"))
            db.execute("INSERT INTO policy VALUES (1, 1, '[1, 3, 7]')")
        before = self.database.read_bytes()
        assert_new()
        self.assertEqual(self.database.read_bytes(), before)

    def test_assisted_stays_new_and_due_is_first_with_retired_history_kept_separate(self):
        due = self.save("pronouns-projector", 0)
        assisted = self.save("pronouns-call-maya", 1, assisted=True)
        retired = self.save("pronouns-you-plural", 2, removed=True)
        self.assertNotEqual(due, assisted)
        before = self.database.read_bytes()
        overview = self.overview()
        group = overview.categories["grammar"]
        self.assertEqual(group.recommended[0], due)
        self.assertIn(assisted, group.recommended)
        self.assertNotIn(retired, group.recommended)
        self.assertEqual(group.counts[LearningStatus.NEW], 27)
        self.assertEqual((group.attempts, group.correct, overview.retired_attempts), (1, 1, 1))
        self.assertEqual((overview.assisted_attempts, overview.assisted_correct, overview.grammar_practices), (1, 1, 1))
        self.assertEqual(self.database.read_bytes(), before)

    def test_recommendation_uses_exact_concepts_and_avoids_last_exercise_when_possible(self):
        key = self.save("pronouns-projector", 0)
        other = grammar_content_id(self.exercises["exercise.pronouns-call-maya"].concept_id)
        plan = build_grammar_practice(self.database, self.catalog, [key, other], seed=9)
        self.assertEqual([grammar_content_id(item.concept_id) for item in plan.exercises], [key, other])
        self.assertNotEqual(plan.exercises[0].id, "exercise.pronouns-projector")
        self.assertEqual(plan, build_grammar_practice(self.database, self.catalog, [key, other], seed=9))
        with self.assertRaisesRegex(ValueError, "catálogo cambió"):
            build_grammar_practice(self.database, self.catalog, [key, grammar_content_id("concept.retired")])
        with self.assertRaisesRegex(ValueError, "únicos"):
            build_grammar_practice(self.database, self.catalog, [key, key])

    def test_grammar_statuses_respect_policy_and_exclude_mastered_from_practice(self):
        with SQLiteLearningStore(self.database, policy=LearningPolicy((1, 3))):
            pass
        due = self.save("pronouns-projector", 0, when=-4)
        studying = self.save("pronouns-call-maya", 1, when=0)
        mastered = self.save("pronouns-rover-battery", 2, when=-1)
        self.save("pronouns-rover-battery", 3, when=0)
        overview = self.overview()
        group = overview.categories["grammar"]
        self.assertEqual(group.counts, {LearningStatus.DUE: 1, LearningStatus.LEARNING: 1,
                                        LearningStatus.MASTERED: 1, LearningStatus.NEW: 25})
        self.assertEqual(group.recommended[:2], (due, studying))
        self.assertNotIn(mastered, group.recommended)

    def test_export_of_legacy_database_preserves_version_and_profile(self):
        root = self.database.parent
        fixture = Path(__file__).parent / "fixtures" / "learning_schema_v1.sql"
        with closing(sqlite3.connect(self.database)) as db, db:
            db.executescript(fixture.read_text(encoding="utf8"))
            db.execute("INSERT INTO policy VALUES (1, 1, '[1, 3, 7, 14]')")
        before = self.database.read_bytes()
        with (patch.object(config_store, "CONFIG_JSON", root / "config.json"),
              patch.object(profile_store, "PROFILE_JSON", root / "profile.json")):
            profile_store.record_exam("old", "vocabulary", 1, 1)
            integration = LearningIntegration(self.database, root / "vault.json")
            archive = integration.export(root / "progress.zip")
        restored = root / "restored.sqlite3"
        with ZipFile(archive) as bundle:
            self.assertIsNone(bundle.testzip())
            self.assertIn(b'"module": "vocabulary"', bundle.read("data/profile.json"))
            restored.write_bytes(bundle.read("data/learning.sqlite3"))
        self.assertEqual(self.database.read_bytes(), before)
        with SQLiteLearningStore(restored, read_only=True) as store:
            self.assertEqual(store.snapshot().schema_version, 1)
