"""Persistencia adaptativa con intentos ficticios y bases temporales."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import timedelta, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import PropertyMock, patch

from core.learning import LearningHistory, LearningPolicy, advance, vocabulary_content_id
from core.learning_store import APPLICATION_ID, SCHEMA_VERSION, SQLiteLearningStore
from test_learning import START, WORD, answer, day


class LearningStoreTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "learning.sqlite3"

    def test_record_retry_and_reopen_preserve_one_attempt_state_and_delivery(self):
        attempt = answer()
        snapshot = {"term": "bank", "correct_answer": "orilla"}
        with SQLiteLearningStore(self.path) as store:
            self.assertEqual(store.record_once(attempt, snapshot=snapshot), "inserted")
            self.assertEqual(store.record_once(attempt, snapshot=snapshot), "already_recorded")

        with SQLiteLearningStore(self.path) as store:
            self.assertEqual(store.attempts, (attempt,))
            self.assertEqual(store.states, {attempt.content_id: advance(None, attempt)})
            self.assertEqual(len(store.pending_deliveries()), 1)
            delivery, = store.pending_deliveries()
            self.assertEqual(delivery.attempt, attempt)
            self.assertEqual(delivery.snapshot, snapshot)

    def execute(self, statement):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute(statement).fetchall()

    def test_new_database_is_empty_and_versioned(self):
        with SQLiteLearningStore(self.path) as store:
            self.assertEqual(store.attempts, ())
            self.assertEqual(store.states, {})
            self.assertEqual(store.pending_deliveries(), ())
            self.assertEqual(store.policy, LearningPolicy())
        self.assertEqual(self.execute("PRAGMA user_version"), [(SCHEMA_VERSION,)])
        self.assertEqual(self.execute("PRAGMA application_id"), [(APPLICATION_ID,)])
        self.assertEqual(self.execute("PRAGMA integrity_check"), [("ok",)])
        self.assertEqual(self.execute("PRAGMA foreign_key_check"), [])

    def test_confirm_delivery_preserves_attempt_and_idempotence_after_reopen(self):
        attempt = answer()
        payload = {"term": "bank", "field": "translation"}
        with SQLiteLearningStore(self.path) as store:
            store.record_once(attempt, snapshot=payload)
            self.assertFalse(store.confirm_delivery("missing"))
            self.assertTrue(store.confirm_delivery(attempt.event_id))
        with SQLiteLearningStore(self.path) as store:
            self.assertFalse(store.confirm_delivery(attempt.event_id))
            self.assertEqual(store.record_once(attempt, snapshot=dict(reversed(list(payload.items())))),
                             "already_recorded")
            self.assertEqual(store.pending_deliveries(), ())
            self.assertEqual(store.attempts, (attempt,))
            self.assertEqual(store.state_for(attempt.content_id), advance(None, attempt))
            with self.assertRaisesRegex(ValueError, "resultado distinto"):
                store.record_once(attempt, snapshot={"term": "other"})

    def test_same_id_with_different_result_date_or_snapshot_is_rejected(self):
        original = answer()
        payload = {"term": "bank"}
        with SQLiteLearningStore(self.path) as store:
            store.record_once(original, snapshot=payload)
            before = store.snapshot()
            for attempt, snapshot in (
                (answer(correct=False), payload),
                (answer(when=day(1)), payload),
                (original, {"term": "other"}),
            ):
                with self.subTest(attempt=attempt, snapshot=snapshot):
                    with self.assertRaisesRegex(ValueError, "resultado distinto"):
                        store.record_once(attempt, snapshot=snapshot)
                    self.assertEqual(store.snapshot(), before)

    def test_failure_in_any_of_the_three_writes_rolls_back_and_can_retry(self):
        first, second = answer(), answer(1, day(1))
        with SQLiteLearningStore(self.path) as store:
            store.record_once(first)
            before = store.snapshot()

            for table in ("attempts", "learning_states", "pending_deliveries"):
                with self.subTest(table=table):
                    self.execute(f"""CREATE TRIGGER reject_write BEFORE INSERT ON {table}
                                     BEGIN SELECT RAISE(ABORT, 'fallo de prueba'); END""")
                    with self.assertRaisesRegex(sqlite3.IntegrityError, "fallo de prueba"):
                        store.record_once(second)
                    self.assertEqual(store.snapshot(), before)
                    self.execute("DROP TRIGGER reject_write")

            self.assertEqual(store.record_once(second), "inserted")
        with SQLiteLearningStore(self.path) as store:
            self.assertEqual(store.attempts, (first, second))
            self.assertEqual(store.state_for(first.content_id), advance(advance(None, first), second))
            self.assertEqual(len(store.pending_deliveries()), 2)

    def test_lock_at_commit_rolls_back_and_same_connection_can_retry(self):
        attempt = answer()
        with SQLiteLearningStore(self.path) as store, closing(sqlite3.connect(self.path)) as reader:
            store._connection.execute("PRAGMA busy_timeout = 0")
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM attempts").fetchall()
            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                store.record_once(attempt)
            reader.commit()
            self.assertEqual((store.attempts, store.states, store.pending_deliveries()), ((), {}, ()))
            self.assertEqual(store.record_once(attempt), "inserted")

    def test_distinct_connections_racing_for_same_event_count_it_once(self):
        start = Barrier(2, timeout=10)
        attempt = answer()

        def save():
            start.wait()
            with SQLiteLearningStore(self.path) as store:
                return store.record_once(attempt)

        with ThreadPoolExecutor(max_workers=2) as threads:
            self.assertCountEqual(threads.map(lambda _: save(), range(2)), ["inserted", "already_recorded"])
        with SQLiteLearningStore(self.path) as store:
            self.assertEqual(store.attempts, (attempt,))
            self.assertEqual(store.state_for(attempt.content_id).attempts, 1)
            self.assertEqual(len(store.pending_deliveries()), 1)

    def test_late_and_equal_dates_reproduce_memory_history_after_reopen(self):
        attempts = [
            answer(when=day(1), event_id="z:0"),
            answer(when=day(1), event_id="a:0", correct=False),
            answer(when=day(4), event_id="b:0"),
            answer(when=day(0), event_id="c:0"),
            answer(when=day(2), event_id="d:0"),
        ]
        model = LearningHistory()
        with SQLiteLearningStore(self.path) as store:
            for attempt in attempts:
                self.assertEqual(store.record_once(attempt), model.record_once(attempt))
                self.assertEqual(store.states, model.states)
        with SQLiteLearningStore(self.path) as store:
            self.assertEqual(store.attempts, tuple(attempts))
            self.assertEqual(store.states, model.states)
            state = store.state_for(attempts[0].content_id)
            # El fallo del día 1 reinicia el escalón. Los aciertos de los
            # días 2 y 4 obtienen intervalos de 1 y 3 días, respectivamente.
            self.assertEqual((state.stage, state.due_at), (2, day(7)))
            self.assertEqual(store.record_once(attempts[0]), "already_recorded")

    def test_offset_and_microsecond_precision_round_trip_in_utc(self):
        exact = START + timedelta(microseconds=1)
        west = timezone(timedelta(hours=-6))
        local = answer(when=exact.astimezone(west))
        with SQLiteLearningStore(self.path) as store:
            store.record_once(local)
        with SQLiteLearningStore(self.path) as store:
            restored, = store.attempts
            self.assertEqual(restored.answered_at, exact)
            self.assertIs(restored.answered_at.tzinfo, timezone.utc)
            self.assertEqual(store.state_for(local.content_id).due_at, exact + timedelta(days=1))
            self.assertEqual(store.record_once(answer(when=exact)), "already_recorded")

    def test_ambiguous_review_persists_without_creating_content_state(self):
        attempt = replace(answer(correct=False), session_module="review", field=None, content_id=None)
        with SQLiteLearningStore(self.path) as store:
            store.record_once(attempt, snapshot={"term": "bank"})
        with SQLiteLearningStore(self.path) as store:
            self.assertEqual(store.attempts, (attempt,))
            self.assertEqual(store.states, {})
            self.assertEqual(store.pending_deliveries()[0].attempt, attempt)

    def test_content_state_survives_renumbering_and_distinguishes_other_senses(self):
        original, renumbered, other = WORD, dict(WORD, id=2), dict(WORD, translation="banco")
        with SQLiteLearningStore(self.path) as store:
            for index, word in enumerate((original, renumbered, other)):
                store.record_once(answer(index, content_id=vocabulary_content_id(word)))
            self.assertEqual(len(store.states), 2)
            self.assertEqual(store.state_for(vocabulary_content_id(renumbered)).attempts, 2)
            self.assertEqual(store.state_for(vocabulary_content_id(other)).attempts, 1)

    def test_reopening_uses_stored_intervals_and_rejects_a_different_policy(self):
        policy = LearningPolicy((2, 5))
        attempt = answer()
        with SQLiteLearningStore(self.path, policy) as store:
            store.record_once(attempt)
        with self.assertRaisesRegex(ValueError, "difiere"):
            SQLiteLearningStore(self.path, LearningPolicy())
        with SQLiteLearningStore(self.path) as store:
            self.assertEqual(store.policy, policy)
            self.assertEqual(store.state_for(attempt.content_id).due_at, day(2))
            store.record_once(answer(1, day(2)))
            self.assertEqual(store.state_for(attempt.content_id).due_at, day(7))

    def test_unknown_schema_version_is_rejected_without_writes(self):
        with SQLiteLearningStore(self.path) as store:
            store.record_once(answer())
        self.execute("PRAGMA user_version = 99")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "esquema 99"):
            SQLiteLearningStore(self.path)
        self.assertEqual(self.path.read_bytes(), before)

    def test_unknown_policy_version_is_rejected_without_writes(self):
        with SQLiteLearningStore(self.path):
            pass
        self.execute("UPDATE policy SET version = 99")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "Versión de política"):
            SQLiteLearningStore(self.path)
        self.assertEqual(self.path.read_bytes(), before)

    def test_existing_unversioned_database_is_not_repurposed(self):
        self.execute("CREATE TABLE other_app (id INTEGER)")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "Base de aprendizaje incompatible"):
            SQLiteLearningStore(self.path)
        self.assertEqual(self.path.read_bytes(), before)

    def test_corrupt_database_is_not_replaced(self):
        original = b"fictitious corrupt file"
        self.path.write_bytes(original)
        with self.assertRaises(sqlite3.DatabaseError):
            SQLiteLearningStore(self.path)
        self.assertEqual(self.path.read_bytes(), original)

    def test_invalid_location_reports_error_and_creates_no_database(self):
        destination = self.path / "missing.sqlite3"
        with self.assertRaises(sqlite3.OperationalError):
            SQLiteLearningStore(destination)
        self.assertFalse(self.path.exists())

    def test_refused_write_preserves_database_and_can_be_retried(self):
        first, second = answer(), answer(1, day(1))
        with SQLiteLearningStore(self.path) as store:
            store.record_once(first)
            before = store.snapshot()
            store._connection.execute("PRAGMA query_only = ON")
            with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
                store.record_once(second)
            self.assertEqual(store.snapshot(), before)
            store._connection.execute("PRAGMA query_only = OFF")
            self.assertEqual(store.record_once(second), "inserted")
            self.assertEqual(store.attempts, (first, second))

    def test_context_closes_connection_even_after_exception(self):
        with self.assertRaisesRegex(RuntimeError, "interrumpido"):
            with SQLiteLearningStore(self.path) as store:
                raise RuntimeError("interrumpido")
        with self.assertRaises(sqlite3.ProgrammingError):
            _ = store.attempts
        with SQLiteLearningStore(self.path) as reopened:
            reopened.record_once(answer())
            reopened.close()
            with self.assertRaises(sqlite3.ProgrammingError):
                reopened.pending_deliveries()

    def test_export_snapshot_is_consistent_when_another_connection_writes(self):
        first, second = answer(), answer(1, day(1))
        with SQLiteLearningStore(self.path) as reader:
            reader.record_once(first)
            self.assertEqual(self.execute("PRAGMA journal_mode = WAL"), [("wal",)])
            read_attempts = type(reader).attempts.fget
            # Abrir ambas conexiones antes de leer para coordinar el commit
            # dentro del snapshot, entre su primera y su segunda consulta.
            with SQLiteLearningStore(self.path) as writer:
                def read_then_write():
                    attempts = read_attempts(reader)
                    writer.record_once(second)
                    return attempts

                with patch.object(SQLiteLearningStore, "attempts",
                                  new_callable=PropertyMock, side_effect=read_then_write):
                    snapshot = reader.snapshot()

            self.assertEqual(snapshot.schema_version, SCHEMA_VERSION)
            self.assertEqual(snapshot.attempts, (first,))
            self.assertEqual(snapshot.states, {first.content_id: advance(None, first)})
            self.assertEqual([d.attempt for d in snapshot.pending_deliveries], [first])
            self.assertEqual(reader.attempts, (first, second))
