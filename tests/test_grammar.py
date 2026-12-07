"""Contrato del motor de gramática con material ficticio."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from core.grammar import AnswerScope, Difficulty, ExerciseKind, SessionMode, build_session, grade_answer
from core.grammar_catalog import CatalogError, load_catalog, parse_catalog


FIXTURE = Path(__file__).parent / "fixtures" / "grammar_catalog_v1.json"


def document():
    return json.loads(FIXTURE.read_text(encoding="utf8"))


def lesson_in(catalog):
    return catalog["topics"][0]["lessons"][0]


def exercise_row(kind, **content):
    return dict(id=f"exercise.test-{kind}", concept_id="concept.subject-they", kind=kind,
                prompt="Consigna ficticia.", explanation="Explicación editorial.", **content)


def choice_row():
    return exercise_row("choice", correct_option_id="plays", options=[
        {"id": "play", "text": "play", "feedback": "El sujeto es de tercera persona singular."},
        {"id": "plays", "text": "plays"},
        {"id": "playing", "text": "playing"},
        {"id": "played", "text": "played"},
    ])


def order_row():
    tokens = [("second-dog", "dog"), ("my", "My"), ("period", "."), ("a", "a"),
              ("first-dog", "dog"), ("saw", "saw")]
    return exercise_row("order", tokens=[{"id": key, "text": text} for key, text in tokens],
                        orders=[["my", "first-dog", "saw", "a", "second-dog", "period"]])


def writing_row(kind="gap", *, answers, scope="sentence", **settings):
    return exercise_row(kind, answer_scope=scope, answers=answers, **settings)


def exercise_from(row):
    content = document()
    lesson_in(content)["exercises"] = [row]
    return parse_catalog(content).topics[0].lessons[0].exercises[0]


class GrammarAcceptanceTests(unittest.TestCase):
    def test_editorial_ids_full_sentence_variants_and_invalid_catalog(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "grammar.json"
            path.write_bytes(FIXTURE.read_bytes())
            catalog = load_catalog(path)
        topic = catalog.topics[0]
        lesson = topic.lessons[0]
        exercise = lesson.exercises[0]
        self.assertEqual((topic.id, lesson.id, exercise.concept_id, exercise.id), (
            "topic.pronouns", "lesson.subject-pronouns", "concept.subject-they",
            "exercise.subject-they-ready",
        ))
        self.assertTrue(grade_answer(exercise, "They are ready.").correct)
        self.assertTrue(grade_answer(exercise, "They're ready.").correct)
        self.assertFalse(grade_answer(exercise, "ready").correct)

        content = document()
        exercises = lesson_in(content)["exercises"]
        exercises.append(dict(exercises[0], id="exercise.full-question", kind="gap",
                              prompt="Escribe la pregunta completa: ___ or coffee?",
                              answers=["Tea or coffee?"]))
        question = parse_catalog(content).topics[0].lessons[0].exercises[1]
        self.assertTrue(grade_answer(question, "Tea or coffee?").correct)
        self.assertFalse(grade_answer(question, "tea").correct)

        exercises.append(exercises[0].copy())
        with self.assertRaisesRegex(CatalogError, "duplicado"):
            parse_catalog(content)
        exercises.pop()
        exercises[0]["concept_id"] = "concept.unknown"
        with self.assertRaisesRegex(CatalogError, "concepto inexistente"):
            parse_catalog(content)


class GrammarCatalogTests(unittest.TestCase):
    def test_schema_version_is_required_and_exact(self):
        for value in (0, 2, True, "1", 1.0):
            with self.subTest(value=value), self.assertRaisesRegex(CatalogError, "versión no compatible"):
                parse_catalog(dict(document(), schema_version=value))
        content = document()
        del content["schema_version"]
        with self.assertRaisesRegex(CatalogError, "schema_version"):
            parse_catalog(content)

    def test_load_checks_malformed_json_and_duplicate_object_keys(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "grammar.json"
            path.write_text("{", encoding="utf8")
            with self.assertRaisesRegex(CatalogError, "JSON de gramática inválido"):
                load_catalog(path)
            path.write_text('{"schema_version":1,"schema_version":1}', encoding="utf8")
            with self.assertRaisesRegex(CatalogError, "campos JSON.*duplicado"):
                load_catalog(path)
            path.write_text(FIXTURE.read_text(encoding="utf8"), encoding="utf-8-sig")
            self.assertEqual(load_catalog(path), parse_catalog(document()))

    def test_required_fields_unknown_fields_and_bad_field_types(self):
        for key in ("id", "kind", "concept_id", "prompt", "explanation", "answers", "answer_scope"):
            with self.subTest(key=key):
                row = writing_row(answers=["They read."])
                del row[key]
                with self.assertRaisesRegex(CatalogError, key):
                    exercise_from(row)
        for row, message in (
            (dict(choice_row(), correct_option="plays"), "campos desconocidos"),
            (dict(choice_row(), prompt=18), "prompt"),
            (writing_row(answers=["We read."], case_sensitive=1), "booleano"),
        ):
            with self.subTest(row=row), self.assertRaisesRegex(CatalogError, message):
                exercise_from(row)

    def test_ids_are_global_and_stable_across_edits_and_reordering(self):
        content = document()
        lesson = lesson_in(content)
        lesson["exercises"].append(choice_row())
        original = parse_catalog(content).topics[0].lessons[0]
        content["topics"][0]["title"] = "Otro título"
        lesson["concepts"][0]["title"] = "Nuevo título"
        lesson["exercises"].reverse()
        updated = parse_catalog(content).topics[0].lessons[0]
        self.assertEqual(updated.id, original.id)
        self.assertEqual(updated.concepts[0].id, original.concepts[0].id)
        self.assertEqual(updated.exercises, original.exercises[::-1])
        lesson["id"] = content["topics"][0]["id"]
        with self.assertRaisesRegex(CatalogError, "IDs editoriales.*duplicado"):
            parse_catalog(content)
        lesson["id"] = "Bad ID"
        with self.assertRaisesRegex(CatalogError, "ID editorial inválido"):
            parse_catalog(content)

    def test_multiple_exercises_reference_one_concept_in_different_lessons(self):
        content = document()
        lesson = lesson_in(content)
        content["topics"][0]["lessons"].append(dict(
            lesson, id="lesson.subject-review", concepts=[], exercises=[choice_row()],
        ))
        lessons = parse_catalog(content).topics[0].lessons
        self.assertNotEqual(lessons[0].exercises[0].id, lessons[1].exercises[0].id)
        self.assertEqual(lessons[0].exercises[0].concept_id, lessons[1].exercises[0].concept_id)
        self.assertEqual(lessons[0].concepts[0].examples[0].es, "Están listos.")
        self.assertIn("una sola persona", lessons[0].concepts[0].exceptions[0])
        self.assertEqual(lessons[0].concepts[0].common_errors[0].correction, "They are ready.")

    def test_types_and_difficulty_are_closed_in_schema_version_one(self):
        for row, field in ((dict(choice_row(), kind="unknown"), "kind"),
                           (dict(choice_row(), difficulty="expert"), "difficulty")):
            with self.subTest(field=field), self.assertRaisesRegex(CatalogError, field):
                exercise_from(row)

    def test_selection_rejects_duplicate_ids_labels_and_absent_correct_option(self):
        for conflicting, field in (({"id": "play", "text": "other"}, r"options\.id"),
                                   ({"id": "other", "text": "  PLAY  "}, r"options\.text")):
            row = choice_row()
            row["options"].append(conflicting)
            with self.subTest(field=field), self.assertRaisesRegex(CatalogError, field):
                exercise_from(row)
        with self.assertRaisesRegex(CatalogError, "opción correcta inexistente"):
            exercise_from(dict(choice_row(), correct_option_id="absent"))
        with self.assertRaisesRegex(CatalogError, "true y false"):
            exercise_from(dict(choice_row(), kind="true_false"))

    def test_writing_requires_nonblank_explicit_distinct_answers(self):
        for answers in ([], [" "], "They are ready.", ["They are ready.", "THEY ARE READY."]):
            with self.subTest(answers=answers), self.assertRaisesRegex(CatalogError, "answers"):
                exercise_from(writing_row(answers=answers))
        with self.assertRaisesRegex(CatalogError, "oración completa"):
            exercise_from(writing_row("correction", answers=["ready"], scope="fragment"))

    def test_order_validation_requires_every_token_id_exactly_once(self):
        for replacement in (["my", "period"], ["my", "first-dog", "saw", "a", "first-dog", "period"],
                            ["my", "first-dog", "saw", "a", "absent", "period"]):
            with self.subTest(replacement=replacement), self.assertRaisesRegex(CatalogError, "exactamente una vez"):
                exercise_from(dict(order_row(), orders=[replacement]))
        row = order_row()
        row["tokens"].append(row["tokens"][0].copy())
        with self.assertRaisesRegex(CatalogError, "tokens.id.*duplicado"):
            exercise_from(row)


class GrammarGradingTests(unittest.TestCase):
    def test_multiple_choice_uses_option_id_and_editorial_feedback(self):
        exercise = exercise_from(choice_row())
        result = grade_answer(exercise, "play")
        self.assertFalse(result.correct)
        self.assertEqual(result.answer, "play")
        self.assertEqual(result.exercise_id, exercise.id)
        self.assertEqual(result.concept_id, exercise.concept_id)
        self.assertEqual(result.solution, "plays")
        self.assertEqual(result.variants, ())
        self.assertEqual(result.explanation, exercise.explanation)
        self.assertEqual(result.option_feedback, "El sujeto es de tercera persona singular.")
        self.assertTrue(grade_answer(exercise, "plays").correct)
        self.assertFalse(grade_answer(exercise, "plays ").correct)
        self.assertIsNone(grade_answer(exercise, "unknown").option_feedback)

    def test_true_false_uses_same_selection_mechanism(self):
        exercise = exercise_from(exercise_row("true_false", options=[
            {"id": "true", "text": "Verdadero"}, {"id": "false", "text": "Falso"}
        ], correct_option_id="false"))
        self.assertFalse(grade_answer(exercise, "true").correct)
        result = grade_answer(exercise, "false")
        self.assertTrue(result.correct)
        self.assertEqual(result.solution, "Falso")

    def test_gap_fragment_and_sentence_keep_separate_expected_answers(self):
        fragment = exercise_from(writing_row(scope="fragment", answers=["in"]))
        sentence = exercise_from(writing_row(answers=["My birthday is in July."]))
        self.assertIs(fragment.response.scope, AnswerScope.FRAGMENT)
        self.assertIs(sentence.response.scope, AnswerScope.SENTENCE)
        self.assertTrue(grade_answer(fragment, "  in ").correct)
        self.assertFalse(grade_answer(fragment, "My birthday is in July.").correct)
        self.assertFalse(grade_answer(sentence, "in").correct)
        self.assertTrue(grade_answer(sentence, "My birthday is in July.").correct)

    def test_correction_accepts_only_explicit_contractions_and_correct_negation(self):
        exercise = exercise_from(writing_row("correction", answers=[
            "She doesn't like coffee.", "She does not like coffee.",
        ]))
        for value in (" She doesn’t   like coffee.  ", "SHE DOES NOT LIKE COFFEE."):
            with self.subTest(value=value):
                self.assertTrue(grade_answer(exercise, value).correct)
        for value in ("She doesn't likes coffee.", "She do not like coffee.", "She likes coffee.",
                      "She does like coffee.", "doesn't like", "She doesn't like coffee. / She likes coffee."):
            with self.subTest(value=value):
                self.assertFalse(grade_answer(exercise, value).correct)

    def test_transformation_requires_conjugation_and_negation(self):
        exercise = exercise_from(writing_row("transform", answers=[
            "He doesn't work at a hospital.", "He does not work at a hospital.",
        ]))
        self.assertTrue(grade_answer(exercise, "He doesn't work at a hospital.").correct)
        self.assertFalse(grade_answer(exercise, "He doesn't works at a hospital.").correct)
        self.assertFalse(grade_answer(exercise, "He works at a hospital.").correct)
        self.assertFalse(grade_answer(exercise, "Doesn't he work at a hospital?").correct)

    def test_directed_translation_only_accepts_declared_variants(self):
        exercise = exercise_from(writing_row("translation", answers=[
            "She is reading a book.", "She's reading a book.",
        ]))
        result = grade_answer(exercise, "She's reading a book.")
        self.assertTrue(result.correct)
        self.assertEqual(result.solution, "She is reading a book.")
        self.assertEqual(result.variants, ("She's reading a book.",))
        self.assertFalse(grade_answer(exercise, "She's reading.").correct)
        self.assertFalse(grade_answer(exercise, "She is reading a novel.").correct)
        self.assertFalse(grade_answer(exercise, "She’s   reading a book").correct)
        self.assertFalse(grade_answer(exercise, "  ").correct)

    def test_normalization_preserves_words_question_marks_and_internal_punctuation(self):
        exercise = exercise_from(writing_row(answers=["Let's eat, Grandma."], ignore_final_period=True))
        self.assertTrue(grade_answer(exercise, "  LET’S  eat, Grandma  ").correct)
        for wrong in ("Let's eat Grandma.", "Let's eat, Grandma?", "Let's eat, Grandma...",
                      "eat, Grandma.", "Grandma, let's eat."):
            with self.subTest(wrong=wrong):
                self.assertFalse(grade_answer(exercise, wrong).correct)
        exercise = exercise_from(writing_row(answers=["Tea or coffee?"], ignore_final_period=True))
        self.assertFalse(grade_answer(exercise, "Tea or coffee").correct)

    def test_case_can_be_assessed_and_accents_are_not_removed(self):
        exercise = exercise_from(writing_row(answers=["I ordered a café latte."], case_sensitive=True))
        self.assertTrue(grade_answer(exercise, "I ordered a cafe\u0301 latte.").correct)
        self.assertFalse(grade_answer(exercise, "i ordered a café latte.").correct)
        self.assertFalse(grade_answer(exercise, "I ordered a cafe latte.").correct)

    def test_ordering_allows_swapping_identical_occurrences_without_reusing_one(self):
        exercise = exercise_from(order_row())
        correct = ["my", "second-dog", "saw", "a", "first-dog", "period"]
        result = grade_answer(exercise, correct)
        self.assertTrue(result.correct)
        self.assertEqual(result.solution, "My dog saw a dog.")
        self.assertEqual(result.answer, tuple(correct))
        for wrong in (["my", "first-dog", "saw", "a", "first-dog", "period"],
                      ["my", "first-dog", "a", "saw", "second-dog", "period"],
                      correct[:-1], correct + ["period"], correct[:-1] + ["unknown"],
                      "My dog saw a dog."):
            with self.subTest(wrong=wrong):
                self.assertFalse(grade_answer(exercise, wrong).correct)

    def test_ordering_supports_multiple_declared_orders(self):
        row = exercise_row("order", tokens=[{"id": key, "text": word} for key, word in (
            ("today", "today"), ("they", "they"), ("work", "work"), ("period", "."),
        )], orders=[["they", "work", "today", "period"], ["today", "they", "work", "period"]])
        result = grade_answer(exercise_from(row), ("today", "they", "work", "period"))
        self.assertTrue(result.correct)
        self.assertEqual(result.variants, ("today they work.",))

    def test_practice_and_assessment_keep_help_evidence_separate(self):
        exercise = exercise_from(choice_row())
        assisted = grade_answer(exercise, "plays", assisted=True)
        assessment = grade_answer(exercise, "plays", mode=SessionMode.ASSESSMENT)
        self.assertTrue(assisted.correct)
        self.assertTrue(assisted.assisted)
        self.assertTrue(assisted.mode.allows_hints)
        self.assertTrue(assisted.mode.immediate_feedback)
        self.assertFalse(assessment.assisted)
        self.assertFalse(assessment.mode.allows_hints)
        self.assertFalse(assessment.mode.immediate_feedback)
        with self.assertRaisesRegex(ValueError, "solo puede registrarse en práctica"):
            grade_answer(exercise, "plays", mode=SessionMode.ASSESSMENT, assisted=True)


class GrammarSessionTests(unittest.TestCase):
    def setUp(self):
        self.content = document()
        self.rows = lesson_in(self.content)["exercises"]
        self.rows.extend((choice_row(), order_row(),
                          writing_row(answers=["They read."], difficulty="advanced")))
        self.catalog = parse_catalog(self.content)

    def test_mixed_sessions_seed_stably_shuffles_without_duplicates_or_global_state(self):
        original = build_session(self.catalog)
        plan = build_session(self.catalog, seed=27, count=3)
        self.rows.reverse()
        self.assertEqual(plan, build_session(parse_catalog(self.content), seed=27, count=3))
        self.assertEqual(len({exercise.id for exercise in plan.exercises}), 3)
        self.assertEqual(len({exercise.kind for exercise in plan.exercises}), 3)
        permutations = {tuple(exercise.id for exercise in build_session(self.catalog, seed=seed).exercises)
                        for seed in range(8)}
        self.assertGreater(len(permutations), 1)
        self.assertEqual(original, build_session(self.catalog))

    def test_options_may_shuffle_but_correct_key_remains_valid(self):
        original = build_session(self.catalog, kinds=[ExerciseKind.CHOICE]).exercises[0]
        self.assertEqual(build_session(self.catalog, kinds=["choice"], seed=4, shuffle_options=False).exercises,
                         (original,))
        variants = [build_session(self.catalog, kinds=["choice"], seed=seed).exercises[0] for seed in range(8)]
        orders = {tuple(option.id for option in exercise.response.options) for exercise in variants}
        self.assertGreater(len(orders), 1)
        self.assertTrue(all(grade_answer(exercise, "plays").correct for exercise in variants))

    def test_filters_and_custom_quantity_use_eligible_exercises(self):
        extra = document()["topics"][0]
        extra.update(id="topic.other", title="Otro tema ficticio")
        other_lesson = extra["lessons"][0]
        other_lesson.update(id="lesson.other", concepts=[], exercises=[
            dict(choice_row(), id="exercise.other-topic")
        ])
        self.content["topics"].append(extra)
        catalog = parse_catalog(self.content)
        plan = build_session(catalog, topic_id="topic.pronouns", difficulties=[Difficulty.ADVANCED],
                             kinds=["gap", "choice"], count=1, seed=15)
        self.assertEqual([exercise.id for exercise in plan.exercises], ["exercise.test-gap"])
        self.assertEqual(build_session(catalog, topic_id="topic.other").exercises[0].id, "exercise.other-topic")
        self.assertEqual(build_session(catalog, kinds=["true_false"]).exercises, ())
        with self.assertRaisesRegex(ValueError, "cantidad"):
            build_session(catalog, difficulties=["advanced"], count=2)
        with self.assertRaisesRegex(ValueError, "Tema inexistente"):
            build_session(catalog, topic_id="topic.unknown")

    def test_assessment_timer_is_only_a_session_setting(self):
        self.assertIsNone(build_session(self.catalog).timer_seconds)
        plan = build_session(self.catalog, count=1, mode="assessment", timer_seconds=60)
        self.assertIs(plan.mode, SessionMode.ASSESSMENT)
        self.assertEqual(plan.timer_seconds, 60)
        for mode, timer in (("practice", 60), ("assessment", 0), ("assessment", True)):
            with self.subTest(mode=mode, timer=timer), self.assertRaisesRegex(ValueError, "temporizador"):
                build_session(self.catalog, mode=mode, timer_seconds=timer)

    def test_core_runs_when_ui_and_storage_dependencies_are_unavailable(self):
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-B", "-c", """
import sys

def require_pure(event, args):
    if event == "import" and args[0].partition(".")[0] in (
        "gui", "tkinter", "_tkinter", "customtkinter", "PySide6", "sqlite3",
    ):
        raise AssertionError(args[0])

sys.addaudithook(require_pure)
from core.grammar import build_session, grade_answer
from core.grammar_catalog import load_catalog

session = build_session(load_catalog(sys.argv[1]), count=1, seed=40)
assert grade_answer(session.exercises[0], "They're ready.").correct
""", str(FIXTURE)],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True,
            encoding="utf8", timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
