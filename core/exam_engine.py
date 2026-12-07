"""Preparación de exámenes y distractores, sin dependencias gráficas."""

import random
from difflib import SequenceMatcher
from functools import lru_cache

from core.answer_utils import answer_variants, normalize_answer

VERB_MODES = {
    "Modo Completo": ("translation", "gerund", "past_simple", "past_participle"),
    "Personalizado": ("past_simple", "past_participle"),
}
FIELD_LABELS = {
    "translation": "Significado en español",
    "gerund": "Gerundio (-ing)",
    "past_simple": "Pasado simple",
    "past_participle": "Participio pasado",
}
SLOT_LABELS = {"Significado": "translation", "Gerundio": "gerund",
               "Pasado": "past_simple", "Participio": "past_participle"}
FORM_FAMILIES = (
    {"sing", "ring", "drink", "swim", "begin", "sink", "shrink"},
    {"bring", "buy", "think", "fight", "catch", "teach", "seek"},
    {"know", "grow", "throw", "blow", "fly", "draw"},
    {"write", "ride", "drive", "rise", "bite", "hide"},
    {"keep", "sleep", "feel", "leave", "meet", "feed", "sweep", "weep"},
    {"cut", "put", "hit", "hurt", "let", "set", "shut", "cost", "spread"},
    {"speak", "break", "steal", "choose", "freeze", "wake"},
)
MEANING_FAMILIES = (
    {"walk", "run", "go", "come", "travel", "move", "ride", "drive", "fly"},
    {"say", "speak", "tell", "talk", "ask", "answer", "reply", "call"},
    {"look", "see", "watch", "hear", "listen", "feel", "touch", "smell", "taste"},
    {"buy", "sell", "pay", "spend", "lend", "borrow", "cost", "owe"},
    {"eat", "drink", "cook", "bake", "feed", "taste"},
    {"learn", "teach", "study", "read", "write", "understand", "know", "think"},
)
GRAMMAR_FALLBACK = {
    "translation": ("hablar", "escuchar", "mirar", "caminar", "pensar", "aprender"),
    "gerund": ("walking", "talking", "working", "running", "swimming", "writing"),
    "past_simple": ("walked", "talked", "worked", "ran", "swam", "wrote"),
    "past_participle": ("walked", "talked", "worked", "run", "swum", "written"),
}


def _distinct_distractors(correct, candidates, limit=3):
    used = set(answer_variants(correct))
    result = []
    for candidate in candidates:
        variants = answer_variants(candidate)
        if normalize_answer(candidate) and variants and not used.intersection(variants):
            result.append(candidate)
            used.update(variants)
        if len(result) == limit:
            break
    return result


def build_choices(correct, candidates, rng=None):
    """Cuatro alternativas distintas sin sinónimos de la respuesta correcta."""
    rng = rng or random
    pool = list(candidates)
    rng.shuffle(pool)
    pool.extend(("No corresponde a ninguna forma", "No tiene equivalente",
                 "No es una palabra o expresión"))
    choices = [correct] + _distinct_distractors(correct, pool)
    rng.shuffle(choices)
    return choices


def filter_verbs(verbs, verb_type="Ambos", block="Todos", query=""):
    expected_type = {"Regulares": "regular", "Irregulares": "irregular"}.get(verb_type)
    query = normalize_answer(query)
    return [v for v in verbs
            if (not expected_type or str(v.get("type", "")).lower() == expected_type)
            and (block.startswith("Todos") or v.get("block") == block)
            and (not query or query in normalize_answer(" ".join(
                str(v.get(key, "")) for key in ("infinitive", *FIELD_LABELS))))]


def selected_fields(primary, secondary="Ninguna"):
    if primary not in SLOT_LABELS:
        raise ValueError("Selecciona una forma válida en Casilla 1.")
    if secondary == primary:
        raise ValueError("Las dos casillas deben evaluar formas diferentes.")
    if secondary != "Ninguna" and secondary not in SLOT_LABELS:
        raise ValueError("Selecciona una forma válida en Casilla 2.")
    return (SLOT_LABELS[primary],) if secondary == "Ninguna" else (SLOT_LABELS[primary], SLOT_LABELS[secondary])


def secondary_options(primary):
    return ["Ninguna"] + [label for label in SLOT_LABELS if label != primary]


@lru_cache(maxsize=32768)
def _similarity(first, second):
    return SequenceMatcher(None, first, second).ratio()


def _form_confusions(verb, field):
    """Errores de tiempo y regularización plausibles del propio verbo.

    Se usan exclusivamente como opciones incorrectas, nunca como datos del catálogo.
    La selección posterior elimina todas las variantes correctas y los duplicados.
    """
    base = verb.get("infinitive", "").strip().lower()
    if not base or " " in base or "/" in base:
        return []
    if base.endswith("e"):
        regular_past = base + "d"
    elif len(base) > 1 and base.endswith("y") and base[-2] not in "aeiou":
        regular_past = base[:-1] + "ied"
    else:
        regular_past = base + "ed"
    if field == "gerund":
        # Omisión indebida de -e, duplicación u omisión de consonante.
        spelling = [base + "ing", base[:-1] + "ing" if base.endswith("e") else ""]
        if len(base) > 2 and base[-1] not in "aeiouwxy" and base[-2] in "aeiou":
            spelling.append(base + base[-1] + "ing")
        return spelling + [verb.get("past_simple", ""), base]
    other = "past_participle" if field == "past_simple" else "past_simple"
    return [verb.get(other, ""), regular_past, verb.get("gerund", ""), base]


