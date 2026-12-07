"""
Módulo para extracción, parseo y persistencia de datos (PDF y JSON)
para vocabulario y verbos en EnglishFlow.

Soporta organización por Libros:
- Libro 1: Lecciones 1 - 30 (tres bloques de diez)
- Libro 2: Lecciones 31 - 60
- Libro 3: Lecciones 61 - 90
- Extra: Lecciones adicionales / Módulos especiales

Clasificación gramatical:
- Noun (Sustantivo)
- Verb (Verbo)
- Adjective (Adjetivo)
- Adverb (Adverbio)
- Idiom (Modismo, Frase o Expresión)
"""

import glob
import json
import os
import re
from datetime import datetime
from core.storage import write_json
from core.context_examples import context_sentence, EXAMPLES_JSON
from core.catalog_cache import cached_value
from core.paths import data_directory, install_seed, is_packaged
from typing import Any, Dict, List, Optional, Tuple

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None

# Rutas estándar de almacenamiento
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = str(data_directory())
PDFS_DIR = os.path.join(DATA_DIR, "pdfs")
VOCABULARY_JSON = os.path.join(DATA_DIR, "vocabulary.json")
VERBS_JSON = os.path.join(DATA_DIR, "verbs.json")


def ensure_directories():
    """Crea los directorios data/ y data/pdfs/ si no existen."""
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(PDFS_DIR, exist_ok=True)


def get_book_for_lesson(lesson: int) -> str:
    """
    Retorna el libro asignado según la lección.
    En EnglishFlow, todas las lecciones 1 a 30 (de los 3 PDFs) corresponden a 'Libro 1'.
    """
    if 1 <= lesson <= 30:
        return "Libro 1"
    elif 31 <= lesson <= 60:
        return "Libro 2"
    elif 61 <= lesson <= 90:
        return "Libro 3"
    else:
        return "Extra"


def get_lesson_range(lesson: int) -> str:
    """Calcula el rango de lecciones estándar (1-10, 11-20, 21-30 o Extra)."""
    if 1 <= lesson <= 10:
        return "1-10"
    elif 11 <= lesson <= 20:
        return "11-20"
    elif 21 <= lesson <= 30:
        return "21-30"
    else:
        return "Extra"


GENERAL_RANGES = ["Todas (1-30)", "Lecciones 1-10", "Lecciones 11-20", "Lecciones 21-30"]


def general_lesson_bounds(general_range):
    return {GENERAL_RANGES[0]: (1, 30), GENERAL_RANGES[1]: (1, 10),
            GENERAL_RANGES[2]: (11, 20), GENERAL_RANGES[3]: (21, 30)}[general_range]


def specific_lesson_options(general_range):
    start, end = general_lesson_bounds(general_range)
    return ([f"Todas del bloque ({start}-{end})"]
            + [f"Solo Lección {n}" for n in range(start, end + 1)]
            + [f"Lecciones {n} y {n + 1}" for n in range(start, end, 2)]
            + ([f"Lecciones {start}-{start + 4}", f"Lecciones {start + 5}-{end}"]
               if end - start == 9 else ["Lecciones 1-10", "Lecciones 11-20", "Lecciones 21-30"]))


def selected_lessons(general_range, specific=None):
    start, end = general_lesson_bounds(general_range)
    allowed = set(range(start, end + 1))
    if specific is None or specific.startswith("Todas del bloque"):
        return allowed
    if specific not in specific_lesson_options(general_range):
        raise ValueError("El filtro específico no pertenece al rango general.")
    numbers = [int(n) for n in re.findall(r"\d+", specific)]
    if "-" in specific:
        wanted = set(range(numbers[0], numbers[-1] + 1))
    else:
        wanted = set(numbers)
    return allowed & wanted


def word_lessons(word):
    """Respeta rangos compartidos que la fuente no separa por lección."""
    declared = word.get("lessons")
    if isinstance(declared, list) and declared:
        return {int(n) for n in declared}
    shared = re.search(r"Lessons?\s+(\d+)\s*[-–—]\s*(\d+)",
                       word.get("block", ""), re.IGNORECASE)
    if shared:
        start, end = map(int, shared.groups())
        if start <= end and end - start <= 30:
            return set(range(start, end + 1))
    return {int(word.get("lesson", 0))}


def lesson_label(word):
    lessons = sorted(word_lessons(word))
    return " y ".join(str(n) for n in lessons)


def filter_vocabulary(words, general_range, specific=None):
    wanted = selected_lessons(general_range, specific)
    return [w for w in words if word_lessons(w) & wanted]


def add_lesson_metadata(words):
    for word in words:
        # Los JSON anteriores no distinguen ejemplos propios de editoriales.
        # Conservar cualquier texto válido, incluida su escritura original.
        example = word.get("example")
        if not isinstance(example, str) or not example.strip():
            word["example"] = context_sentence(word.get("word", ""), translation=word.get("translation", ""))
        word["lessons"] = sorted(word_lessons(word))
        word["shared_lessons"] = len(word["lessons"]) > 1
    return words


