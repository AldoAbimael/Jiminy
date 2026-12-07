"""Captura y entrega ordenada de respuestas ya calificadas."""
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from core import difficult_store, profile_store
from core.grammar_snapshot import build_grammar_snapshot, grammar_answer_text
from core.learning import Attempt, attempt_from_result, grammar_content_id, verb_content_id, vocabulary_content_id
from core.learning_store import SQLiteLearningStore
from core.pdf_parser import load_verbs, load_vocabulary
from core.tasks import TaskRunner


@dataclass(frozen=True, slots=True)
class CapturedAnswer:
    attempt: Attempt
    question: dict


@dataclass(frozen=True, slots=True)
class CompletedGrammarExam:
    session_id: str
    correct: int
    total: int
    duration_seconds: float
    completed_at: datetime


def capture_answer(module, question, answer, correct, event_id, *,
                   clock=lambda: datetime.now(timezone.utc), timed_out=False):
    attempt = attempt_from_result(
        event_id, module, question, answer, correct, clock=clock, timed_out=timed_out,
    )
    snapshot = deepcopy({key: value for key, value in question.items() if key != "options"})
    return CapturedAnswer(attempt, snapshot)


def capture_grammar_answer(*, event_id, session_id, exercise, grade, captured_at, review=False):
    """Adapta una calificación ya capturada. Las omisiones solo viven en el resumen."""
    if grade is None:
        return None
    if (grade.exercise_id != exercise.id or grade.concept_id != exercise.concept_id
            or grade.explanation != exercise.explanation):
        raise ValueError("La calificación gramatical no corresponde al ejercicio.")
    snapshot = build_grammar_snapshot(exercise, grade, session_id)
    attempt = Attempt(
        event_id, "review" if review else "grammar", "grammar", "concept",
        grammar_content_id(exercise.concept_id), grammar_answer_text(snapshot["answer"]), grade.correct,
        False, captured_at, assisted=grade.assisted,
    )
    return CapturedAnswer(attempt, snapshot)


def _resolve_review(result):
    attempt = result.attempt
    is_verb = attempt.source_module == "verbs"
    record = result.question.get("verb" if is_verb else "word")
    identify = verb_content_id if is_verb else vocabulary_content_id
    if not isinstance(record, dict) or attempt.field is None:
        return result
    try:
        key = identify(record, attempt.field)
    except (ValueError, TypeError):
        # Las instantáneas antiguas incompletas admiten repaso sin asociación.
        return result
    catalog = load_verbs() if is_verb else load_vocabulary()
    matched = False
    for row in catalog:
        if identify(row, attempt.field) == key:
            if matched:
                return result
            matched = True
    return CapturedAnswer(replace(attempt, content_id=key), result.question) if matched else result


class LearningIntegration:
    """Cada operación abre y cierra SQLite en el hilo que la ejecuta."""

    def __init__(self, database, vault):
        self.database = Path(database)
        self.vault = Path(vault)
        # Solo el trabajador toca esta captura. Se conserva hasta que SQLite confirma.
        self._prepared_review = None

    def save_evaluated(self, result):
        attempt = result.attempt
        if attempt.session_module == "review" and attempt.source_module != "grammar":
            if self._prepared_review is None:
                self._prepared_review = (result, _resolve_review(result))
            submitted, prepared = self._prepared_review
            if submitted != result:
                raise ValueError("El repaso anterior todavía no se ha guardado.")
            result = prepared
        self.save((result,))
        self._prepared_review = None

    def save(self, answers):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with SQLiteLearningStore(self.database) as store:
            for result in answers:
                store.record_once(result.attempt, snapshot=result.question)

    def deliver(self):
        def consume(item):
            attempt = item.attempt
            if item.snapshot is None:
                raise ValueError(f"La entrega {attempt.event_id} carece de la pregunta.")
            if attempt.source_module == "grammar":
                difficult_store.record_grammar_answer(attempt, item.snapshot, path=self.vault)
            else:
                difficult_store.record_answer(
                    attempt.session_module, item.snapshot, attempt.answer, attempt.correct,
                    attempt.event_id, path=self.vault, answered_at=attempt.answered_at,
                )

        delivered = 0
        with SQLiteLearningStore(self.database) as store:
            while store.deliver_next(consume):
                delivered += 1
        return delivered

    def export(self, destination):
        with TemporaryDirectory() as directory:
            backup = None
            if self.database.exists():
                backup = Path(directory) / "learning.sqlite3"
                with SQLiteLearningStore(self.database) as store:
                    store.backup_to(backup)
            return profile_store.export_progress(destination, difficult_path=self.vault,
                                                 learning_backup=backup)

    def save_grammar_exam(self, exam: CompletedGrammarExam):
        profile_store.record_exam(exam.session_id, "grammar", exam.correct, exam.total,
                                  exam.duration_seconds, completed_at=exam.completed_at)


