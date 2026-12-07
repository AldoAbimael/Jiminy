"""Páginas pedagógicas derivadas del catálogo. El motor no usa este recurso."""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

from core.grammar import CommonError, Example, Topic
from core.grammar_catalog import CatalogError, _items, _json_object, _object, _text, _texts, _unique


PRESENTATION_PATH = Path(__file__).resolve().parent / "resources" / "grammar" / "presentation-v1.json"
ROLES = frozenset(("subject", "verb", "auxiliary", "complement", "punctuation", "unmarked", "target"))
DIAGRAM_SCENES = {
    "space": frozenset(("in", "on", "under", "above", "behind", "front", "between", "beside", "near", "at")),
    "time": frozenset(("period", "date", "clock")),
    "quantity": frozenset(("some", "any", "no", "every")),
}


@dataclass(frozen=True)
class Paragraph:
    title: str
    text: str


@dataclass(frozen=True)
class Segment:
    role: str
    text: str


@dataclass(frozen=True)
class Structure:
    segments: tuple[Segment, ...]


@dataclass(frozen=True)
class Bilingual:
    example: Example
    segments: tuple[Segment, ...] = ()
    note: str = ""


@dataclass(frozen=True)
class DiagramPanel:
    scene: str
    label: str
    detail: str


@dataclass(frozen=True)
class Diagram:
    title: str
    kind: str
    panels: tuple[DiagramPanel, ...]
    note: str


@dataclass(frozen=True)
class SentenceComparison:
    title: str
    stages: tuple[tuple[str, Bilingual], ...]
    takeaway: str


@dataclass(frozen=True)
class EducationTable:
    title: str
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    note: str = ""


@dataclass(frozen=True)
class BookPage:
    title: str
    lesson_title: str
    blocks: tuple[Paragraph | Structure | Bilingual | EducationTable | Diagram | SentenceComparison | CommonError, ...]


@dataclass(frozen=True)
class TopicBook:
    title: str
    pages: tuple[BookPage, ...]
    goal: str = ""


def _segments(value, path):
    segments = []
    for pair, address in _items(value, path, minimum=1):
        if not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[0], str) or pair[0] not in ROLES:
            raise CatalogError(f"{address}: se esperaba un par de rol semántico y texto")
        _text(pair[1], address)
        segments.append(Segment(*pair))
    return tuple(segments)


def _table(value, path):
    row = _object(value, path, "title headers rows", "note")
    headers = _texts(row["headers"], f"{path}.headers", minimum=2)
    _unique(headers, f"{path}.headers")
    rows = tuple(_texts(cells, address) for cells, address in _items(row["rows"], f"{path}.rows", minimum=1))
    if len(headers) > 4 or any(len(cells) != len(headers) for cells in rows):
        raise CatalogError(f"{path}: se esperan dos a cuatro columnas de anchura uniforme")
    return EducationTable(_text(row["title"], f"{path}.title"), headers, rows,
                          _text(row["note"], f"{path}.note") if "note" in row else "")


def _checked_segments(value, text, path):
    segments = _segments(value, path)
    if "".join(segment.text for segment in segments) != text:
        raise CatalogError(f"{path}: los segmentos deben conservar la oración original")
    return segments


def _bilingual(value, path):
    row = _object(value, path, "en es segments", "note")
    example = Example(_text(row["en"], f"{path}.en"), _text(row["es"], f"{path}.es"))
    segments = _checked_segments(row["segments"], example.en, f"{path}.segments")
    if all(segment.role in ("unmarked", "punctuation") for segment in segments):
        raise CatalogError(f"{path}: hay que señalar al menos una parte del ejemplo")
    return Bilingual(example, segments, _text(row["note"], f"{path}.note") if "note" in row else "")


def _diagram(value, path):
    row = _object(value, path, "title kind panels note")
    kind = _text(row["kind"], f"{path}.kind")
    if kind not in DIAGRAM_SCENES:
        raise CatalogError(f"{path}: tipo de diagrama desconocido")
    panels = []
    for value, address in _items(row["panels"], f"{path}.panels", minimum=2):
        item = _object(value, address, "scene label detail")
        scene = _text(item["scene"], f"{address}.scene")
        if scene not in DIAGRAM_SCENES[kind]:
            raise CatalogError(f"{address}: escena inválida para {kind}")
        panels.append(DiagramPanel(scene, _text(item["label"], f"{address}.label"),
                                   _text(item["detail"], f"{address}.detail")))
    _unique((panel.scene for panel in panels), f"{path}.panels")
    if len(panels) > 4:
        raise CatalogError(f"{path}: el diagrama admite hasta cuatro escenas")
    return Diagram(_text(row["title"], f"{path}.title"), kind, tuple(panels), _text(row["note"], f"{path}.note"))


def _comparison(value, path):
    row = _object(value, path, "title stages takeaway")
    stages = []
    for value, address in _items(row["stages"], f"{path}.stages", minimum=2):
        item = _object(value, address, "label example")
        stages.append((_text(item["label"], f"{address}.label"), _bilingual(item["example"], f"{address}.example")))
    _unique((name for name, _ in stages), f"{path}.stages")
    if len(stages) > 3:
        raise CatalogError(f"{path}: la comparación admite hasta tres pasos")
    return SentenceComparison(_text(row["title"], f"{path}.title"), tuple(stages),
                              _text(row["takeaway"], f"{path}.takeaway"))


