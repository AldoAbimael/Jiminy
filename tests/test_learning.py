"""Contratos del núcleo adaptativo con catálogos ficticios y reloj fijo."""

from datetime import datetime, timedelta, timezone
import unittest

from core.learning import (
    Attempt,
    LearningHistory,
    LearningPolicy,
    LearningStatus,
    advance,
    attempt_from_result,
    recommend,
    status_at,
    verb_content_id,
    vocabulary_content_id,
)


START = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
WORD = {"id": 87, "word": "bank", "translation": "orilla", "book": "Libro 1",
        "lessons": [21, 22], "example": "They sat on the bank."}
VERB = {"id": 21, "infinitive": "write", "type": "Irregular", "block": "Bloque 2"}


def day(number):
    return START + timedelta(days=number)


def answer(index=0, when=START, correct=True, **changes):
    fields = dict(event_id=f"session:{index}", session_module="vocabulary",
                  source_module="vocabulary", field="translation",
                  content_id=vocabulary_content_id(WORD), answer="orilla" if correct else "",
                  correct=correct, timed_out=False, answered_at=when)
    return Attempt(**(fields | changes))


class ContentIdentityTests(unittest.TestCase):
    def test_vocabulary_identity_survives_reimport_and_renumbering(self):
        original = vocabulary_content_id(WORD)
        imported = dict(WORD, id=1, word=" BANK ", translation="ORILLA ",
                        lessons=[22, "21", 22], example="A new example.")
        self.assertEqual(vocabulary_content_id(imported), original)
        other = dict(WORD, id=1, word="desk", translation="escritorio")
        reordered = [dict(other, id=87), imported]
        self.assertEqual(
            {vocabulary_content_id(w) for w in (WORD, other)},
            {vocabulary_content_id(w) for w in reordered},
        )

    def test_legacy_lesson_range_uses_same_identity(self):
        old = dict(WORD, block="Lessons 21–22", lesson=21, lessons=[])
        self.assertEqual(vocabulary_content_id(old), vocabulary_content_id(WORD))

    def test_vocabulary_distinguishes_senses_books_lessons_and_fields(self):
        variants = [
            vocabulary_content_id(WORD),
            vocabulary_content_id(dict(WORD, translation="banco")),
            vocabulary_content_id(dict(WORD, book="Libro 2")),
            vocabulary_content_id(dict(WORD, lessons=[23])),
            vocabulary_content_id(WORD, field="spelling"),
        ]
        self.assertEqual(len(set(variants)), len(variants))

    def test_verb_identity_uses_type_block_and_assessed_field(self):
        past = verb_content_id(VERB, "past_simple")
        self.assertEqual(verb_content_id(dict(VERB, id=1), "past_simple"), past)
        self.assertEqual(len({
            past,
            verb_content_id(VERB, "past_participle"),
            verb_content_id(dict(VERB, type="Regular"), "past_simple"),
            verb_content_id(dict(VERB, block="Bloque 3"), "past_simple"),
        }), 4)
        self.assertNotEqual(vocabulary_content_id(WORD), past)

    def test_review_uses_origin_and_field_from_snapshot(self):
        question = {"verb": VERB, "field": "past_simple"}
        direct = attempt_from_result("normal:0", "verbs", question, "wrote", True,
                                     clock=lambda: START)
        review = attempt_from_result(
            "review:0", "review", dict(question, source_module="verbs", review_key="legacy"),
            "wrote", True, clock=lambda: day(1), available=[direct.content_id],
        )
        self.assertEqual((review.source_module, review.session_module), ("verbs", "review"))
        self.assertEqual(review.content_id, direct.content_id)
        history = LearningHistory()
        history.record_once(direct)
        history.record_once(review)
        self.assertEqual(history.state_for(direct.content_id).attempts, 2)

    def test_review_does_not_guess_from_partial_or_ambiguous_snapshot(self):
        key = vocabulary_content_id(WORD)
        for question, available in (
            ({"term": "bank", "correct_answer": "orilla"}, [key]),
            ({"word": WORD}, [key, key]),
            ({"word": WORD}, []),
        ):
            with self.subTest(question=question, available=available):
                attempt = attempt_from_result(
                    "review:0", "review", dict(question, source_module="vocabulary"),
                    "orilla", True, clock=lambda: START, available=available,
                )
                history = LearningHistory()
                self.assertEqual(history.record_once(attempt), "inserted")
                self.assertIsNone(attempt.content_id)
                self.assertEqual(history.attempts, (attempt,))
                self.assertIsNone(history.state_for(key))

    def test_verb_fields_accumulate_independently(self):
        history = LearningHistory()
        past = verb_content_id(VERB, "past_simple")
        participle = verb_content_id(VERB, "past_participle")
        for index, field in enumerate(("past_simple", "past_participle")):
            attempt = attempt_from_result(f"verbs:{index}", "verbs", {"verb": VERB, "field": field},
                                          "wrote", index == 0, clock=lambda: START)
            history.record_once(attempt)
        self.assertEqual(history.state_for(past).accuracy, 1)
        self.assertEqual(history.state_for(participle).accuracy, 0)

    def test_legacy_verb_review_without_field_remains_unassociated(self):
        translation = verb_content_id(VERB, "translation")
        review = attempt_from_result(
            "review:0", "review", {"verb": VERB, "source_module": "verbs"},
            "wrote", True, clock=lambda: START, available=[translation],
        )
        self.assertIsNone(review.field)
        self.assertIsNone(review.content_id)
        with self.assertRaises(ValueError):
            attempt_from_result("verbs:0", "verbs", {"verb": VERB}, "wrote", True,
                                clock=lambda: START)