def generate_context_sentence(word, category="Noun", translation="", block=""):
    """Ejemplo natural del banco editorial; vacío si se importa un término nuevo."""
    return context_sentence(word, translation=translation)


def assign_grammatical_category(word: str, translation: str, context: str = "") -> str:
    """
    Asigna de forma inteligente y robusta la categoría gramatical de la palabra
    (Noun, Verb, Adjective, Adverb, Idiom) evaluando el término en inglés,
    su significado en español y el contexto.
    """
    eng_l = word.lower().strip()
    esp_l = translation.lower().strip()

    # 1. Idioms / Expresiones / Frases conversacionales / Preguntas
    if any(c in word for c in ["?", "!", "...", "¿", "¡"]):
        return "Idiom"

    idiom_prefixes = (
        "how ", "what ", "where ", "who ", "when ", "which ", "whose", "why ",
        "excuse me", "here you are", "go for a walk", "right now", "come alive",
        "wide awake", "what about", "as follows", "by the way", "sunny side up",
        "do the laundry", "5ft ", "take care of", "put out", "keep order",
        "waving hello", "playing ball", "riding bicycles", "get in", "find out",
        "looking for", "to try on", "on sale", "this way", "main course",
        "fill out", "head of family", "money orders", "get married", "move out",
        "take over", "shipping lines", "shipping terminal", "land-locked"
    )
    if any(eng_l.startswith(p) for p in idiom_prefixes):
        return "Idiom"

    if eng_l in [
        "yes, i do", "yes, of course", "hello", "never mind", "thank you",
        "how about you", "how's work", "how are you", "see you later"
    ]:
        return "Idiom"

    # Frases de 3 o más palabras sin artículos determinantes simples
    words_count = len(eng_l.split())
    if words_count >= 3 and not any(eng_l.startswith(art) for art in ["the ", "a ", "an ", "three piece "]):
        return "Idiom"

    # 2. Verbs (Verbos y formas verbales)
    if eng_l.startswith("to ") or eng_l.startswith("to\t"):
        return "Verb"

    known_verbs = {
        "i am", "you are", "he is", "she is", "it is", "we are", "they are",
        "there is", "can", "could", "may", "should", "must", "will", "would",
        "i will", "i will have", "i would like", "may i", "would you like",
        "got", "has", "have", "stay", "leaves", "tells", "let's", "belong to",
        "requires", "weigh", "wears", "bloom", "boils", "grow", "measure"
    }
    if eng_l in known_verbs:
        return "Verb"

    # English noun suffix check
    noun_suffixes = (
        "er", "or", "ist", "ian", "ant", "ent", "ment", "tion", "sion",
        "ence", "ance", "ity", "ness", "ship", "hood"
    )
    # Known English verbs ending in er/or/ent/etc:
    verb_exceptions_with_noun_suffixes = {
        "deliver", "discover", "enter", "order", "recover", "remember",
        "consider", "offer", "differ", "suffer", "bother", "shiver", "whisper"
    }
    if (eng_l.endswith(noun_suffixes) 
            and eng_l not in verb_exceptions_with_noun_suffixes
            and not eng_l.startswith("to ")):
        return "Noun"

    # Verbos en español (infinitivos o reflexivos)
    esp_first_word = re.split(r"[,;/\s]+", esp_l)[0]
    non_verb_es_words = {
        "lugar", "hogar", "primer", "mujer", "mar", "pan", "sur", "flor",
        "color", "calor", "sabor", "alrededor", "pesar", "azúcar", "cantar",
        "chofer", "taller", "suéter", "líder", "dólar", "militar", "radar",
        "solar", "titular", "familiar", "celular", "par", "bar", "ayer"
    }
    if (esp_first_word.endswith(("ar", "er", "ir", "arse", "erse", "irse"))
            and esp_first_word not in non_verb_es_words):
        return "Verb"

    verb_phrases = (
        "cuidar de", "tener ", "hacer ", "pedir ", "dar ", "irse ",
        "darse ", "salir ", "llegar ", "deber ", "apagar "
    )
    if any(esp_l.startswith(v) for v in verb_phrases):
        return "Verb"

    non_verb_ings = {
        "building", "pudding", "ceiling", "morning", "evening",
        "dressing room", "shipping lines", "shipping terminal", "spring"
    }
    if eng_l.endswith("ing") and eng_l not in non_verb_ings:
        return "Verb"

    # 3. Adverbs (Adverbios y expresiones adverbiales)
    known_adverbs = {
        "always", "never", "often", "rarely", "sometimes", "usually", "frequently",
        "quickly", "briefly", "nearly", "also", "below", "however", "otherwise",
        "outside", "over", "through", "until", "while", "abroad", "after", "before",
        "only", "then", "not", "together", "soon", "late", "early", "well", "here",
        "there", "above", "around", "behind", "between", "in", "on", "under",
        "with", "without", "about", "across", "into"
    }
    if eng_l in known_adverbs:
        return "Adverb"
    if esp_l.endswith("mente") or esp_first_word.endswith("mente"):
        return "Adverb"

    # 4. Adjectives (Adjetivos y descriptores)
    known_adjectives = {
        "far", "near", "tall", "short", "big", "small", "large", "little",
        "black", "blue", "green", "red", "white", "yellow", "pink", "purple",
        "dark", "light", "high", "low", "long", "narrow", "wide", "tight", "loose",
        "new", "old", "royal blue", "alone", "dry", "wet", "busy", "careful",
        "crooked", "cute", "dangerous", "dull", "empty", "easy", "exciting",
        "fancy", "friendly", "full", "handsome", "happy", "hard", "heavy",
        "hungry", "loud", "lucky", "messy", "neat", "noisy", "old fashioned",
        "plain", "poor", "quiet", "rich", "rough", "sharp", "shiny", "smooth",
        "soft", "straight", "strong", "sweet", "sweeter", "thick", "thin",
        "thirsty", "weak", "wealthy", "ambitious", "disappointing", "restless",
        "thankful", "few", "fresh", "least", "less", "more", "own", "awful",
        "gentle", "lovely", "majestic", "nice", "pleased", "sick", "upset",
        "bright", "broad", "ethnic", "foreign", "orderly", "cold", "cloudy",
        "cool", "foggy", "hot", "rainy", "snowy", "sunny", "warm", "windy",
        "bald", "blond", "curly", "elderly", "reddish", "shaved", "slender",
        "well built", "expensive", "cheap", "fast", "fat", "dirty", "clean",
        "closed", "open", "ugly", "young", "baked", "fried", "golden", "grilled",
        "juicy", "scrambled", "stuffed", "tender", "whole", "skim", "married",
        "retired", "legal", "suitable", "asleep", "awake", "fewer", "fewest",
        "a few", "a little", "a lot of", "both", "many", "much", "some", "any", "no"
    }
    if eng_l in known_adjectives:
        return "Adjective"

    # 5. Noun (Por defecto para objetos, personas, lugares, alimentos, prendas)
    return "Noun"