def _concept_pages(concept, lesson_title, annotation):
    path = concept.id
    row = _object(annotation, path, "", "title structure examples table table_rules teaching extra_examples diagrams comparisons")
    title = _text(row["title"], f"{path}.title") if "title" in row else concept.title
    raw_examples = row.get("examples", {})
    if not isinstance(raw_examples, dict) or raw_examples.keys() - {item.en for item in concept.examples}:
        raise CatalogError(f"{path}: referencia a un ejemplo que no está en el concepto")
    examples = []
    for example in concept.examples:
        segments = _checked_segments(raw_examples[example.en], example.en, f"{path}.examples") if example.en in raw_examples else ()
        examples.append(Bilingual(example, segments))
    new_examples = tuple(_bilingual(item, address) for item, address in
                         _items(row.get("extra_examples", []), f"{path}.extra_examples"))
    _unique((item.example.en.casefold() for item in (*examples, *new_examples)), f"{path}.extra_examples")
    table = _table(row["table"], f"{path}.table") if "table" in row else None
    replacements = _texts(row.get("table_rules", []), f"{path}.table_rules")
    tags = {sha256(rule.encode("utf8")).hexdigest() for rule in concept.rules}
    if replacements and (table is None or set(replacements) - tags):
        raise CatalogError(f"{path}: la regla sustituida por una tabla ha cambiado o no existe")

    explanation = [Paragraph("", concept.explanation)]
    if "structure" in row:
        explanation.append(Structure(_segments(row["structure"], f"{path}.structure")))
    explanation.extend(Paragraph("Regla", rule) for rule in concept.rules
                       if sha256(rule.encode("utf8")).hexdigest() not in replacements)
    explanation.extend(examples[:1])
    yield BookPage(title, lesson_title, tuple(explanation))
    if table is not None:
        yield BookPage(table.title, lesson_title, (table,))
    if "teaching" in row:
        teaching = _object(row["teaching"], f"{path}.teaching", "how why tip", "spanish")
        labels = {"how": "Paso a paso", "why": "Por qué funciona", "spanish": "Del español al inglés", "tip": "Para recordar"}
        blocks = tuple(Paragraph(label, _text(teaching[key], f"{path}.teaching.{key}"))
                       for key, label in labels.items() if key in teaching)
        yield BookPage(f"{title} · Cómo se usa", lesson_title, (*blocks, *new_examples[:1]))
        new_examples = new_examples[1:]
    for key, parse in (("diagrams", _diagram), ("comparisons", _comparison)):
        for value, address in _items(row.get(key, []), f"{path}.{key}"):
            visual = parse(value, address)
            yield BookPage(visual.title, lesson_title, (visual,))
    details = [*examples[1:], *(Paragraph("Nota", item) for item in concept.exceptions), *concept.common_errors]
    if details:
        yield BookPage(f"{title} · Ejemplos y errores frecuentes", lesson_title, tuple(details))
    if new_examples:
        yield BookPage(f"{title} · En contexto", lesson_title, new_examples)


def build_book(topic: Topic, overview=None, annotations=None) -> TopicBook:
    """Proyecta las lecciones en su orden editorial, incluso sin anotaciones."""
    row = _object({} if overview is None else overview, topic.id, "", "title use when goals summary")
    title = _text(row["title"], f"{topic.id}.title") if "title" in row else topic.title
    annotations = annotations or {}
    first_lesson = topic.lessons[0]
    first_concept = first_lesson.concepts[0]
    lesson_context = first_lesson.title
    goals = _text(row["goals"], f"{topic.id}.goals") if "goals" in row else lesson_context
    intro = [Paragraph("Cuándo se utiliza", _text(row["when"], f"{topic.id}.when") if "when" in row else first_concept.explanation)]
    if "use" in row:
        intro.insert(0, Paragraph("En qué consiste", _text(row["use"], f"{topic.id}.use")))
    intro.append(Paragraph("Qué aprenderás", goals))
    pages = []
    for lesson in topic.lessons:
        for concept in lesson.concepts:
            pages.extend(_concept_pages(concept, lesson.title, annotations.get(concept.id, {})))
    intro.extend(block for block in pages[0].blocks if isinstance(block, Bilingual))
    pages.insert(0, BookPage("Introducción", lesson_context, tuple(intro)))
    summary = tuple(Paragraph("", item) for item in _texts(row.get("summary", []), f"{topic.id}.summary"))
    if not summary:
        summary = tuple(Paragraph(lesson.title, " · ".join(concept.title for concept in lesson.concepts))
                        for lesson in topic.lessons)
    pages.append(BookPage("Resumen y práctica", "", summary))
    return TopicBook(title, tuple(pages), goals)


def parse_presentation(catalog, value) -> dict[str, TopicBook]:
    document = _object(value, "presentación", "schema_version topics concepts")
    if type(document["schema_version"]) is not int or document["schema_version"] != 1:
        raise CatalogError("Versión de presentación gramatical incompatible")
    topics = document["topics"]
    concepts = document["concepts"]
    known_topics = {topic.id for topic in catalog.topics}
    known_concepts = {concept.id for topic in catalog.topics for lesson in topic.lessons for concept in lesson.concepts}
    if not isinstance(topics, dict) or topics.keys() - known_topics:
        raise CatalogError("La presentación hace referencia a un tema desconocido")
    if not isinstance(concepts, dict) or concepts.keys() - known_concepts:
        raise CatalogError("La presentación hace referencia a un concepto desconocido")
    return {topic.id: build_book(topic, topics.get(topic.id, {}), concepts) for topic in catalog.topics}


def load_presentation(catalog, path=PRESENTATION_PATH) -> dict[str, TopicBook]:
    with Path(path).open(encoding="utf8") as source:
        return parse_presentation(catalog, json.load(source, object_pairs_hook=_json_object))