def _prepare_verb_candidates(candidates, fields):
    """Índice local de una preparación; no retiene catálogos entre sesiones."""
    prepared = {field: [] for field in fields}
    for other in candidates:
        name = normalize_answer(other.get("infinitive", ""))
        for field in fields:
            value = other.get(field, "").strip()
            if value:
                prepared[field].append((name, value, normalize_answer(value), other.get("type")))
    return prepared


def _build_verb_choices(verb, field, candidates, rng):
    target = normalize_answer(verb["infinitive"])
    expected = verb[field]
    form = normalize_answer(expected)
    families = MEANING_FAMILIES if field == "translation" else FORM_FAMILIES
    family = next((group for group in families if target in group), set())
    groups = {}
    for name, value, normalized, verb_type in candidates:
        if name == target:
            continue
        score = 5 * (name in family)
        score += 1.5 * (verb_type == verb.get("type"))
        score += 2 * (normalized[-3:] == form[-3:])
        # Mantener los sorteos y su orden, incluso para candidatos descartados.
        groups.setdefault(score, []).append((rng.random(), value, name, normalized))
    own = [] if field == "translation" else _distinct_distractors(
        expected, _form_confusions(verb, field), limit=2)
    ranked, cutoff = [], None
    for base in sorted(groups, reverse=True):
        # Cada similitud está entre 0 y 1. Solo se omite un grupo cuando
        # ninguno puede superar al último distractor válido ya seleccionado.
        # La desigualdad estricta conserva todos los posibles empates.
        if cutoff is not None and base + 2 < cutoff:
            break
        for tie, value, name, normalized in groups[base]:
            score = base + _similarity(target, name) + _similarity(form, normalized)
            ranked.append((score, tie, value))
        ranked.sort(reverse=True)
        selected = _distinct_distractors(expected, own + [entry[2] for entry in ranked])
        # Un candidato mejor con varios sinónimos puede desplazar a dos previos.
        # Si vuelven a faltar distractores, hay que continuar sin límite de corte.
        cutoff = None
        if len(selected) == 3:
            cutoff = next(score for score, _, value in ranked if value == selected[-1])
    pool = [entry[2] for entry in ranked] + list(GRAMMAR_FALLBACK[field])
    choices = [expected] + _distinct_distractors(expected, own + pool)
    rng.shuffle(choices)
    return choices


def build_verb_choices(verb, field, candidates, rng=None):
    """Combina formas del propio verbo con una familia de estructura similar."""
    prepared = _prepare_verb_candidates(candidates, (field,))
    return _build_verb_choices(verb, field, prepared[field], rng or random)


def build_verb_questions(verbs, mode="Modo Completo", all_verbs=None, rng=None, fields=None,
                         *, include_options=True):
    rng = rng or random
    fields = tuple(fields) if fields is not None else VERB_MODES[mode]
    if not fields or len(set(fields)) != len(fields) or any(f not in FIELD_LABELS for f in fields):
        raise ValueError("Selecciona campos diferentes y válidos para el examen.")
    candidates = all_verbs if all_verbs is not None else verbs
    prepared = _prepare_verb_candidates(candidates, fields) if include_options else None
    questions = []
    for verb in verbs:
        for field in fields:
            expected = verb.get(field, "").strip()
            if not expected:
                raise ValueError(f"Falta {FIELD_LABELS[field]} para {verb.get('infinitive', '?')}.")
            questions.append({
                "verb": dict(verb), "field": field, "term": verb["infinitive"],
                "prompt": FIELD_LABELS[field], "correct_answer": expected,
                "translation": verb.get("translation", ""), "context": verb.get("example", ""),
                "tag": f"{verb.get('type', '')} · {verb.get('block', '')}",
                "options": _build_verb_choices(verb, field, prepared[field], rng) if include_options else [],
            })
    rng.shuffle(questions)
    return questions


def build_vocabulary_questions(words, all_words, rng=None, *, include_options=True):
    """Preparación pura que puede ejecutarse en un trabajador sin acceder a Tk."""
    from core.pdf_parser import lesson_label
    rng = rng or random
    questions = []
    for word in words:
        expected = word['translation']
        candidates = ([candidate['translation'] for candidate in all_words if candidate['word'] != word['word']]
                      if include_options else [])
        questions.append({'word': dict(word), 'term': word['word'], 'field': 'translation',
            'prompt': '¿Cuál es su significado en español?', 'correct_answer': expected,
            'options': build_choices(expected, candidates, rng) if include_options else [], 'context': word.get('example', ''),
            'tag': f"Lección {lesson_label(word)} · {word.get('category', '')}"})
    rng.shuffle(questions)
    return questions
