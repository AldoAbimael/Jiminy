"""Proyección del catálogo, resumen adaptativo y preparación por identidad."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from random import Random

from core.exam_engine import FIELD_LABELS, build_verb_questions, build_vocabulary_questions
from core.grammar import SessionMode, SessionPlan
from core.learning import (
    DEFAULT_POLICY, LearningPolicy, LearningStatus, grammar_content_id, recommend, status_at,
    verb_content_id, vocabulary_content_id,
)
from core.learning_store import LearningProgress, SQLiteLearningStore


@dataclass(frozen=True, slots=True)
class Category:
    key: str
    label: str
    module: str
    verb_type: str | None = None


CATEGORIES = (
    Category("vocabulary", "Vocabulario", "vocabulary"),
    Category("regular", "Verbos regulares", "verbs", "regular"),
    Category("irregular", "Verbos irregulares", "verbs", "irregular"),
    Category("grammar", "Gramática", "grammar"),
)
CATEGORY_BY_KEY = {category.key: category for category in CATEGORIES}
_VERB_CATEGORY = {category.verb_type: category.key for category in CATEGORIES if category.verb_type}


@dataclass(frozen=True, slots=True)
class Unit:
    term: str
    field: str
    record: dict | None


def _catalog(words, verbs, grammar=None):
    groups = {category.key: {} for category in CATEGORIES if category.module != "grammar"}
    for word in words:
        key = vocabulary_content_id(word)
        groups["vocabulary"].setdefault(key, Unit(word["word"], "translation", word))
    for verb in verbs:
        category = _VERB_CATEGORY[verb["type"].lower()]
        for field in FIELD_LABELS:
            if verb.get(field, "").strip():
                key = verb_content_id(verb, field)
                groups[category].setdefault(key, Unit(verb["infinitive"], field, verb))
    if grammar is not None:
        groups["grammar"] = {grammar_content_id(concept.id): Unit(concept.title, "concept", None)
                             for topic in grammar.topics for lesson in topic.lessons for concept in lesson.concepts}
    return groups


def _exercises_by_concept(catalog):
    groups = defaultdict(list)
    for topic in catalog.topics:
        for lesson in topic.lessons:
            for exercise in lesson.exercises:
                groups[grammar_content_id(exercise.concept_id)].append(exercise)
    return groups


@dataclass(frozen=True, slots=True)
class PendingUnit:
    term: str
    field: str
    status: LearningStatus
    due_at: datetime


@dataclass(frozen=True, slots=True)
class CategoryOverview:
    counts: dict[LearningStatus, int]
    attempts: int
    correct: int
    recommended: tuple[str, ...]
    pending: tuple[PendingUnit, ...]


@dataclass(frozen=True, slots=True)
class LearningOverview:
    policy: LearningPolicy
    categories: dict[str, CategoryOverview]
    attempts: int
    correct: int
    unassigned_attempts: int
    retired_attempts: int
    assisted_attempts: int = 0
    assisted_correct: int = 0
    grammar_practices: int = 0

    @property
    def accuracy(self):
        return self.correct / self.attempts if self.attempts else None


def _load_progress(path):
    path = Path(path)
    try:
        path.stat()
    except FileNotFoundError:
        return LearningProgress(DEFAULT_POLICY, {}, 0, 0)
    with SQLiteLearningStore(path, read_only=True) as store:
        return store.progress()


def load_overview(path, *, words, verbs, grammar=None, clock=lambda: datetime.now(timezone.utc)):
    progress = _load_progress(path)
    now = clock()
    summaries = {}
    available = set()
    for category, units in _catalog(words, verbs, grammar).items():
        available.update(units)
        counts = dict.fromkeys(LearningStatus, 0)
        attempts = correct = 0
        statuses = {}
        for key in units:
            state = progress.states.get(key)
            status = statuses[key] = status_at(state, now, progress.policy)
            counts[status] += 1
            if state is not None:
                attempts += state.attempts
                correct += state.correct
        eligible = units.keys() & _exercises_by_concept(grammar).keys() if category == "grammar" else units
        ordered = tuple(recommend(eligible, progress.states, now, len(eligible), progress.policy))
        pending = tuple(
            PendingUnit(units[key].term, FIELD_LABELS.get(units[key].field, "Concepto"),
                        statuses[key], progress.states[key].due_at)
            for key in ordered if statuses[key] != LearningStatus.NEW
        )
        summaries[category] = CategoryOverview(counts, attempts, correct, ordered, pending)
    retired = [state for key, state in progress.states.items() if key not in available]
    retired_attempts = sum(state.attempts for state in retired)
    return LearningOverview(
        progress.policy, summaries,
        sum(row.attempts for row in summaries.values()) + retired_attempts + progress.unassigned_attempts,
        sum(row.correct for row in summaries.values()) + sum(state.correct for state in retired)
        + progress.unassigned_correct,
        progress.unassigned_attempts, retired_attempts, progress.assisted_attempts,
        progress.assisted_correct, progress.grammar_practices,
    )


def build_recommended_questions(category, identities, *, words, verbs, include_options=False):
    """Resuelve la selección mostrada contra el catálogo vigente, sin reemplazos."""
    if len(set(identities)) != len(identities):
        raise ValueError("La recomendación contiene unidades repetidas.")
    catalog = _catalog(words, verbs)[category]
    if any(key not in catalog for key in identities):
        raise ValueError("El catálogo cambió. Actualiza tu aprendizaje antes de empezar.")
    units = [catalog[key] for key in identities]
    if CATEGORY_BY_KEY[category].module == "vocabulary":
        questions = build_vocabulary_questions(
            [unit.record for unit in units], words, include_options=include_options,
        )
        by_key = {vocabulary_content_id(q["word"]): q for q in questions}
    else:
        fields = defaultdict(list)
        for unit in units:
            fields[unit.field].append(unit.record)
        by_key = {}
        for field, records in fields.items():
            questions = build_verb_questions(
                records, all_verbs=verbs, fields=(field,), include_options=include_options,
            )
            by_key.update((verb_content_id(q["verb"], q["field"]), q) for q in questions)
    return [by_key[key] for key in identities]


def build_grammar_practice(path, catalog, identities, *, seed=None):
    """Respeta el orden recomendado y elige un ejercicio por concepto."""
    if not identities or len(set(identities)) != len(identities):
        raise ValueError("La práctica requiere conceptos únicos.")
    candidates = _exercises_by_concept(catalog)
    if any(key not in candidates for key in identities):
        raise ValueError("El catálogo cambió. Actualiza tu aprendizaje antes de empezar.")
    try:
        Path(path).stat()
    except FileNotFoundError:
        previous = {}
    else:
        with SQLiteLearningStore(path, read_only=True) as store:
            previous = store.last_grammar_exercises(identities)
    rng = Random(seed)
    exercises = []
    for key in identities:
        available = candidates[key]
        different = [exercise for exercise in available if exercise.id != previous.get(key)]
        exercises.append(rng.choice(different or available))
    return SessionPlan(tuple(exercises), SessionMode.PRACTICE, None)
