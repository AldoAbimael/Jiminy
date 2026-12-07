"""Entrega de resultados adaptativos con SQLite y bóveda ficticios."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from time import monotonic
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from core import config_store, profile_store
from core.difficult_store import load_vault
from core.learning import verb_content_id, vocabulary_content_id
from core.learning_integration import AnswerQueue, LearningIntegration, capture_answer
from core.learning_store import SQLiteLearningStore
from core.profile_store import load_profile
from test_learning import START, VERB, WORD, day


class LearningIntegrationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.database, self.vault, self.profile = (
            root / "learning.sqlite3", root / "errors.json", root / "profile.json"
        )
        self.integration = LearningIntegration(self.database, self.vault)

    def result(self, event_id="session:0", when=START, correct=False, **kwargs):
        question = {"word": WORD, "term": "bank", "correct_answer": "orilla"}
        return capture_answer("vocabulary", question, "orilla" if correct else "mesa", correct,
                              event_id, clock=lambda: when, **kwargs)

    def test_restart_after_vault_write_before_delivery_confirmation(self):
        profile = load_profile(self.profile)
        question = {"word": WORD, "term": "bank", "correct_answer": "orilla", "field": "translation"}
        result = capture_answer("vocabulary", question, "mesa", False, "session:0", clock=lambda: START)
        self.integration.save([result])

        with patch.object(SQLiteLearningStore, "confirm_delivery", side_effect=OSError("fallo tras la bóveda")):
            with self.assertRaisesRegex(OSError, "fallo tras la bóveda"):
                self.integration.deliver()
        first_vault = load_vault(self.vault)
        self.assertEqual(first_vault["items"][0]["mistakes"], 1)
        with SQLiteLearningStore(self.database) as store:
            self.assertEqual(store.attempts, (result.attempt,))
            self.assertEqual(len(store.pending_deliveries()), 1)

        reopened = LearningIntegration(self.database, self.vault)
        reopened.save([result])
        self.assertEqual(reopened.deliver(), 1)
        with SQLiteLearningStore(self.database) as store:
            self.assertEqual(store.attempts, (result.attempt,))
            self.assertEqual(store.pending_deliveries(), ())
        self.assertEqual(load_vault(self.vault), first_vault)
        self.assertEqual(load_profile(self.profile), profile)

    def test_sqlite_failure_keeps_snapshot_and_timestamp_for_manual_retry(self):
        result = self.result()
        changes = []
        pending = AnswerQueue(self.integration, lambda *args: changes.append(args))
        self.addCleanup(pending.close)

        def wait():
            pause = Event()
            deadline = monotonic() + 5
            while pending.busy and monotonic() < deadline:
                pending.poll()
                pause.wait(.005)
            self.assertFalse(pending.busy)

        with patch.object(self.integration, "save", side_effect=OSError("disco temporal")) as save:
            pending.submit(result)
            wait()
            self.assertTrue(pending.retry_scheduled)
            for _ in range(4):
                pending.pump(retry=True)
                wait()
            self.assertEqual(save.call_count, 3)
        self.assertFalse(pending.retry_scheduled)
        self.assertIs(pending.pending[result.attempt.event_id], result)
        self.assertFalse(self.vault.exists())
        pending.pump(manual=True)
        wait()
        with SQLiteLearningStore(self.database) as store:
            self.assertEqual(store.attempts, (result.attempt,))
            self.assertEqual(store.pending_deliveries(), ())
        self.assertEqual(load_vault(self.vault)["items"][0]["first_seen"], START.isoformat())
        self.assertEqual(pending.pending, {})

    def test_permanent_delivery_failure_stops_automatic_retry_and_keeps_order(self):
        first, second = self.result(), self.result("session:1", day(1))
        self.integration.save([first, second])
        pending = AnswerQueue(self.integration, lambda *args: None)
        self.addCleanup(pending.close)
        (self.vault).write_text("{bad JSON", encoding="utf-8")
        with patch.object(self.integration, "deliver", wraps=self.integration.deliver) as deliver:
            pending.pump()
            pause = Event()
            deadline = monotonic() + 5
            while pending.busy and monotonic() < deadline:
                pending.poll()
                pause.wait(.005)
            self.assertFalse(pending.busy)
            self.assertFalse(pending.retry_scheduled)
            self.assertIsInstance(pending.errors["deliver"], ValueError)
            pending.pump(retry=True)
            self.assertEqual(deliver.call_count, 1)
        with SQLiteLearningStore(self.database) as store:
            self.assertEqual([d.attempt for d in store.pending_deliveries()], [first.attempt, second.attempt])
        self.assertEqual(self.vault.read_text(encoding="utf-8"), "{bad JSON")

    def test_two_consumers_serialize_the_vault_and_keep_original_order(self):
        first, second = self.result(), self.result("session:1", day(1))
        self.integration.save([first, second])
        start = Barrier(2, timeout=5)

        def recover(_):
            start.wait()
            return LearningIntegration(self.database, self.vault).deliver()

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(recover, range(2))), 2)
        item, = load_vault(self.vault)["items"]
        self.assertEqual(item["mistakes"], 2)
        self.assertEqual(item["last_seen"], day(1).isoformat())
        self.integration.save([first])
        self.assertEqual(self.integration.deliver(), 0)
        self.assertEqual(load_vault(self.vault)["items"], [item])

    def test_reviews_match_current_catalog_and_preserve_ambiguous_attempt(self):
        verb = {**VERB, "past_simple": "wrote", "past_participle": "written"}
        word = {"word": WORD, "field": "translation", "source_module": "vocabulary",
                "term": "bank", "correct_answer": "orilla"}
        past = {"verb": verb, "field": "past_simple", "source_module": "verbs",
                "term": "write", "correct_answer": "wrote"}
        participle = dict(past, field="past_participle", correct_answer="written")
        results = [capture_answer("review", question, "x", False, f"review:{i}", clock=lambda: START)
                   for i, question in enumerate((word, past, participle))]
        with patch("core.learning_integration.load_vocabulary", return_value=[WORD, dict(WORD, id=2)]), \
             patch("core.learning_integration.load_verbs", return_value=[dict(verb, id=3)]):
            for result in results:
                self.integration.save_evaluated(result)
        self.assertEqual(self.integration.deliver(), 3)
        with SQLiteLearningStore(self.database) as store:
            self.assertIsNone(store.attempts[0].content_id)
            self.assertEqual(set(store.states), {verb_content_id(verb, "past_simple"),
                                                 verb_content_id(verb, "past_participle")})
        self.assertEqual(len(load_vault(self.vault)["items"]), 3)

    def test_export_keeps_attempts_and_pending_delivery_in_reopenable_backup(self):
        self.integration.save([self.result()])
        load_vault(self.vault)
        with patch.object(profile_store, "PROFILE_JSON", self.profile), \
             patch.object(config_store, "CONFIG_JSON", self.profile.with_name("config.json")):
            exported = self.integration.export(self.profile.with_suffix(".zip"))
        with ZipFile(exported) as zip_file:
            self.assertIsNone(zip_file.testzip())
            self.assertIn("data/difficult_words.json", zip_file.namelist())
            restored = self.profile.with_name("restored.sqlite3")
            restored.write_bytes(zip_file.read("data/learning.sqlite3"))
        with SQLiteLearningStore(restored) as store:
            self.assertEqual(store.attempts, (self.result().attempt,))
            self.assertEqual(len(store.pending_deliveries()), 1)
            self.assertEqual(store.state_for(vocabulary_content_id(WORD)).attempts, 1)

    def test_resolved_review_keeps_identity_and_time_if_first_sqlite_write_fails(self):
        verb = {**VERB, "past_simple": "wrote"}
        question = {"verb": verb, "source_module": "verbs", "field": "past_simple",
                    "term": "write", "correct_answer": "wrote"}
        result = capture_answer("review", question, "wrote", True, "review:0", clock=lambda: START)
        with patch("core.learning_integration.load_verbs", return_value=[verb]) as catalog:
            with patch.object(SQLiteLearningStore, "record_once", side_effect=OSError("SQLite no escribible")):
                with self.assertRaises(OSError):
                    self.integration.save_evaluated(result)
            catalog.return_value = []
            self.integration.save_evaluated(result)
            catalog.assert_called_once()
        with SQLiteLearningStore(self.database) as store:
            attempt, = store.attempts
            self.assertEqual(attempt.content_id, verb_content_id(verb, "past_simple"))
            self.assertEqual(attempt.answered_at, START)
            self.assertEqual(store.pending_deliveries()[0].snapshot, question)