def get_default_vocabulary() -> List[Dict[str, Any]]:
    """Genera datos de ejemplo de vocabulario organizados por libros y lecciones."""
    return [
        {
            "id": 1,
            "word": "Streamline",
            "phonetic": "/ˈstriːmlaɪn/",
            "translation": "Optimizar, agilizar procesos",
            "lesson": 3,
            "lesson_range": "1-10",
            "book": "Libro 1",
            "category": "Verb",
            "example": "We need to streamline the onboarding process.",
            "block": "Bloque 01 - Acciones",
        },
        {
            "id": 2,
            "word": "Leverage",
            "phonetic": "/ˈliːvərɪdʒ/",
            "translation": "Aprovechar, apalancar recursos",
            "lesson": 5,
            "lesson_range": "1-10",
            "book": "Libro 1",
            "category": "Verb",
            "example": "We should leverage modern AI tools to code faster.",
            "block": "Bloque 02 - Recursos",
        },
        {
            "id": 3,
            "word": "Insightful",
            "phonetic": "/ˈɪnsaɪtfʊl/",
            "translation": "Perspicaz, esclarecedor",
            "lesson": 7,
            "lesson_range": "1-10",
            "book": "Libro 1",
            "category": "Adjective",
            "example": "She gave an insightful presentation on modern UI design.",
            "block": "Bloque 03 - Cualidades",
        },
        {
            "id": 4,
            "word": "Milestone",
            "phonetic": "/ˈmaɪlstoʊn/",
            "translation": "Hito, acontecimiento clave",
            "lesson": 8,
            "lesson_range": "1-10",
            "book": "Libro 1",
            "category": "Noun",
            "example": "Completing Phase 1 was an important milestone.",
            "block": "Bloque 04 - Logros",
        },
        {
            "id": 5,
            "word": "Overwhelmed",
            "phonetic": "/ˌoʊvərˈwelmd/",
            "translation": "Abrumado, sobrecargado",
            "lesson": 10,
            "lesson_range": "1-10",
            "book": "Libro 1",
            "category": "Adjective",
            "example": "He felt overwhelmed by the amount of homework.",
            "block": "Bloque 05 - Emociones",
        },
        {
            "id": 6,
            "word": "Benchmark",
            "phonetic": "/ˈbentʃmɑːrk/",
            "translation": "Punto de referencia, estándar",
            "lesson": 12,
            "lesson_range": "11-20",
            "book": "Libro 1",
            "category": "Noun",
            "example": "This framework sets the benchmark for speed.",
            "block": "Lesson 12 - Family and Activities",
        },
        {
            "id": 7,
            "word": "Resilience",
            "phonetic": "/rɪˈzɪliəns/",
            "translation": "Resiliencia, capacidad de sobreponerse",
            "lesson": 14,
            "lesson_range": "11-20",
            "book": "Libro 1",
            "category": "Noun",
            "example": "Consistent study builds cognitive resilience.",
            "block": "Lesson 14 - Prepositions of Place",
        },
        {
            "id": 8,
            "word": "Scalable",
            "phonetic": "/ˈskeɪləbəl/",
            "translation": "Escalable, ampliable",
            "lesson": 16,
            "lesson_range": "11-20",
            "book": "Libro 1",
            "category": "Adjective",
            "example": "We designed a scalable desktop architecture.",
            "block": "Lesson 16 - Object Pronouns",
        },
        {
            "id": 9,
            "word": "Unravel",
            "phonetic": "/ʌnˈrævəl/",
            "translation": "Desentrañar, descifrar",
            "lesson": 18,
            "lesson_range": "11-20",
            "book": "Libro 1",
            "category": "Verb",
            "example": "Detectives tried to unravel the mystery.",
            "block": "Lesson 18 - Weather",
        },
        {
            "id": 10,
            "word": "Feasible",
            "phonetic": "/ˈfiːzəbəl/",
            "translation": "Factible, viable",
            "lesson": 20,
            "lesson_range": "11-20",
            "book": "Libro 1",
            "category": "Adjective",
            "example": "The proposed timeline is completely feasible.",
            "block": "Lesson 20 - Height and Other Descriptions",
        },
        {
            "id": 11,
            "word": "Disruptive",
            "phonetic": "/dɪsˈrʌptɪv/",
            "translation": "Disruptivo, innovador radical",
            "lesson": 22,
            "lesson_range": "21-30",
            "book": "Libro 1",
            "category": "Adjective",
            "example": "Generative AI is a disruptive technology.",
            "block": "Bloque 01 - Lessons 21-22",
        },
        {
            "id": 12,
            "word": "Thrive",
            "phonetic": "/θraɪv/",
            "translation": "Prosperar, desarrollarse con éxito",
            "lesson": 25,
            "lesson_range": "21-30",
            "book": "Libro 1",
            "category": "Verb",
            "example": "Students thrive when practicing with interactive apps.",
            "block": "Bloque 06 - Lessons 25-26",
        },
    ]


