"""Corrección compartida por vocabulario y verbos, independiente de la GUI."""

import re
import unicodedata


def normalize_answer(value):
    """Ignora caja, acentos, espacios repetidos y puntuación final decorativa."""
    text = unicodedata.normalize("NFD", str(value).strip().lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.replace("’", "'")
    return " ".join(text.split()).strip(" .!?¡¿")


def answer_variants(expected, normalizer=normalize_answer):
    """Acepta sinónimos explícitos y formas opcionales: congelar(se)."""
    if isinstance(expected, (list, tuple, set)):
        variants = set()
        for value in expected:
            variants.update(answer_variants(value, normalizer))
        return variants
    text = str(expected)
    variants = {normalizer(text)}
    for part in re.split(r"[,;/|]|\s+or\s+", text, flags=re.IGNORECASE):
        variants.add(normalizer(part))
        # Solo expandir sufijos marcados como opcionales, no palabras parciales.
        if re.search(r"\(se\)", part, re.IGNORECASE):
            variants.add(normalizer(re.sub(r"\(se\)", "", part, flags=re.I)))
            variants.add(normalizer(re.sub(r"\(se\)", "se", part, flags=re.I)))
        elif "(" in part:
            variants.add(normalizer(re.sub(r"\([^)]*\)", "", part)))
    variants.discard("")
    return variants


def writing_normalizer(strictness="Tolerante"):
    if strictness == "Tolerante":
        return normalize_answer
    if strictness == "Estándar":
        return lambda value: " ".join(unicodedata.normalize("NFC", str(value)).strip().lower().split())
    if strictness == "Estricto":
        return lambda value: unicodedata.normalize("NFC", str(value)).strip()
    raise ValueError("Estrictez no válida.")


def answers_match(answer, expected, strictness="Tolerante"):

    """Coincidencia completa; jamás aceptar subcadenas como 'no hablar'."""
    normalizer = writing_normalizer(strictness)
    normalized = normalizer(answer)
    if not normalized:
        return False
    valid = answer_variants(expected, normalizer)
    if normalized in valid:
        return True
    # Se pueden escribir varias alternativas, pero TODAS deben ser válidas.
    parts = [normalizer(p) for p in re.split(r"[,;/|]", str(answer))]
    return len(parts) > 1 and all(p and p in valid for p in parts)
