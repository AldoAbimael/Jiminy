"""Capturas editoriales de ejercicios gramaticales ya calificados."""

import json

from core.grammar import Ordering, Selection, SessionMode
from core.grammar_catalog import parse_exercise


def build_grammar_snapshot(exercise, grade, session_id):
    if not isinstance(session_id, str) or not session_id.strip():
        raise ValueError("La captura de Gramática requiere un ID de sesión.")
    row = dict(id=exercise.id, concept_id=exercise.concept_id, kind=exercise.kind.value,
               difficulty=exercise.difficulty.value, prompt=exercise.prompt, explanation=exercise.explanation)
    if exercise.hints:
        row["hints"] = list(exercise.hints)
    response = exercise.response
    if isinstance(response, Selection):
        row["options"] = [dict(id=option.id, text=option.text, **(
            {"feedback": option.feedback} if option.feedback is not None else {}
        )) for option in response.options]
        row["correct_option_id"] = response.correct_option_id
    elif isinstance(response, Ordering):
        row["tokens"] = [dict(id=token.id, text=token.text) for token in response.tokens]
        row["orders"] = [list(order) for order in response.orders]
    else:
        row.update(answer_scope=response.scope.value, answers=list(response.answers),
                   case_sensitive=response.case_sensitive, ignore_final_period=response.ignore_final_period)
    return dict(schema_version=1, session_id=session_id, mode=grade.mode.value,
                assisted=grade.assisted, answer=list(grade.answer) if isinstance(grade.answer, tuple) else grade.answer,
                exercise=row, solution=grade.solution, variants=list(grade.variants),
                option_feedback=grade.option_feedback)


def exercise_from_grammar_snapshot(snapshot):
    """Recupera el ejercicio que vio el usuario, con independencia del catálogo actual."""
    version = snapshot.get("schema_version")
    if type(version) is not int or version != 1:
        raise ValueError("Versión de captura editorial de Gramática incompatible.")
    return parse_exercise(snapshot.get("exercise"))


def grammar_answer_text(answer):
    if isinstance(answer, str):
        return answer
    if isinstance(answer, list) and all(isinstance(key, str) for key in answer):
        return json.dumps(answer, ensure_ascii=False, separators=(",", ":"))
    raise ValueError("Respuesta original de Gramática no válida.")


def validate_grammar_snapshot(snapshot, attempt, identify):
    if not isinstance(snapshot, dict):
        raise ValueError("Gramática requiere una captura editorial.")
    exercise = exercise_from_grammar_snapshot(snapshot)
    mode = SessionMode(snapshot.get("mode"))
    session_id, answer = snapshot.get("session_id"), snapshot.get("answer")
    if (not isinstance(session_id, str) or not session_id.strip()
            or snapshot.get("assisted") is not attempt.assisted
            or (attempt.assisted and not mode.allows_hints)
            or isinstance(answer, list) != isinstance(exercise.response, Ordering)
            or grammar_answer_text(answer) != attempt.answer
            or identify(exercise.concept_id) != attempt.content_id):
        raise ValueError("La captura editorial no corresponde al intento de Gramática.")
    if (not isinstance(snapshot.get("solution"), str) or not snapshot["solution"].strip()
            or not isinstance(snapshot.get("variants"), list)
            or any(not isinstance(value, str) for value in snapshot["variants"])
            or (snapshot.get("option_feedback") is not None and not isinstance(snapshot["option_feedback"], str))):
        raise ValueError("Falta la solución editorial de Gramática.")