def get_default_verbs() -> List[Dict[str, Any]]:
    """Genera datos de ejemplo de verbos regulares e irregulares organizados por bloques."""
    return [
        {
            "id": 1,
            "infinitive": "arise",
            "past_simple": "arose",
            "past_participle": "arisen",
            "gerund": "arising",
            "translation": "surgir, levantarse",
            "type": "Irregular",
            "block": "Bloque 1",
            "page": 1,
        },
        {
            "id": 2,
            "infinitive": "choose",
            "past_simple": "chose",
            "past_participle": "chosen",
            "gerund": "choosing",
            "translation": "elegir, escoger",
            "type": "Irregular",
            "block": "Bloque 1",
            "page": 1,
        },
        {
            "id": 3,
            "infinitive": "drive",
            "past_simple": "drove",
            "past_participle": "driven",
            "gerund": "driving",
            "translation": "conducir, manejar",
            "type": "Irregular",
            "block": "Bloque 1",
            "page": 1,
        },
        {
            "id": 4,
            "infinitive": "develop",
            "past_simple": "developed",
            "past_participle": "developed",
            "gerund": "developing",
            "translation": "desarrollar",
            "type": "Regular",
            "block": "Bloque 1",
            "page": 1,
        },
        {
            "id": 5,
            "infinitive": "achieve",
            "past_simple": "achieved",
            "past_participle": "achieved",
            "gerund": "achieving",
            "translation": "lograr, alcanzar",
            "type": "Regular",
            "block": "Bloque 1",
            "page": 1,
        },
        {
            "id": 6,
            "infinitive": "freeze",
            "past_simple": "froze",
            "past_participle": "frozen",
            "gerund": "freezing",
            "translation": "congelar(se)",
            "type": "Irregular",
            "block": "Bloque 2",
            "page": 2,
        },
        {
            "id": 7,
            "infinitive": "speak",
            "past_simple": "spoke",
            "past_participle": "spoken",
            "gerund": "speaking",
            "translation": "hablar",
            "type": "Irregular",
            "block": "Bloque 2",
            "page": 2,
        },
        {
            "id": 8,
            "infinitive": "write",
            "past_simple": "wrote",
            "past_participle": "written",
            "gerund": "writing",
            "translation": "escribir",
            "type": "Irregular",
            "block": "Bloque 2",
            "page": 2,
        },
        {
            "id": 9,
            "infinitive": "improve",
            "past_simple": "improved",
            "past_participle": "improved",
            "gerund": "improving",
            "translation": "mejorar",
            "type": "Regular",
            "block": "Bloque 2",
            "page": 2,
        },
        {
            "id": 10,
            "infinitive": "manage",
            "past_simple": "managed",
            "past_participle": "managed",
            "gerund": "managing",
            "translation": "gestionar, administrar",
            "type": "Regular",
            "block": "Bloque 2",
            "page": 2,
        },
        {
            "id": 11,
            "infinitive": "swim",
            "past_simple": "swam",
            "past_participle": "swum",
            "gerund": "swimming",
            "translation": "nadar",
            "type": "Irregular",
            "block": "Bloque 2",
            "page": 3,
        },
        {
            "id": 12,
            "infinitive": "organize",
            "past_simple": "organized",
            "past_participle": "organized",
            "gerund": "organizing",
            "translation": "organizar",
            "type": "Regular",
            "block": "Bloque 2",
            "page": 3,
        },
    ]