def _recoverable(error):
    if isinstance(error, OSError):
        return True
    if isinstance(error, sqlite3.OperationalError):
        return (getattr(error, "sqlite_errorcode", 0) & 255) in (
            sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_IOERR,
            sqlite3.SQLITE_FULL, sqlite3.SQLITE_READONLY, sqlite3.SQLITE_CANTOPEN,
        )
    return False


class AnswerQueue:
    """Cola FIFO en el hilo del llamador y un trabajador para ambos almacenes."""

    key = "learning:answers"
    retry_limit = 3  # Intentos por fase. El temporizador entre intentos pertenece a la app.

    def __init__(self, integration, changed):
        self.integration = integration
        self.changed = changed
        self.jobs = TaskRunner()
        self.pending = {}
        self.pending_exams = {}
        self.needs_delivery = integration.database.exists()
        self.errors = {}
        self._failures = dict.fromkeys(("save", "exam", "deliver"), 0)

    @property
    def busy(self):
        return self.jobs.busy(self.key)

    @property
    def has_unsaved(self):
        return bool(self.pending or self.pending_exams)

    def submit(self, result):
        event_id = result.attempt.event_id
        existing = self.pending.setdefault(event_id, result)
        if existing != result:
            raise ValueError("El ID de respuesta ya tiene un resultado distinto en espera.")
        self.pump()

    def submit_grammar_exam(self, exam: CompletedGrammarExam):
        if self.pending_exams.setdefault(exam.session_id, exam) != exam:
            raise ValueError("El examen ya tiene un resultado distinto en espera.")
        self.pump()

    def pump(self, *, retry=False, manual=False):
        if self.busy:
            return
        if self.pending and self._ready("save", retry, manual):
            batch = (next(iter(self.pending.values())),)
            self._start("save", partial(self.integration.save_evaluated, batch[0]), batch)
        elif not self.pending and self.pending_exams and self._ready("exam", retry, manual):
            exam = next(iter(self.pending_exams.values()))
            self._start("exam", partial(self.integration.save_grammar_exam, exam), (exam,))
        elif self.needs_delivery and self._ready("deliver", retry, manual):
            self._start("deliver", self.integration.deliver)

    def _ready(self, phase, retry, manual):
        error = self.errors.get(phase)
        return error is None or manual or (
            _recoverable(error) and retry and self._failures[phase] < self.retry_limit
        )

    @property
    def retry_scheduled(self):
        return any(self._ready(phase, True, False) for phase in self.errors)

    def _start(self, phase, work, batch=()):
        def saved(value):
            self.errors.pop(phase, None)
            self._failures[phase] = 0
            if phase == "save":
                for result in batch:
                    del self.pending[result.attempt.event_id]
                self.needs_delivery = True
            elif phase == "exam":
                del self.pending_exams[batch[0].session_id]
            else:
                self.needs_delivery = False
            self.pump()
            self.changed(phase, value, None)

        def failed(error):
            self.errors[phase] = error
            self._failures[phase] += 1
            self.pump()
            self.changed(phase, None, error)

        self.jobs.submit(self.key, work, saved, failed)

    def poll(self):
        self.jobs.poll()

    def close(self):
        self.jobs.close()