class RecordingTests(unittest.TestCase):
    def test_response_id_deduplicates_even_after_later_attempt(self):
        history = LearningHistory()
        first = answer()
        history.record_once(first)
        history.record_once(answer(1, day(1), correct=False))
        before = history.state_for(first.content_id)
        self.assertEqual(history.record_once(answer()), "already_recorded")
        self.assertEqual(history.state_for(first.content_id), before)
        self.assertEqual(len(history.attempts), 2)

    def test_same_response_id_with_different_payload_is_rejected(self):
        history = LearningHistory()
        first = answer()
        history.record_once(first)
        before = history.state_for(first.content_id)
        for conflicting in (answer(correct=False), answer(when=day(1)), answer(answer="ribera")):
            with self.subTest(attempt=conflicting):
                with self.assertRaises(ValueError):
                    history.record_once(conflicting)
        self.assertEqual(history.attempts, (first,))
        self.assertEqual(history.state_for(first.content_id), before)

    def test_clock_is_captured_once_and_normalized_to_utc(self):
        observed = []
        local = START.astimezone(timezone(timedelta(hours=-6)))

        def clock():
            observed.append(local)
            return local

        event = attempt_from_result("original:0", "vocabulary", {"word": WORD}, "orilla", True,
                                    clock=clock)
        history = LearningHistory()
        history.record_once(event)
        history.record_once(event)
        self.assertEqual(observed, [local])
        self.assertEqual(event.answered_at, START)
        self.assertIs(event.answered_at.tzinfo, timezone.utc)
        self.assertEqual(event.event_id, "original:0")

    def test_only_submitted_answers_count_even_without_session_completion(self):
        history = LearningHistory()
        first = answer(event_id="cancelled-session:0")
        history.record_once(first)
        history.record_once(answer(1, correct=False, timed_out=True,
                                   event_id="cancelled-session:1"))
        state = history.state_for(first.content_id)
        self.assertEqual((state.attempts, state.correct, state.errors), (2, 1, 1))
        self.assertEqual(state.accuracy, 0.5)
        self.assertEqual(state.stage, 0)
        self.assertEqual(state.due_at, day(1))

    def test_rejects_naive_timestamp_and_correct_timeout(self):
        with self.assertRaises(ValueError):
            answer(when=START.replace(tzinfo=None))
        with self.assertRaises(ValueError):
            answer(timed_out=True)

    def test_late_attempt_recomputes_due_date_in_chronological_order(self):
        first, second = answer(), answer(1, day(1))
        history = LearningHistory()
        history.record_once(second)
        history.record_once(first)
        self.assertEqual(history.state_for(first.content_id), advance(advance(None, first), second))
        self.assertEqual(history.state_for(first.content_id).due_at, day(4))