def parse_vocabulary_pdf(
    pdf_path: str,
    output_json: Optional[str] = VOCABULARY_JSON,
    auto_save: bool = True,
    start_id: int = 1,
) -> List[Dict[str, Any]]:
    """
    Parsea un archivo PDF de vocabulario organizado por lecciones (Lessons 1-10, 11-20, 21-30, etc.)
    extrayendo palabras, traducciones, asignando lecciones, libros y categorías gramaticales.
    """
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"El archivo PDF no fue encontrado: {pdf_path}")

    if PdfReader is None:
        raise ImportError("pypdf no está disponible en el entorno.")

    reader = PdfReader(pdf_path)
    extracted_words: List[Dict[str, Any]] = []
    current_lesson = 1
    current_block = ""
    word_id = start_id

    fn = os.path.basename(pdf_path).lower()
    default_book = "Libro 1"
    if "1-10" in fn:
        current_lesson = 1
    elif "11-20" in fn:
        current_lesson = 11
    elif "21-30" in fn:
        current_lesson = 21
    else:
        current_lesson = 1

    for page_idx, page in enumerate(reader.pages):
        if page.get_contents() is None:
            continue
        layout_text = page.extract_text(extraction_mode="layout") or ""
        lines = layout_text.splitlines()

        for raw_line in lines:
            line = raw_line.rstrip()
            sline = line.strip()
            if not sline:
                continue

            # Descartar encabezados generales repetitivos
            if any(h in sline for h in [
                "VOCABULARIO", "Material organizado", "Guía de estudio",
                "Nota de uso", "Contenido:", "Índice de lecciones:", "Fuente:"
            ]):
                continue

            # Detectar encabezados de bloque o lección (deben iniciar al principio de la línea)
            lm = re.match(r"^(?:Lesson|Lecci[oó]n)\s*(\d+)", sline, re.IGNORECASE)
            bm = re.match(r"^Bloque\s*(\d+)", sline, re.IGNORECASE)
            if lm or bm:
                if "English" not in sline:
                    current_block = sline
                    if lm:
                        current_lesson = int(lm.group(1))
                    elif bm:
                        b_num = int(bm.group(1))
                        if "1-10" in fn:
                            current_lesson = b_num
                        elif "21-30" in fn:
                            if "21–22" in sline or "21-22" in sline:
                                current_lesson = 21
                            elif "23–24" in sline or "23-24" in sline:
                                current_lesson = 23
                            elif "25–26" in sline or "25-26" in sline:
                                current_lesson = 25
                            elif "27–28" in sline or "27-28" in sline:
                                current_lesson = 27
                            elif "29–30" in sline or "29-30" in sline:
                                current_lesson = 29
                    continue

            # Encabezado de columnas
            if "English" in sline and "Espa" in sline:
                continue

            # Intentar extracción en 2 columnas:
            # Formato estándar: número n1 con su contenido, seguido por n1+1 con su contenido
            m_lead = re.match(r"^\s*(\d+)\s+(.*)$", line)
            if m_lead:
                n1 = int(m_lead.group(1))
                rest = m_lead.group(2)
                split_m = re.split(rf"\s{{4,}}{n1 + 1}\s+", rest, maxsplit=1)

                # Procesar columna 1
                col1_raw = split_m[0].strip()
                p1 = re.split(r"\s{2,}", col1_raw)
                if len(p1) >= 2:
                    eng1 = p1[0].strip()
                    esp1 = " ".join(p1[1:]).strip()
                    book = get_book_for_lesson(current_lesson)
                    l_range = get_lesson_range(current_lesson)
                    cat = assign_grammatical_category(eng1, esp1, current_block)
                    clean_block = re.sub(r"\s*[·•-]?\s*P[aá]gina\s*\d+.*$", "", current_block, flags=re.IGNORECASE).strip()
                    clean_block = clean_block or f"Lección {current_lesson}"
                    ex_sentence = generate_context_sentence(eng1, cat, esp1, clean_block)

                    extracted_words.append({
                        "id": word_id,
                        "word": eng1,
                        "phonetic": "",
                        "translation": esp1,
                        "lesson": current_lesson,
                        "lesson_range": l_range,
                        "book": book,
                        "category": cat,
                        "example": ex_sentence,
                        "block": clean_block,
                    })
                    word_id += 1

                # Procesar columna 2 (si existe en la línea)
                if len(split_m) == 2:
                    col2_raw = split_m[1].strip()
                    p2 = re.split(r"\s{2,}", col2_raw)
                    if len(p2) >= 2:
                        eng2 = p2[0].strip()
                        esp2 = " ".join(p2[1:]).strip()
                        book = get_book_for_lesson(current_lesson)
                        l_range = get_lesson_range(current_lesson)
                        cat = assign_grammatical_category(eng2, esp2, current_block)
                        clean_block = re.sub(r"\s*[·•-]?\s*P[aá]gina\s*\d+.*$", "", current_block, flags=re.IGNORECASE).strip()
                        clean_block = clean_block or f"Lección {current_lesson}"
                        ex_sentence = generate_context_sentence(eng2, cat, esp2, clean_block)

                        extracted_words.append({
                            "id": word_id,
                            "word": eng2,
                            "phonetic": "",
                            "translation": esp2,
                            "lesson": current_lesson,
                            "lesson_range": l_range,
                            "book": book,
                            "category": cat,
                            "example": ex_sentence,
                            "block": clean_block,
                        })
                        word_id += 1
                continue

            # Patrón de respaldo para formatos de una sola columna o con separador (guion / dos puntos)
            parts = re.split(r"\s*[-–—:|]\s*", sline, maxsplit=1)
            if len(parts) == 2:
                word_part = parts[0].strip()
                trans_part = parts[1].strip()

                phonetic_match = re.search(r"/([^/]+)/", word_part)
                phonetic = f"/{phonetic_match.group(1)}/" if phonetic_match else ""
                clean_word = re.sub(r"/[^/]+/", "", word_part).strip()

                if clean_word and trans_part:
                    book = get_book_for_lesson(current_lesson)
                    l_range = get_lesson_range(current_lesson)
                    cat = assign_grammatical_category(clean_word, trans_part, current_block)
                    clean_block = re.sub(r"\s*[·•-]?\s*P[aá]gina\s*\d+.*$", "", current_block, flags=re.IGNORECASE).strip()
                    clean_block = clean_block or f"Lección {current_lesson}"
                    ex_sentence = generate_context_sentence(clean_word, cat, trans_part, clean_block)

                    extracted_words.append({
                        "id": word_id,
                        "word": clean_word,
                        "phonetic": phonetic,
                        "translation": trans_part,
                        "lesson": current_lesson,
                        "lesson_range": l_range,
                        "book": book,
                        "category": cat,
                        "example": ex_sentence,
                        "block": clean_block,
                    })
                    word_id += 1

    if not extracted_words:
        raise ValueError("No se encontraron filas de vocabulario en este PDF.")
    add_lesson_metadata(extracted_words)

    if auto_save and output_json:
        ensure_directories()
        payload = {
            "version": "2.0",
            "source_pdf": os.path.basename(pdf_path),
            "updated_at": datetime.now().isoformat(),
            "total": len(extracted_words),
            "words": extracted_words,
        }
        write_json(output_json, payload)

    return extracted_words


