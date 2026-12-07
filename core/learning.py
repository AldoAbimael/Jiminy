"""Núcleo adaptativo determinista con historial en memoria y fechas explícitas."""

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from hashlib import sha256
import json
from typing import ClassVar, Literal

from core.exam_engine import FIELD_LABELS
from core.pdf_parser import word_lessons


def _nonempty_text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} debe ser un texto no vacío.")
    return value


def _content_id(module, field, *identity):
    _nonempty_text(field, "El campo")
    encoded = json.dumps((module, field, *identity), ensure_ascii=False, separators=(",", ":"))
    return f"{module}:v1:{sha256(encoded.encode('utf-8')).hexdigest()}"


def vocabulary_content_id(word: Mapping, field: str = "translation") -> str:
    """Usa la misma unidad de contenido que la combinación de vocabulario."""
    term = _nonempty_text(word.get("word"), "La palabra").strip().lower()
    meaning = _nonempty_text(word.get("translation"), "La traducción").strip().lower()
    book = word.get("book")
    if book is not None:
        _nonempty_text(book, "El libro")
    return _content_id("vocabulary", field, term, meaning, book, sorted(word_lessons(word)))


def verb_content_id(verb: Mapping, field: str) -> str:
    """Recibe un registro normalizado del catálogo de verbos."""
    if field not in FIELD_LABELS:
        raise ValueError("Campo verbal no válido.")
    identity = [_nonempty_text(verb.get(key), key) for key in ("infinitive", "type", "block")]
    return _content_id("verbs", field, *identity)


def grammar_content_id(concept_id: str) -> str:
    """Una unidad gramatical identifica el concepto editorial."""
    return _content_id("grammar", "concept", _nonempty_text(concept_id, "El ID de concepto"))


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("La fecha debe incluir zona horaria.")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class Attempt:
    """Resultado ya calificado. None identifica un repaso sin asociación segura."""

    schema_version: ClassVar[int] = 1
    event_id: str
    session_module: str
    source_module: str
    field: str | None
    content_id: str | None
    answer: str
    correct: bool
    timed_out: bool
    answered_at: datetime
    assisted: bool = False

    def __post_init__(self):
        _nonempty_text(self.event_id, "El ID de respuesta")
        if self.source_module not in ("vocabulary", "verbs", "grammar"):
            raise ValueError("Módulo de origen no válido.")
        if self.session_module not in (self.source_module, "review"):
            raise ValueError("El módulo de sesión no corresponde al origen.")
        if self.content_id is not None:
            _nonempty_text(self.content_id, "El ID de contenido")
            _nonempty_text(self.field, "El campo")
        elif self.session_module != "review":
            raise ValueError("La respuesta directa requiere una identidad de contenido.")
        elif self.field is not None:
            _nonempty_text(self.field, "El campo")
        if not isinstance(self.answer, str) or type(self.correct) is not bool or type(self.timed_out) is not bool:
            raise ValueError("Resultado de respuesta no válido.")
        if self.correct and self.timed_out:
            raise ValueError("Un timeout no cuenta como acierto.")
        if type(self.assisted) is not bool or (self.assisted and self.source_module != "grammar"):
            raise ValueError("Indicador de ayuda no válido.")
        if self.source_module == "grammar" and (
                self.field != "concept" or self.content_id is None or self.timed_out):
            raise ValueError("Gramática requiere una respuesta calificada y un concepto.")
        object.__setattr__(self, "answered_at", _utc(self.answered_at))

    @property
    def counts_for_learning(self) -> bool:
        return self.content_id is not None and not self.assisted


def attempt_from_result(
    event_id: str, module: str, question: Mapping, answer: str, correct: bool,
    *, clock: Callable[[], datetime], timed_out: bool = False, available: Collection[str] = (),
) -> Attempt:
    """Captura una vez la fecha y resuelve repasos por coincidencia exacta.

    `available` contiene una clave por registro candidato del catálogo ya
    filtrado al campo evaluado. Conserva duplicados para detectar ambigüedad.
    """
    answered_at = clock()
    source = question.get("source_module") if module == "review" else module
    if source == "vocabulary":
        field = question.get("field", "translation")
        snapshot = question.get("word")
        identify = vocabulary_content_id
    elif source == "verbs":
        field = question.get("field")
        snapshot = question.get("verb")
        identify = verb_content_id
    else:
        raise ValueError("Módulo de origen no válido.")

    content_id = None
    try:
        if not isinstance(snapshot, Mapping):
            raise ValueError("Falta el registro de catálogo en la pregunta.")
        content_id = identify(snapshot, field)
    except (ValueError, TypeError):
        if module != "review":
            raise

    if module == "review" and sum(key == content_id for key in available) != 1:
        content_id = None
    return Attempt(event_id, module, source, field, content_id, answer, correct, timed_out, answered_at)


