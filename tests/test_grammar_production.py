"""Validación del recurso editorial de producción con el motor de 9A."""

from collections import Counter
from pathlib import Path
import re
import unicodedata
import unittest

from core.grammar import Difficulty, ExerciseKind, Ordering, Selection, Writing, build_session, grade_answer
from core.grammar_catalog import load_catalog


CATALOG_PATH = Path(__file__).resolve().parents[1] / "core" / "resources" / "grammar" / "catalog-v1.json"


def normalized_prompt(text):
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return " ".join(re.findall(r"\w+", "".join(char for char in decomposed
                                              if not unicodedata.combining(char))))


class GrammarProductionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog(CATALOG_PATH)
        cls.exercises = {
            exercise.id: exercise
            for topic in cls.catalog.topics for lesson in topic.lessons for exercise in lesson.exercises
        }

    def test_pronoun_lesson_loads_and_grades_a_positive_and_negative_per_concept(self):
        topic = next(topic for topic in self.catalog.topics if topic.id == "topic.pronouns")
        lesson = next(lesson for lesson in topic.lessons if lesson.id == "lesson.pronouns-basics")
        cases = (
            ("pronouns-subject", "pronouns-lina-and-i", "We", "Us"),
            ("pronouns-object", "pronouns-call-maya", "her", "hers"),
            ("pronouns-determiner", "pronouns-rover-battery", "its", "it's"),
            ("pronouns-independent", "pronouns-spare-key", "This key is mine.", "This key is my."),
        )
        self.assertEqual({concept.id for concept in lesson.concepts},
                         {f"concept.{concept}" for concept, *_ in cases})
        for concept, exercise_id, accepted, rejected in cases:
            with self.subTest(concept=concept):
                exercise = self.exercises[f"exercise.{exercise_id}"]
                self.assertIn(exercise, lesson.exercises)
                self.assertEqual(exercise.concept_id, f"concept.{concept}")
                self.assertTrue(grade_answer(exercise, accepted).correct)
                self.assertFalse(grade_answer(exercise, rejected).correct)
        key = self.exercises["exercise.pronouns-spare-key"]
        self.assertTrue(grade_answer(key, "This key is mine").correct)
        self.assertFalse(grade_answer(key, "mine").correct)

    def test_exercise_prompts_are_unique_after_normalization(self):
        prompts = [normalized_prompt(exercise.prompt) for exercise in self.exercises.values()]
        repetitions = [prompt for prompt, count in Counter(prompts).items() if count > 1]
        self.assertEqual(repetitions, [])

    def test_each_concept_has_examples_rules_and_multiple_linked_exercises(self):
        counts = Counter(exercise.concept_id for exercise in self.exercises.values())
        for topic in self.catalog.topics:
            for lesson in topic.lessons:
                for concept in lesson.concepts:
                    with self.subTest(concept=concept.id):
                        self.assertTrue(concept.rules)
                        self.assertTrue(concept.examples)
                        self.assertTrue(concept.common_errors)
                        self.assertGreaterEqual(counts[concept.id], 2)

    def test_declared_variants_are_accepted_and_written_blanks_are_rejected(self):
        for exercise in self.exercises.values():
            response = exercise.response
            if isinstance(response, Writing):
                for declared in response.answers:
                    with self.subTest(exercise=exercise.id, answer=declared):
                        self.assertTrue(grade_answer(exercise, declared).correct)
                with self.subTest(exercise=exercise.id):
                    self.assertFalse(grade_answer(exercise, "").correct)
                    self.assertFalse(grade_answer(exercise, "   ").correct)

    def test_all_options_are_gradeable_with_one_correct_key(self):
        for exercise in self.exercises.values():
            response = exercise.response
            if isinstance(response, Selection):
                with self.subTest(exercise=exercise.id):
                    graded = [option.id for option in response.options if grade_answer(exercise, option.id).correct]
                    self.assertEqual(graded, [response.correct_option_id])
                    self.assertFalse(grade_answer(exercise, "unknown-option").correct)

    def test_all_orderings_grade_and_reject_missing_and_misplaced_tokens(self):
        for exercise in self.exercises.values():
            response = exercise.response
            if isinstance(response, Ordering):
                with self.subTest(exercise=exercise.id):
                    visible = tuple(token.id for token in response.tokens)
                    self.assertFalse(grade_answer(exercise, visible).correct, "orden inicial resuelto")
                    for order in response.orders:
                        self.assertTrue(grade_answer(exercise, order).correct)
                        self.assertFalse(grade_answer(exercise, order[:-1]).correct)
                        self.assertFalse(grade_answer(exercise, order[:-1] + (order[0],)).correct)

    def test_to_be_short_answer_and_question_keep_contractions_and_punctuation_precise(self):
        for exercise_id, valid, invalid in (
            ("be-negative-bus", "The bus isn't full", "The bus doesn't be full."),
            ("be-short-no-they", "No, they're not.", "No, these aren't."),
            ("be-question-convert", "Are you free after lunch?", "You are free after lunch."),
        ):
            with self.subTest(exercise=exercise_id):
                exercise = self.exercises[f"exercise.{exercise_id}"]
                self.assertTrue(grade_answer(exercise, valid).correct)
                self.assertFalse(grade_answer(exercise, invalid).correct)

    def test_present_simple_keeps_base_forms_after_auxiliaries(self):
        for exercise_id, valid, invalid in (
            ("simple-third-do-go", "Ravi does the dishes before he goes upstairs.",
             "Ravi do the dishes before he go upstairs."),
            ("simple-question-convert", "Does the ferry leave before sunrise?",
             "Does the ferry leaves before sunrise?"),
            ("simple-negation-double-mark", "My neighbor doesn’t drive to work.",
             "My neighbor doesn't drives to work."),
            ("simple-frequency-never", "We never miss the train.", "We don't never miss the train."),
        ):
            with self.subTest(exercise=exercise_id):
                exercise = self.exercises[f"exercise.{exercise_id}"]
                self.assertTrue(grade_answer(exercise, valid).correct)
                self.assertFalse(grade_answer(exercise, invalid).correct)

    def test_prepositions_respect_time_variety_and_the_required_scope(self):
        for exercise_id, valid, invalid in (
            ("prep-time-clock", "at", "The train leaves at 7:35."),
            ("prep-time-weekend", "I cook on the weekend.", "I cook at the weekend."),
            ("prep-time-friday-morning", "The office opens on Friday morning.",
             "The office opens in Friday morning."),
            ("prep-relative-correct-front", "The taxi stops in front of the hotel.",
             "The taxi stops in front the hotel."),
        ):
            with self.subTest(exercise=exercise_id):
                exercise = self.exercises[f"exercise.{exercise_id}"]
                self.assertTrue(grade_answer(exercise, valid).correct)
                self.assertFalse(grade_answer(exercise, invalid).correct)

    def test_all_six_topics_have_original_prompts_and_all_formats(self):
        self.assertEqual({topic.id for topic in self.catalog.topics}, {
            "topic.pronouns", "topic.be", "topic.present-simple", "topic.prepositions",
            "topic.wh-questions", "topic.quantifiers",
        })
        global_ids = []
        for topic in self.catalog.topics:
            with self.subTest(topic=topic.id):
                exercises = [exercise for lesson in topic.lessons for exercise in lesson.exercises]
                self.assertTrue(20 <= len(exercises) <= 30)
                self.assertEqual({exercise.kind for exercise in exercises}, set(ExerciseKind))
                self.assertTrue({Difficulty.BEGINNER, Difficulty.INTERMEDIATE}.issubset(
                    exercise.difficulty for exercise in exercises))
                self.assertTrue(all(exercise.hints for exercise in exercises))
                global_ids.extend(exercise.id for exercise in exercises)
        self.assertEqual(len(global_ids), len(set(global_ids)))
        self.assertTrue(120 <= len(global_ids) <= 180)
        self.assertEqual({exercise.difficulty for exercise in self.exercises.values()}, set(Difficulty))

    def test_wh_questions_distinguish_subject_object_and_quantity(self):
        for exercise_id, valid, invalid in (
            ("wh-who-object", "Who does Lina invite?", "Who invites Lina?"),
            ("wh-who-subject", "Who runs the workshop?", "Who does runs the workshop?"),
            ("wh-how-many-chairs", "How many chairs do we need?", "How much chairs do we need?"),
            ("wh-be-direct-order", "Where is the spare cable?", "Where the spare cable is?"),
        ):
            with self.subTest(exercise=exercise_id):
                exercise = self.exercises[f"exercise.{exercise_id}"]
                self.assertTrue(grade_answer(exercise, valid).correct)
                self.assertFalse(grade_answer(exercise, invalid).correct)

    def test_quantifiers_keep_equivalent_forms_and_distinguish_negation_from_choice(self):
        for exercise_id, valid, invalid in (
            ("quant-indefinite-somebody", "Somebody", "Something"),
            ("quant-indefinite-nothing", "I heard nothing", "I didn't hear nothing."),
            ("quant-no-double-negative", "We do not have any markers.", "We do not have no markers."),
            ("quant-any-free-choice", "op-any", "op-every"),
            ("quant-every-agreement", "op-needs", "op-need"),
        ):
            with self.subTest(exercise=exercise_id):
                exercise = self.exercises[f"exercise.{exercise_id}"]
                self.assertTrue(grade_answer(exercise, valid).correct)
                self.assertFalse(grade_answer(exercise, invalid).correct)

    def test_session_mixes_formats_and_filters_and_rejects_excessive_quantity(self):
        filters = dict(topic_id="topic.be", difficulties=[Difficulty.INTERMEDIATE],
                       kinds=[ExerciseKind.CORRECTION, ExerciseKind.TRANSFORM])
        available = build_session(self.catalog, **filters).exercises
        self.assertGreater(len(available), 4)
        plan = build_session(self.catalog, **filters, count=4, seed=31)
        self.assertEqual(plan, build_session(self.catalog, **filters, count=4, seed=31))
        self.assertTrue(set(plan.exercises).issubset(available))
        self.assertEqual(len(set(plan.exercises)), 4)
        self.assertTrue(all(item.difficulty is Difficulty.INTERMEDIATE for item in plan.exercises))
        self.assertEqual({item.kind for item in available}, set(filters["kinds"]))
        with self.assertRaisesRegex(ValueError, "cantidad"):
            build_session(self.catalog, **filters, count=len(available) + 1)