def scan_and_sync_all_pdfs(
    pdf_dir: str = PDFS_DIR,
    output_json: str = VOCABULARY_JSON,
) -> List[Dict[str, Any]]:
    """
    Escanea el directorio data/pdfs/ (o el especificado) en busca de todos los archivos PDF,
    los procesa organizados por Libros y guarda el conjunto completo y unificado en data/vocabulary.json.
    """
    ensure_directories()
    pdf_files = [p for p in glob.glob(os.path.join(pdf_dir, "*.pdf"))
                 if not re.search(r"verb", os.path.basename(p), re.IGNORECASE)]

    if not pdf_files:
        return []

    # Ordenar priorizando 1-10, luego 11-20, luego 21-30, luego el resto
    def sort_key(p: str):
        fn = os.path.basename(p).lower()
        if "1-10" in fn or "1_10" in fn:
            return 1
        elif "11-20" in fn or "11_20" in fn:
            return 2
        elif "21-30" in fn or "21_30" in fn:
            return 3
        return 10

    pdf_files.sort(key=sort_key)

    all_words: List[Dict[str, Any]] = []
    current_id = 1

    for pdf_path in pdf_files:
        try:
            pdf_words = parse_vocabulary_pdf(
                pdf_path,
                output_json=None,
                auto_save=False,
                start_id=current_id,
            )
            all_words.extend(pdf_words)
            current_id = len(all_words) + 1
        except Exception as e:
            print(f"Error procesando {pdf_path}: {e}")

    if all_words:
        payload = {
            "version": "2.0",
            "sources": [os.path.basename(p) for p in pdf_files],
            "updated_at": datetime.now().isoformat(),
            "total": len(all_words),
            "words": all_words,
        }
        write_json(output_json, payload)

    return all_words


def init_default_data():
    """
    Inicializa los directorios data/ y sincroniza o crea los archivos JSON
    con datos reales de los PDFs si están disponibles en data/pdfs/.
    """
    ensure_directories()

    if is_packaged():
        install_seed("vocabulary.json", VOCABULARY_JSON)
        install_seed("verbs.json", VERBS_JSON)
        return

    # Si hay PDFs en data/pdfs/, sincronizarlos
    pdf_files = glob.glob(os.path.join(PDFS_DIR, "*.pdf"))
    if pdf_files and not os.path.exists(VOCABULARY_JSON):
        scan_and_sync_all_pdfs()

    if not os.path.exists(VOCABULARY_JSON):
        vocab_data = {
            "version": "2.0",
            "updated_at": datetime.now().isoformat(),
            "total": len(get_default_vocabulary()),
            "words": get_default_vocabulary(),
        }
        with open(VOCABULARY_JSON, "w", encoding="utf-8") as f:
            json.dump(vocab_data, f, ensure_ascii=False, indent=2)

    if not os.path.exists(VERBS_JSON):
        seed_verbs()