@dataclass(frozen=True, slots=True)
class LearningPolicy:
    """Intervalos crecientes medidos en días de 24 horas."""

    version: ClassVar[int] = 1
    intervals_days: tuple[int, ...] = (1, 3, 7, 14)

    def __post_init__(self):
        if not isinstance(self.intervals_days, (tuple, list)):
            raise ValueError("La política requiere una secuencia ordenada de intervalos.")
        days = tuple(self.intervals_days)
        if (not days or any(type(day) is not int or day <= 0 for day in days)
                or any(a >= b for a, b in zip(days, days[1:]))):
            raise ValueError("Los intervalos deben ser enteros positivos en orden creciente.")
        object.__setattr__(self, "intervals_days", days)


DEFAULT_POLICY = LearningPolicy()


@dataclass(frozen=True, slots=True)
class LearningState:
    content_id: str
    attempts: int
    correct: int
    stage: int
    last_practice: datetime
    due_at: datetime

    @property
    def errors(self) -> int:
        return self.attempts - self.correct

    @property
    def accuracy(self) -> float:
        """Proporción de aciertos, entre 0 y 1. El escalón estima el dominio."""
        return self.correct / self.attempts


def advance(previous: LearningState | None, attempt: Attempt,
            policy: LearningPolicy = DEFAULT_POLICY) -> LearningState:
    """Aplica un intento único en orden cronológico con la misma política."""
    if attempt.content_id is None:
        raise ValueError("El intento aún no está asociado a un contenido.")
    if attempt.assisted:
        raise ValueError("El intento asistido no es evidencia independiente.")
    when = attempt.answered_at
    if previous is not None and (previous.content_id != attempt.content_id or when < previous.last_practice):
        raise ValueError("El intento no corresponde al contenido o está fuera de orden.")

    if not attempt.correct:
        stage, due_at = 0, when + timedelta(days=1)
    elif previous is not None and when < previous.due_at:
        stage, due_at = previous.stage, previous.due_at
    else:
        stage = min((previous.stage if previous else 0) + 1, len(policy.intervals_days))
        due_at = when + timedelta(days=policy.intervals_days[stage - 1])

    return LearningState(
        attempt.content_id, (previous.attempts if previous else 0) + 1,
        (previous.correct if previous else 0) + int(attempt.correct), stage, when, due_at,
    )


class LearningHistory:
    """Registro en memoria. El ID de respuesta identifica cada intento."""

    def __init__(self, policy: LearningPolicy = DEFAULT_POLICY):
        self._policy = policy
        self._attempts: dict[str, Attempt] = {}
        self._states: dict[str, LearningState] = {}

    @property
    def attempts(self) -> tuple[Attempt, ...]:
        return tuple(self._attempts.values())

    @property
    def states(self) -> dict[str, LearningState]:
        return self._states.copy()

    def state_for(self, content_id: str) -> LearningState | None:
        return self._states.get(content_id)

    def record_once(self, attempt: Attempt) -> Literal["inserted", "already_recorded"]:
        existing = self._attempts.get(attempt.event_id)
        if existing is not None:
            if existing != attempt:
                raise ValueError("El ID de respuesta ya tiene un resultado distinto.")
            return "already_recorded"

        if attempt.counts_for_learning:
            state = self.state_for(attempt.content_id)
            if state is not None and attempt.answered_at < state.last_practice:
                # Recalcular solo el contenido que recibió un intento tardío.
                attempts = [a for a in self._attempts.values()
                            if a.content_id == attempt.content_id and a.counts_for_learning]
                attempts.append(attempt)
                state = None
                for item in sorted(attempts, key=lambda a: a.answered_at):
                    state = advance(state, item, self._policy)
            else:
                state = advance(state, attempt, self._policy)
            self._states[attempt.content_id] = state
        self._attempts[attempt.event_id] = attempt
        return "inserted"


class LearningStatus(StrEnum):
    NEW = "new"
    LEARNING = "learning"
    DUE = "due"
    MASTERED = "mastered"


def status_at(state: LearningState | None, as_of: datetime,
              policy: LearningPolicy = DEFAULT_POLICY) -> LearningStatus:
    as_of = _utc(as_of)
    if state is None:
        return LearningStatus.NEW
    if state.due_at <= as_of:
        return LearningStatus.DUE
    if state.stage == len(policy.intervals_days):
        return LearningStatus.MASTERED
    return LearningStatus.LEARNING


def recommend(available: Iterable[str], states: Mapping[str, LearningState], as_of: datetime,
              limit: int, policy: LearningPolicy = DEFAULT_POLICY) -> list[str]:
    """Ordena los vencidos primero, luego en aprendizaje y finalmente nuevos."""
    if type(limit) is not int or limit < 0:
        raise ValueError("El límite debe ser un entero no negativo.")
    as_of = _utc(as_of)
    if limit == 0:
        return []
    priority = {LearningStatus.DUE: 0, LearningStatus.LEARNING: 1, LearningStatus.NEW: 2}
    ranked = []
    for key in set(available):
        state = states.get(key)
        status = status_at(state, as_of, policy)
        if status in priority:
            ranked.append((priority[status], state.due_at if state else as_of, key))
    ranked.sort()
    return [key for _, _, key in ranked[:limit]]
