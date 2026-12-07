"""Modelos, selección y calificación de gramática sin dependencias gráficas."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from random import Random
import re
import unicodedata


class Difficulty(StrEnum):
    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"


class ExerciseKind(StrEnum):
    CHOICE = "choice"
    GAP = "gap"
    ORDER = "order"
    CORRECTION = "correction"
    TRANSFORM = "transform"
    TRANSLATION = "translation"
    TRUE_FALSE = "true_false"


class AnswerScope(StrEnum):
    FRAGMENT = "fragment"
    SENTENCE = "sentence"


class SessionMode(StrEnum):
    PRACTICE = "practice"
    ASSESSMENT = "assessment"

    @property
    def allows_hints(self) -> bool:
        return self is SessionMode.PRACTICE

    @property
    def immediate_feedback(self) -> bool:
        return self is SessionMode.PRACTICE


@dataclass(frozen=True)
class Example:
    en: str
    es: str


@dataclass(frozen=True)
class CommonError:
    incorrect: str
    correction: str
    explanation: str | None


@dataclass(frozen=True)
class Concept:
    id: str
    title: str
    explanation: str
    rules: tuple[str, ...]
    examples: tuple[Example, ...]
    exceptions: tuple[str, ...]
    common_errors: tuple[CommonError, ...]


@dataclass(frozen=True)
class Option:
    id: str
    text: str
    feedback: str | None


@dataclass(frozen=True)
class Selection:
    options: tuple[Option, ...]
    correct_option_id: str


@dataclass(frozen=True)
class Writing:
    scope: AnswerScope
    answers: tuple[str, ...]
    case_sensitive: bool
    ignore_final_period: bool


@dataclass(frozen=True)
class Token:
    id: str
    text: str


@dataclass(frozen=True)
class Ordering:
    tokens: tuple[Token, ...]
    orders: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class Exercise:
    id: str
    concept_id: str
    kind: ExerciseKind
    difficulty: Difficulty
    prompt: str
    explanation: str
    hints: tuple[str, ...]
    response: Selection | Writing | Ordering


@dataclass(frozen=True)
class Lesson:
    id: str
    title: str
    difficulty: Difficulty
    concepts: tuple[Concept, ...]
    exercises: tuple[Exercise, ...]


@dataclass(frozen=True)
class Topic:
    id: str
    title: str
    lessons: tuple[Lesson, ...]


@dataclass(frozen=True)
class Catalog:
    schema_version: int
    topics: tuple[Topic, ...]


@dataclass(frozen=True)
class Grade:
    exercise_id: str
    concept_id: str
    answer: str | tuple[str, ...]
    correct: bool
    solution: str
    variants: tuple[str, ...]
    explanation: str
    option_feedback: str | None
    mode: SessionMode
    assisted: bool


def normalize_written(answer: str, *, case_sensitive: bool = False,
                      ignore_final_period: bool = False) -> str:
    """Normaliza la presentación de una respuesta completa."""
    answer = unicodedata.normalize("NFC", " ".join(answer.split())).replace("’", "'").replace("‘", "'")
    if (ignore_final_period and len(answer) > 1 and answer.endswith(".")
            and answer[-2].isalnum()):
        answer = answer[:-1]
    return answer if case_sensitive else answer.lower()


def is_token_order(order: Sequence[str], tokens: dict[str, str]) -> bool:
    return len(order) == len(tokens) and set(order) == tokens.keys()


def token_signature(order: Sequence[str], tokens: dict[str, str]) -> tuple[str, ...]:
    # IDs distintos para ocurrencias repetidas con el mismo texto visible.
    return tuple(tokens[key] for key in order)


def grade_answer(exercise: Exercise, answer: str | Sequence[str], *,
                 mode: SessionMode = SessionMode.PRACTICE, assisted: bool = False) -> Grade:
    """Devuelve el resultado editorial; la sesión decide cuándo mostrarlo."""
    mode = SessionMode(mode)
    if type(assisted) is not bool:
        raise TypeError("La marca de ayuda debe ser booleana.")
    if assisted and not mode.allows_hints:
        raise ValueError("La ayuda solo puede registrarse en práctica.")
    if not isinstance(answer, str):
        if (not isinstance(answer, Sequence) or isinstance(answer, (bytes, bytearray))
                or not all(isinstance(key, str) for key in answer)):
            raise TypeError("La respuesta debe ser texto o una secuencia de IDs.")
        answer = tuple(answer)

    response = exercise.response
    option_feedback = None
    if isinstance(response, Selection):
        options = {option.id: option for option in response.options}
        selected = options.get(answer) if isinstance(answer, str) else None
        correct = selected is not None and selected.id == response.correct_option_id
        option_feedback = selected.feedback if selected is not None else None
        solutions = (options[response.correct_option_id].text,)
    elif isinstance(response, Writing):
        solutions = response.answers

        def normalize(value):
            return normalize_written(value, case_sensitive=response.case_sensitive,
                                     ignore_final_period=response.ignore_final_period)

        normalized = normalize(answer) if isinstance(answer, str) else ""
        correct = bool(normalized) and any(normalized == normalize(value) for value in solutions)
    else:
        tokens = {token.id: token.text for token in response.tokens}
        orders = tuple(token_signature(order, tokens) for order in response.orders)
        correct = (isinstance(answer, tuple) and is_token_order(answer, tokens)
                   and token_signature(answer, tokens) in orders)
        solutions = tuple(re.sub(r" +([,.!?;:])", r"\1", " ".join(order)) for order in orders)
    return Grade(
        exercise_id=exercise.id, concept_id=exercise.concept_id, answer=answer, correct=correct,
        solution=solutions[0], variants=solutions[1:], explanation=exercise.explanation,
        option_feedback=option_feedback, mode=mode, assisted=assisted,
    )


@dataclass(frozen=True)
class SessionPlan:
    exercises: tuple[Exercise, ...]
    mode: SessionMode
    timer_seconds: int | None


def build_session(catalog: Catalog, *, topic_id: str | None = None,
                  difficulties: Iterable[Difficulty] = (), kinds: Iterable[ExerciseKind] = (),
                  count: int | None = None, seed: int | None = None, shuffle_options: bool = True,
                  mode: SessionMode = SessionMode.PRACTICE, timer_seconds: int | None = None
                  ) -> SessionPlan:
    """Selecciona sin reposición. Con semilla se baraja sobre IDs ordenados."""
    mode = SessionMode(mode)
    if timer_seconds is not None and (mode is not SessionMode.ASSESSMENT
                                      or type(timer_seconds) is not int or timer_seconds <= 0):
        raise ValueError("El temporizador debe ser positivo y pertenece a evaluación.")
    if seed is not None and type(seed) is not int:
        raise ValueError("La semilla debe ser un entero.")
    topics = tuple(topic for topic in catalog.topics if topic_id is None or topic.id == topic_id)
    if not topics:
        raise ValueError("Tema inexistente.")
    difficulties = set(map(Difficulty, difficulties))
    kinds = set(map(ExerciseKind, kinds))
    eligible = [
        exercise for topic in topics for lesson in topic.lessons for exercise in lesson.exercises
        if (not difficulties or exercise.difficulty in difficulties)
        and (not kinds or exercise.kind in kinds)
    ]
    if count is not None and (type(count) is not int or not 1 <= count <= len(eligible)):
        raise ValueError("La cantidad debe estar entre 1 y los ejercicios disponibles.")
    if seed is None:
        return SessionPlan(tuple(eligible[:count]), mode, timer_seconds)

    rng = Random(seed)
    eligible.sort(key=lambda exercise: exercise.id)
    rng.shuffle(eligible)
    chosen = eligible[:count]
    if shuffle_options:
        for index, exercise in enumerate(chosen):
            response = exercise.response
            if isinstance(response, Selection):
                options = list(response.options)
                rng.shuffle(options)
                chosen[index] = replace(exercise, response=replace(response, options=tuple(options)))
    return SessionPlan(tuple(chosen), mode, timer_seconds)