def load_vocabulary(force_refresh: bool = False) -> List[Dict[str, Any]]:
    """Carga el catálogo existente sin sustituir datos dañados ni cambios manuales."""
    init_default_data()
    if force_refresh:
        synced = scan_and_sync_all_pdfs()
        if synced:
            return synced
    def read():
        with open(VOCABULARY_JSON, encoding="utf-8") as stream:
            payload = json.load(stream)
        if not isinstance(payload, (dict, list)):
            raise ValueError("El catálogo de vocabulario debe ser un objeto o una lista.")
        words = payload if isinstance(payload, list) else payload.get("words", [])
        if not isinstance(words, list):
            raise ValueError("'words' debe ser una lista de palabras.")
        for index, word in enumerate(words, 1):
            if not isinstance(word, dict) or any(not isinstance(word.get(field), str) or not word[field].strip()
                                                for field in ("word", "translation")):
                raise ValueError(f"Palabra {index}: faltan el término o su significado.")
        return add_lesson_metadata(words)
    return cached_value(("words", str(VOCABULARY_JSON)), [VOCABULARY_JSON, EXAMPLES_JSON], read)


def generate_gerund(infinitive, past_simple=""):
    """Reglas ortográficas y duplicación verificadas para las listas incluidas."""
    base = infinitive.lower().split("/")[0].strip()
    if base.endswith("ie"):
        return base[:-2] + "ying"
    if base.endswith("e") and not base.endswith(("ee", "ye", "oe")) and base != "be":
        return base[:-1] + "ing"
    if base.endswith("c"):
        return base + "king"
    doubled = {"begin", "bet", "cut", "forget", "get", "hit", "let", "put",
               "quit", "run", "set", "shut", "sit", "split", "swim", "win"}
    # El pasado regular indica la consonante duplicada (jogged -> jogging).
    past_forms = [form.strip().lower() for form in past_simple.split("/")]
    if base in doubled or any(form == base + base[-1:] + "ed" for form in past_forms):
        return base + base[-1] + "ing"
    return base + "ing"


def normalize_verbs(rows):
    if not isinstance(rows, list):
        raise ValueError("'verbs' debe ser una lista de verbos.")
    normalized = []
    for number, raw in enumerate(rows, 1):
        if not isinstance(raw, dict):
            raise ValueError(f"Verbo {number}: se esperaba un objeto.")
        verb = dict(raw)
        for field in ("infinitive", "past_simple", "past_participle", "translation"):
            if not isinstance(verb.get(field), str) or not verb[field].strip():
                raise ValueError(f"Verbo {number}: falta el campo '{field}'.")
            verb[field] = " ".join(verb[field].split())
        for field in ("infinitive", "past_simple", "past_participle"):
            verb[field] = verb[field].lower()
        verb["gerund"] = (verb.get("gerund") or generate_gerund(verb["infinitive"], verb["past_simple"])).strip().lower()
        verb_type = str(verb.get("type", "")).lower()
        if verb_type not in ("regular", "irregular"):
            verb_type = ("regular" if verb["past_simple"].endswith("ed")
                         and verb["past_participle"].endswith("ed") else "irregular")
        verb["type"] = verb_type.title()
        block = re.search(r"\d+", str(verb.get("block", "Bloque 1")))
        verb["block"] = f"Bloque {int(block.group()) if block else 1}"
        verb.setdefault("id", number)
        verb["example"] = context_sentence(verb["infinitive"], "verbs") or verb.get("example", "")
        normalized.append(verb)
    return normalized


def save_verbs(verbs, output_json=None, sources=None):
    verbs = normalize_verbs(verbs)
    for idx, verb in enumerate(verbs, 1):
        verb["id"] = idx
    write_json(output_json or VERBS_JSON, {
        "version": "2.1", "updated_at": datetime.now().isoformat(),
        "sources": sources or [], "total": len(verbs), "verbs": verbs,
    })
    return verbs


def seed_verbs(output_json=None, pdf_dir=None):
    """Usar PDFs reales si existen; ejemplos válidos solo si no hay fuentes."""
    directory = pdf_dir or PDFS_DIR
    paths = sorted(p for p in glob.glob(os.path.join(directory, "*.pdf"))
                   if re.search(r"verb", os.path.basename(p), re.IGNORECASE))
    records = []
    if paths and PdfReader is not None:
        for path in paths:
            records.extend(parse_verbs_pdf(path, auto_save=False))
    if not records:
        records = get_default_verbs()
    else:
        # Conservar también los verbos iniciales que no aparecían en los PDF.
        known = {(v["infinitive"], v["type"]) for v in records}
        for verb in get_default_verbs():
            if (verb["infinitive"], verb["type"]) not in known:
                records.append({**verb, "source_pdf": "Datos iniciales"})
    # Unificar repetidos dentro del mismo tipo/bloque, sin perder las dos listas.
    unique = {}
    for verb in records:
        key = (verb["infinitive"], verb["type"], verb["block"])
        unique.setdefault(key, verb)
    return save_verbs(list(unique.values()), output_json, [os.path.basename(p) for p in paths])