class SpacingTests(unittest.TestCase):
    def test_progression_and_fallback_after_error(self):
        state = None
        for index, (when, due) in enumerate(((0, 1), (1, 4), (4, 11), (11, 25))):
            state = advance(state, answer(index, day(when)))
            self.assertEqual((state.stage, state.due_at), (index + 1, day(due)))
        self.assertEqual(status_at(state, day(12)), LearningStatus.MASTERED)
        self.assertEqual(status_at(state, day(25)), LearningStatus.DUE)
        failed = advance(state, answer(4, day(12), correct=False))
        self.assertEqual((failed.stage, failed.due_at), (0, day(13)))
        self.assertEqual(failed.accuracy, 0.8)
        self.assertEqual(status_at(failed, day(12)), LearningStatus.LEARNING)

    def test_exact_due_boundary_and_early_success(self):
        state = advance(None, answer())
        just_before = day(1) - timedelta(minutes=1)
        self.assertEqual(status_at(state, just_before), LearningStatus.LEARNING)
        early = advance(state, answer(1, just_before))
        self.assertEqual((early.stage, early.due_at, early.attempts), (1, day(1), 2))
        self.assertEqual(status_at(early, day(1)), LearningStatus.DUE)
        on_time = advance(early, answer(2, day(1)))
        self.assertEqual((on_time.stage, on_time.due_at), (2, day(4)))

    def test_mastered_stage_is_capped_and_reviews_are_renewed(self):
        policy = LearningPolicy((2, 5))
        first = advance(None, answer(), policy)
        second = advance(first, answer(1, day(2)), policy)
        mastered = advance(second, answer(2, day(7)), policy)
        self.assertEqual((first.due_at, second.due_at, mastered.due_at), (day(2), day(7), day(12)))
        self.assertEqual(mastered.stage, 2)
        self.assertEqual(status_at(mastered, day(8), policy), LearningStatus.MASTERED)
        failed = advance(mastered, answer(3, day(8), correct=False), policy)
        self.assertEqual((failed.stage, failed.due_at), (0, day(9)))

    def test_invalid_policies_are_rejected(self):
        for intervals in (None, {1, 3}, (), (0,), (3, 1), (1, 1), (True,), (1.5,)):
            with self.subTest(intervals=intervals), self.assertRaises(ValueError):
                LearningPolicy(intervals)

    def test_no_attempts_means_new(self):
        self.assertEqual(status_at(None, START), LearningStatus.NEW)


class RecommendationTests(unittest.TestCase):
    def test_empty_catalog_and_zero_limit(self):
        self.assertEqual(recommend([], {}, START, 10), [])
        self.assertEqual(recommend(["new"], {}, START, 0), [])

    def test_prioritizes_due_then_learning_then_new_and_excludes_unavailable(self):
        def state(key, when):
            return advance(None, answer(when=when, content_id=key))

        states = {"due-first": state("due-first", day(-3)), "due-next": state("due-next", day(-2)),
                  "learning": state("learning", START), "removed": state("removed", day(-5))}
        catalog = ["n2", "due-next", "n1", "due-first", "n1", "learning"]
        self.assertEqual(recommend(catalog, states, START, 4),
                         ["due-first", "due-next", "learning", "n1"])
        self.assertEqual(recommend(reversed(catalog), states, START, 5),
                         ["due-first", "due-next", "learning", "n1", "n2"])

    def test_same_due_date_breaks_ties_by_key_and_mastered_waits(self):
        policy = LearningPolicy((1,))
        history = LearningHistory(policy)
        for index, (key, when) in enumerate((("b", day(-1)), ("a", day(-1)), ("mastered", START))):
            history.record_once(answer(index, when, content_id=key))
        catalog = ["b", "mastered", "a"]
        self.assertEqual(recommend(catalog, history.states, START, 4, policy), ["a", "b"])
        self.assertEqual(recommend(catalog, history.states, day(1), 4, policy), ["a", "b", "mastered"])

    def test_rejects_negative_and_noninteger_limits(self):
        for limit in (-1, True, 2.5):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                recommend([], {}, START, limit)
