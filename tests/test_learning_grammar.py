"""Contrato de persistencia gramatical con SQLite y bóvedas temporales."""
from contextlib import closing
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
import unittest
from unittest.mock import patch

from core.difficult_store import load_vault, pending_errors
from core.grammar import SessionMode, grade_answer
from core.grammar_catalog import load_catalog
from core.grammar_snapshot import exercise_from_grammar_snapshot
from core.learning import LearningHistory, LearningPolicy, grammar_content_id
from core.learning_integration import AnswerQueue, LearningIntegration, capture_answer, capture_grammar_answer
from core.learning_store import SQLiteLearningStore
from test_grammar import choice_row, exercise_from, order_row
from test_learning import VERB, WORD, day


class GrammarPersistenceTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.database = root / "learning.sqlite3"
        self.vault = root / "errors.json"
        self.integration = LearningIntegration(self.database, self.vault)
        fixture = Path(__file__).parent / "fixtures" / "grammar_catalog_v1.json"
        self.first = load_catalog(fixture).topics[0].lessons[0].exercises[0]
        self.second = replace(self.first, id="exercise.subject-they-here",
                              prompt="Escribe «Están aquí» con they.", explanation="They concuerda con are.",
                              response=replace(self.first.response, answers=("They are here.", "They're here.")))
        self.key = grammar_content_id(self.first.concept_id)

    def capture(self, exercise, answer, index=0, *, assisted=False, when=None, review=False):
        return capture_grammar_answer(
            event_id=f"session-a:{index}", session_id="session-a", exercise=exercise,
            grade=grade_answer(exercise, answer, assisted=assisted),
            captured_at=when if when is not None else day(index), review=review,
        )

    def test_two_exercises_share_concept_and_only_independent_counts_after_reopen(self):
        load_vault(self.vault)
        independent = self.capture(self.first, "They're ready.")
        assisted = self.capture(self.second, "They is here.", 1, assisted=True)
        with SQLiteLearningStore(self.database) as store:
            self.assertEqual(store.record_once(independent.attempt, snapshot=independent.question), "inserted")
            initial = store.state_for(self.key)
            self.assertEqual(store.record_once(independent.attempt, snapshot=independent.question), "already_recorded")
            self.assertEqual(store.record_once(assisted.attempt, snapshot=assisted.question), "inserted")
            self.assertEqual(store.state_for(self.key), initial)
        self.assertEqual(self.integration.deliver(), 2)
        with SQLiteLearningStore(self.database) as store:
            self.assertEqual(store.attempts, (independent.attempt, assisted.attempt))
            self.assertEqual({attempt.content_id for attempt in store.attempts}, {self.key})
            self.assertEqual(list(store.states), [self.key])
            state = store.state_for(self.key)
            self.assertEqual((state.attempts, state.correct, state.stage, state.accuracy), (1, 1, 1, 1.0))
            self.assertEqual((state.last_practice, state.due_at), (day(0), day(0) + timedelta(days=1)))
            self.assertEqual(store.progress().assisted_attempts, 1)
            self.assertEqual(store.progress().assisted_correct, 0)
            self.assertEqual(store.editorial_snapshot(assisted.attempt.event_id), assisted.question)
            self.assertEqual(store.pending_deliveries(), ())
        self.assertEqual(load_vault(self.vault)["items"], [])

    def test_assisted_only_does_not_create_evidence_and_omissions_do_not_enqueue(self):
        assisted = self.capture(self.first, "They are ready.", assisted=True)
        omitted = capture_grammar_answer(
            event_id="session-a:1", session_id="session-a", exercise=self.second,
            grade=None, captured_at=day(1),
        )
        self.assertIsNone(omitted)
        self.integration.save([assisted])
        self.assertEqual(self.integration.deliver(), 1)
        with SQLiteLearningStore(self.database) as store:
            self.assertEqual(store.states, {})
            self.assertEqual(store.attempts, (assisted.attempt,))
            self.assertEqual(store.progress().assisted_correct, 1)
        self.assertFalse(self.vault.exists())

    def test_snapshot_round_trips_all_mechanisms_after_acknowledgment_and_backup(self):
        choice = exercise_from(choice_row())
        ordered = exercise_from(order_row())
        samples = (
            (self.first, "  They’re ready. "),
            (choice, choice.response.correct_option_id),
            (ordered, ordered.response.orders[0]),
        )
        captured = [
            capture_grammar_answer(
                event_id=f"assessment:{index}", session_id="assessment", exercise=exercise,
                grade=grade_answer(exercise, answer, mode=SessionMode.ASSESSMENT),
                captured_at=day(index),
            )
            for index, (exercise, answer) in enumerate(samples)
        ]
        self.integration.save(captured)
        self.assertEqual(self.integration.deliver(), 3)
        backup = self.database.with_name("backup.sqlite3")
        with SQLiteLearningStore(self.database, read_only=True) as store:
            self.assertEqual(store.pending_deliveries(), ())
            store.backup_to(backup)
        with SQLiteLearningStore(backup, read_only=True) as store:
            for result, (exercise, answer) in zip(captured, samples):
                with self.subTest(kind=exercise.kind):
                    snapshot = store.editorial_snapshot(result.attempt.event_id)
                    self.assertEqual(snapshot, result.question)
                    self.assertEqual(snapshot["mode"], "assessment")
                    self.assertEqual(snapshot["session_id"], "assessment")
                    self.assertEqual(snapshot["answer"], list(answer) if isinstance(answer, tuple) else answer)
                    retained = exercise_from_grammar_snapshot(snapshot)
                    self.assertEqual(retained, exercise)
                    self.assertTrue(grade_answer(retained, answer).correct)

    def test_conflicting_attempts_and_snapshots_are_rejected_after_delivery(self):
        original = self.capture(self.first, "They're ready.")
        self.integration.save([original])
        self.integration.deliver()
        revised = deepcopy(original.question)
        revised["exercise"]["prompt"] += " Segunda versión."
        with SQLiteLearningStore(self.database) as store:
            before = store.snapshot()
            for attempt, payload in (
                (replace(original.attempt, correct=False), original.question),
                (replace(original.attempt, answered_at=day(1)), original.question),
                (original.attempt, revised),
            ):
                with self.subTest(attempt=attempt, prompt=payload["exercise"]["prompt"]):
                    with self.assertRaisesRegex(ValueError, "resultado distinto"):
                        store.record_once(attempt, snapshot=payload)
                    self.assertEqual(store.snapshot(), before)
            self.assertEqual(store.record_once(original.attempt, snapshot=original.question), "already_recorded")
            self.assertEqual(store.editorial_snapshot(original.attempt.event_id), original.question)

    def seed_legacy_database(self):
        schema = Path(__file__).parent / "fixtures" / "learning_schema_v1.sql"
        with closing(sqlite3.connect(self.database)) as db, db:
            db.executescript(schema.read_text(encoding="utf8"))
            db.execute("INSERT INTO policy VALUES (1, 1, '[1, 2, 7]')")
        word = capture_answer("vocabulary", dict(word=WORD, term="bank", correct_answer="orilla"),
                              "mesa", False, "old:word", clock=lambda: day(0))
        verb = capture_answer("verbs", dict(verb=VERB, term="write", field="past_simple", correct_answer="wrote"),
                              "wrote", True, "old:verb", clock=lambda: day(1))
        self.integration.save([word, verb])
        return word, verb

    def test_legacy_database_opens_without_upgrade_then_migrates_preserving_all_rows(self):
        old = self.seed_legacy_database()
        before = self.database.read_bytes()
        with SQLiteLearningStore(self.database, read_only=True) as store:
            prior = store.snapshot()
            self.assertEqual(prior.schema_version, 1)
            self.assertEqual(store.progress().assisted_attempts, 0)
            self.assertIsNone(store.editorial_snapshot(old[0].attempt.event_id))
        self.assertEqual(self.database.read_bytes(), before)
        wrong = self.capture(self.first, "They is ready.", 2)
        self.integration.save_evaluated(wrong)
        with SQLiteLearningStore(self.database, read_only=True) as store:
            current = store.snapshot()
            self.assertEqual(current.schema_version, 2)
            self.assertEqual(current.policy, LearningPolicy((1, 2, 7)))
            self.assertEqual(current.attempts[:2], prior.attempts)
            self.assertTrue(all(not attempt.assisted for attempt in current.attempts[:2]))
            self.assertEqual(current.pending_deliveries[:2], prior.pending_deliveries)
            self.assertEqual({key: current.states[key] for key in prior.states}, prior.states)
        self.assertEqual(self.integration.deliver(), 3)
        self.assertEqual([item["module"] for item in pending_errors(path=self.vault)], ["vocabulary"])
        self.assertEqual([item["module"] for item in pending_errors("grammar", self.vault)], ["grammar"])

    def test_rollback_leaves_legacy_schema_intact_when_first_grammar_delivery_insert_fails(self):
        self.seed_legacy_database()
        with SQLiteLearningStore(self.database, read_only=True) as store:
            prior = store.snapshot()
        event = self.capture(self.first, "They are ready.")
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("""CREATE TRIGGER reject_grammar BEFORE INSERT ON pending_deliveries
                         WHEN NEW.event_id = 'session-a:0'
                         BEGIN SELECT RAISE(ABORT, 'fallo en el commit gramatical'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "fallo en el commit gramatical"):
            self.integration.save_evaluated(event)
        with SQLiteLearningStore(self.database, read_only=True) as store:
            self.assertEqual(store.snapshot(), prior)
        with closing(sqlite3.connect(self.database)) as db, db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(attempts)")}
            self.assertTrue({"assisted", "editorial_snapshot"}.isdisjoint(columns))
            db.execute("DROP TRIGGER reject_grammar")
        self.integration.save_evaluated(event)
        with SQLiteLearningStore(self.database) as store:
            self.assertEqual(store.snapshot().schema_version, 2)
            self.assertEqual(store.editorial_snapshot(event.attempt.event_id), event.question)

    def test_reopen_after_sqlite_commit_then_recover_with_the_existing_answer_queue(self):
        event = self.capture(self.first, "They is ready.")
        self.integration.save_evaluated(event)
        with patch("core.difficult_store.record_grammar_answer", side_effect=OSError("bóveda temporal")):
            with self.assertRaisesRegex(OSError, "bóveda temporal"):
                self.integration.deliver()
        self.assertFalse(self.vault.exists())
        reopened = LearningIntegration(self.database, self.vault)
        notifications = []
        queue = AnswerQueue(reopened, lambda *args: notifications.append(args))
        self.addCleanup(queue.close)
        queue.submit(event)
        deadline = monotonic() + 5
        pause = Event()
        while queue.busy and monotonic() < deadline:
            queue.poll()
            pause.wait(.005)
        self.assertFalse(queue.busy)
        self.assertFalse(queue.pending)
        self.assertEqual(notifications, [("save", None, None), ("deliver", 1, None)])
        with SQLiteLearningStore(self.database) as store:
            self.assertEqual(store.attempts, (event.attempt,))
            self.assertEqual(store.pending_deliveries(), ())
        self.assertEqual(load_vault(self.vault)["processed_events"], [event.attempt.event_id])

    def test_reopen_after_vault_write_and_before_confirmation_does_not_repeat_mistake(self):
        event = self.capture(self.first, "They is ready.")
        self.integration.save([event])
        with patch.object(SQLiteLearningStore, "confirm_delivery", side_effect=OSError("confirmación")):
            with self.assertRaisesRegex(OSError, "confirmación"):
                self.integration.deliver()
        before = self.vault.read_bytes()
        with SQLiteLearningStore(self.database, read_only=True) as store:
            self.assertEqual([item.attempt for item in store.pending_deliveries()], [event.attempt])
        reopened = LearningIntegration(self.database, self.vault)
        self.assertEqual(reopened.deliver(), 1)
        self.assertEqual(self.vault.read_bytes(), before)
        self.assertEqual(load_vault(self.vault)["items"][0]["mistakes"], 1)
        with SQLiteLearningStore(self.database) as store:
            self.assertEqual(store.pending_deliveries(), ())
            self.assertEqual(store.editorial_snapshot(event.attempt.event_id), event.question)

    def test_late_independent_attempt_replays_only_evidence_in_sqlite_and_memory(self):
        events = [
            self.capture(self.first, "They are ready.", 0, when=day(0)),
            self.capture(self.second, "They is here.", 1, assisted=True, when=day(2)),
            self.capture(self.second, "They are here.", 2, when=day(4)),
            self.capture(self.first, "They is ready.", 3, when=day(2)),
        ]
        history = LearningHistory()
        for event in events:
            history.record_once(event.attempt)
        self.integration.save(events)
        with SQLiteLearningStore(self.database, read_only=True) as store:
            state = store.state_for(self.key)
            self.assertEqual(state, history.state_for(self.key))
            self.assertEqual((state.attempts, state.correct, state.stage), (3, 2, 1))
            self.assertEqual((state.last_practice, state.due_at), (day(4), day(5)))

    def test_vault_groups_by_exercise_and_only_independent_review_restores_streak(self):
        events = [
            self.capture(self.first, "They is ready.", 0),
            self.capture(self.second, "They is here.", 1),
            self.capture(self.first, "They are ready.", 2, review=True),
            self.capture(self.first, "They are ready.", 3, review=True, assisted=True),
        ]
        for event in events:
            self.integration.save_evaluated(event)
        self.integration.deliver()
        first, second = pending_errors("grammar", self.vault)
        self.assertEqual((first["correct_streak"], second["correct_streak"]), (1, 0))
        self.assertEqual(first["question"]["exercise"]["concept_id"], second["question"]["exercise"]["concept_id"])
        self.assertNotEqual(first["key"], second["key"])
        self.assertEqual(exercise_from_grammar_snapshot(first["question"]), self.first)
        correct = self.capture(self.first, "They are ready.", 4, review=True)
        self.integration.save_evaluated(correct)
        self.integration.deliver()
        self.assertEqual(pending_errors("grammar", self.vault), [second])
        self.assertTrue(load_vault(self.vault)["items"][0]["resolved"])

    def test_late_vault_error_keeps_newer_editorial_snapshot_and_eligible_recovery(self):
        revised = replace(self.first, prompt="Escribe la oración con el grupo nuevo.")
        events = [
            self.capture(revised, "They is ready.", 0, when=day(2)),
            self.capture(revised, "They are ready.", 1, when=day(3), review=True),
            self.capture(revised, "They are ready.", 2, when=day(5), review=True),
            self.capture(self.first, "They is ready.", 3, when=day(1)),
        ]
        self.integration.save(events)
        self.integration.deliver()
        item, = load_vault(self.vault)["items"]
        self.assertEqual((item["mistakes"], item["correct_streak"], item["resolved"]), (2, 2, True))
        self.assertEqual(item["first_seen"], day(1).isoformat(timespec="microseconds"))
        self.assertEqual(exercise_from_grammar_snapshot(item["question"]), revised)
        self.integration.save([self.capture(revised, "They is ready.", 4, when=day(4))])
        self.integration.deliver()
        item, = pending_errors("grammar", self.vault)
        self.assertEqual((item["mistakes"], item["correct_streak"]), (3, 1))