def load_verbs():
    """El JSON existente es la fuente de verdad; no se sobrescribe al abrir."""
    ensure_directories()
    if not os.path.exists(VERBS_JSON):
        return seed_verbs()
    def read():
        with open(VERBS_JSON, encoding="utf-8") as stream:
            payload = json.load(stream)
        if not isinstance(payload, (dict, list)):
            raise ValueError("El catálogo de verbos debe ser un objeto o una lista.")
        return normalize_verbs(payload if isinstance(payload, list) else payload.get("verbs", []))
    return cached_value(("verbs", str(VERBS_JSON)), [VERBS_JSON, EXAMPLES_JSON], read)


def parse_verbs_pdf(pdf_path, output_json=None, auto_save=True):
    """Tablas de cuatro/cinco columnas y traducciones que ocupan varias líneas.

    Por defecto fusiona con el catálogo existente, evitando borrar la otra lista.
    Bloque 1 = páginas 1-2; Bloque 2 = páginas 3-4 (salvo bloque explícito).
    """
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"El archivo PDF no fue encontrado: {pdf_path}")
    if PdfReader is None:
        raise ImportError("Instala pypdf para importar un PDF.")
    name = os.path.basename(pdf_path)
    source_type = ("Irregular" if "irregular" in name.lower() else
                   "Regular" if "regular" in name.lower() else None)
    extracted = []
    for page_idx, page in enumerate(PdfReader(pdf_path).pages):
        if page.get_contents() is None:
            continue
        block_name = f"Bloque {page_idx // 2 + 1}"
        last_row = None
        for raw_line in (page.extract_text(extraction_mode="layout") or "").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if re.search(r"listen to|audio|list of|infinitive|imperative", line, re.I):
                last_row = None
                continue
            block_match = re.match(r"(?:Block|Bloque)\s*(\d+)", line, re.I)
            if block_match:
                block_name = f"Bloque {block_match.group(1)}"
                continue
            columns = [v.strip() for v in re.split(r"\s{2,}|\t+|[|]", line) if v.strip()]
            if len(columns) < 4:
                # Continuación alineada bajo Significado, nunca encabezados o pies.
                indent = len(raw_line) - len(raw_line.lstrip())
                if last_row is not None and len(columns) == 1 and indent > 50:
                    last_row["translation"] += " " + line
                continue
            base, past, participle = [v.lower() for v in columns[:3]]
            if not re.fullmatch(r"[a-z]+(?:[ '-][a-z]+)*(?:\s*/\s*[a-z]+)?", base):
                continue
            if not re.fullmatch(r"[a-z /'-]+", past + participle):
                continue
            base = base.split("/")[0].strip()
            has_gerund = len(columns) >= 5 and columns[3].lower().endswith("ing")
            translation = " ".join(columns[4:] if has_gerund else columns[3:])
            verb_type = source_type or ("Regular" if past.endswith("ed") and participle.endswith("ed") else "Irregular")
            correction = ""
            # Erratas presentes en los PDF incluidos; conservar la procedencia.
            if base == "freeze" and past == "freezed":
                past, participle, verb_type = "froze", "frozen", "Irregular"
                correction = "La fuente decía freezed; corregido a froze / frozen."
            elif base == "snow" and past == "snow":
                past = participle = "snowed"
                correction = "La fuente omitía -ed en pasado y participio."
            elif base == "substitute" and participle == "susbtituted":
                participle = "substituted"
                correction = "Corregida errata tipográfica del participio."
            verb = {"id": len(extracted) + 1, "infinitive": base,
                    "past_simple": past, "past_participle": participle,
                    "gerund": columns[3].lower() if has_gerund else generate_gerund(base, past),
                    "translation": translation, "type": verb_type,
                    "block": block_name, "page": page_idx + 1, "source_pdf": name}
            if correction:
                verb["source_note"] = correction
            extracted.append(verb)
            last_row = verb
    if not extracted:
        raise ValueError("No se encontraron filas de verbos. El PDF debe contener texto y columnas legibles.")
    extracted = normalize_verbs(extracted)
    if auto_save:
        target = output_json or VERBS_JSON
        existing = []
        if os.path.exists(target):
            with open(target, encoding="utf-8") as stream:
                payload = json.load(stream)
            existing = normalize_verbs(payload if isinstance(payload, list) else payload.get("verbs", []))
        merged = {(v["infinitive"], v["type"], v["block"]): v for v in existing}
        for verb in extracted:
            merged[(verb["infinitive"], verb["type"], verb["block"])] = verb
        save_verbs(list(merged.values()), target,
                   sorted({v.get("source_pdf", "JSON") for v in merged.values()}))
    return extracted
