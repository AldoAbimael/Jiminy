"""Carga y validación del catálogo editorial JSON de gramática."""

import json
from pathlib import Path
import re

from core.catalog_cache import cached_value

from core.grammar import (
    AnswerScope, Catalog, CommonError, Concept, Difficulty, Example, Exercise, ExerciseKind,
    Lesson, Option, Ordering, Selection, Token, Topic, Writing,
    is_token_order, normalize_written, token_signature,
)


SCHEMA_VERSION = 1
GRAMMAR_CATALOG_PATH = Path(__file__).resolve().parent / "resources" / "grammar" / "catalog-v1.json"
_ID = re.compile(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*")


class CatalogError(ValueError):
    """Contenido inválido o versión de catálogo incompatible."""


def _object(value, path, required, optional=""):
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise CatalogError(f"{path}: se esperaba un objeto con campos de texto.")
    required = set(required.split())
    missing = required - value.keys()
    extra = value.keys() - required - set(optional.split())
    if missing:
        raise CatalogError(f"{path}: faltan campos obligatorios: {', '.join(sorted(missing))}.")
    if extra:
        raise CatalogError(f"{path}: campos desconocidos: {', '.join(sorted(extra))}.")
    return value


def _text(value, path):
    if not isinstance(value, str) or not value.strip():
        raise CatalogError(f"{path}: se esperaba texto no vacío.")
    return value.strip()


def _identifier(value, path):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise CatalogError(f"{path}: ID editorial inválido: {value!r}.")
    return value


def _items(value, path, minimum=0):
    if not isinstance(value, list) or len(value) < minimum:
        raise CatalogError(f"{path}: se esperaba una lista con al menos {minimum} elementos.")
    return ((item, f"{path}[{index}]") for index, item in enumerate(value))


def _texts(value, path, minimum=0):
    return tuple(_text(item, child) for item, child in _items(value, path, minimum))


def _boolean(value, path):
    if type(value) is not bool:
        raise CatalogError(f"{path}: se esperaba un booleano.")
    return value


def _enum(enum, value, path):
    try:
        return enum(value)
    except ValueError as exc:
        raise CatalogError(f"{path}: valor desconocido: {value!r}.") from exc


def _unique(values, path):
    seen = set()
    for value in values:
        if value in seen:
            raise CatalogError(f"{path}: valor duplicado: {value!r}.")
        seen.add(value)


def _example(value, path):
    row = _object(value, path, "en es")
    return Example(_text(row["en"], f"{path}.en"), _text(row["es"], f"{path}.es"))


def _common_error(value, path):
    row = _object(value, path, "incorrect correction", "explanation")
    return CommonError(
        _text(row["incorrect"], f"{path}.incorrect"), _text(row["correction"], f"{path}.correction"),
        _text(row["explanation"], f"{path}.explanation") if "explanation" in row else None,
    )


def _concept(value, path):
    row = _object(value, path, "id title explanation rules examples", "exceptions common_errors")
    return Concept(
        _identifier(row["id"], f"{path}.id"), _text(row["title"], f"{path}.title"),
        _text(row["explanation"], f"{path}.explanation"), _texts(row["rules"], f"{path}.rules", 1),
        tuple(_example(item, child) for item, child in _items(row["examples"], f"{path}.examples", 1)),
        _texts(row.get("exceptions", []), f"{path}.exceptions"),
        tuple(_common_error(item, child)
              for item, child in _items(row.get("common_errors", []), f"{path}.common_errors")),
    )


def _option(value, path):
    row = _object(value, path, "id text", "feedback")
    return Option(
        _identifier(row["id"], f"{path}.id"), _text(row["text"], f"{path}.text"),
        _text(row["feedback"], f"{path}.feedback") if "feedback" in row else None,
    )


def _selection(row, path, kind):
    options = tuple(_option(item, child) for item, child in _items(row["options"], f"{path}.options", 2))
    _unique((option.id for option in options), f"{path}.options.id")
    _unique((normalize_written(option.text) for option in options), f"{path}.options.text")
    correct = _identifier(row["correct_option_id"], f"{path}.correct_option_id")
    keys = {option.id for option in options}
    if correct not in keys:
        raise CatalogError(f"{path}.correct_option_id: opción correcta inexistente.")
    if kind is ExerciseKind.TRUE_FALSE and keys != {"true", "false"}:
        raise CatalogError(f"{path}.options: verdadero/falso requiere los IDs true y false.")
    return Selection(options, correct)


def _writing(row, path, kind):
    scope = _enum(AnswerScope, row["answer_scope"], f"{path}.answer_scope")
    if kind is not ExerciseKind.GAP and scope is not AnswerScope.SENTENCE:
        raise CatalogError(f"{path}.answer_scope: este formato requiere una oración completa.")
    case_sensitive = _boolean(row.get("case_sensitive", False), f"{path}.case_sensitive")
    ignore_period = _boolean(row.get("ignore_final_period", False), f"{path}.ignore_final_period")
    answers = _texts(row["answers"], f"{path}.answers", 1)
    _unique((normalize_written(answer, case_sensitive=case_sensitive, ignore_final_period=ignore_period)
             for answer in answers), f"{path}.answers")
    return Writing(scope, answers, case_sensitive, ignore_period)


def _ordering(row, path):
    tokens = []
    for value, child in _items(row["tokens"], f"{path}.tokens", 2):
        item = _object(value, child, "id text")
        tokens.append(Token(_identifier(item["id"], f"{child}.id"), _text(item["text"], f"{child}.text")))
    _unique((token.id for token in tokens), f"{path}.tokens.id")
    texts = {token.id: token.text for token in tokens}
    orders = []
    for value, child in _items(row["orders"], f"{path}.orders", 1):
        order = tuple(_identifier(key, index) for key, index in _items(value, child, 2))
        if not is_token_order(order, texts):
            raise CatalogError(f"{child}: cada ID de token debe aparecer exactamente una vez.")
        orders.append(order)
    _unique((token_signature(order, texts) for order in orders), f"{path}.orders")
    return Ordering(tuple(tokens), tuple(orders))


def _exercise(value, path, lesson_difficulty):
    if not isinstance(value, dict) or "kind" not in value:
        raise CatalogError(f"{path}: falta el campo obligatorio kind.")
    kind = _enum(ExerciseKind, value["kind"], f"{path}.kind")
    common = "id concept_id kind prompt explanation"
    optional = "difficulty hints"
    if kind in (ExerciseKind.CHOICE, ExerciseKind.TRUE_FALSE):
        row = _object(value, path, f"{common} options correct_option_id", optional)
        response = _selection(row, path, kind)
    elif kind is ExerciseKind.ORDER:
        row = _object(value, path, f"{common} tokens orders", optional)
        response = _ordering(row, path)
    else:
        row = _object(value, path, f"{common} answer_scope answers", f"{optional} case_sensitive ignore_final_period")
        response = _writing(row, path, kind)
    return Exercise(
        _identifier(row["id"], f"{path}.id"), _identifier(row["concept_id"], f"{path}.concept_id"),
        kind, _enum(Difficulty, row.get("difficulty", lesson_difficulty), f"{path}.difficulty"),
        _text(row["prompt"], f"{path}.prompt"), _text(row["explanation"], f"{path}.explanation"),
        _texts(row.get("hints", []), f"{path}.hints"), response,
    )


def parse_exercise(value) -> Exercise:
    """Valida un ejercicio autónomo con dificultad explícita, como una captura editorial."""
    return _exercise(value, "exercise", None)


def _lesson(value, path):
    row = _object(value, path, "id title difficulty concepts exercises")
    difficulty = _enum(Difficulty, row["difficulty"], f"{path}.difficulty")
    return Lesson(
        _identifier(row["id"], f"{path}.id"), _text(row["title"], f"{path}.title"), difficulty,
        tuple(_concept(item, child) for item, child in _items(row["concepts"], f"{path}.concepts")),
        tuple(_exercise(item, child, difficulty)
              for item, child in _items(row["exercises"], f"{path}.exercises", 1)),
    )


def _topic(value, path):
    row = _object(value, path, "id title lessons")
    return Topic(
        _identifier(row["id"], f"{path}.id"), _text(row["title"], f"{path}.title"),
        tuple(_lesson(item, child) for item, child in _items(row["lessons"], f"{path}.lessons", 1)),
    )


def parse_catalog(value) -> Catalog:
    """Valida esquema, unicidad y referencias en el catálogo completo."""
    row = _object(value, "catálogo", "schema_version topics")
    version = row["schema_version"]
    if type(version) is not int or version != SCHEMA_VERSION:
        raise CatalogError(f"schema_version: versión no compatible: {version!r}.")
    topics = tuple(_topic(item, path) for item, path in _items(row["topics"], "topics", 1))
    lessons = tuple(lesson for topic in topics for lesson in topic.lessons)
    concepts = tuple(concept for lesson in lessons for concept in lesson.concepts)
    exercises = tuple(exercise for lesson in lessons for exercise in lesson.exercises)
    _unique((entry.id for entry in (*topics, *lessons, *concepts, *exercises)), "IDs editoriales")
    concept_ids = {concept.id for concept in concepts}
    for exercise in exercises:
        if exercise.concept_id not in concept_ids:
            raise CatalogError(f"{exercise.id}.concept_id: concepto inexistente: {exercise.concept_id!r}.")
    return Catalog(version, topics)


def _json_object(pairs):
    _unique((key for key, _ in pairs), "campos JSON")
    return dict(pairs)


def load_catalog(path: str | Path) -> Catalog:
    """Lee un recurso UTF-8 y devuelve un catálogo validado."""
    path = Path(path)
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_json_object)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise CatalogError(f"{path}: JSON de gramática inválido: {exc}.") from exc
    return parse_catalog(value)


def load_production_catalog() -> Catalog:
    return cached_value("grammar-catalog", [GRAMMAR_CATALOG_PATH],
                        lambda: load_catalog(GRAMMAR_CATALOG_PATH), isolate=False)
