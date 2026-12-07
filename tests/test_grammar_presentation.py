"""Esquema de anotaciones y cobertura editorial del libro."""

from hashlib import sha256
import json
import unittest

from core.grammar import CommonError
from core.grammar_catalog import CatalogError, load_production_catalog
from core.grammar_presentation import (
    Bilingual, Diagram, EducationTable, Paragraph, PRESENTATION_PATH, SentenceComparison, Structure,
    load_presentation, parse_presentation,
)


class GrammarPresentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_production_catalog()
        cls.books = load_presentation(cls.catalog)

    def test_comparison_and_diagrams_use_validated_editorial_data(self):
        comparison = next(block for page in self.books["topic.present-simple"].pages for block in page.blocks
                          if isinstance(block, SentenceComparison) and "desaparece" in block.title)
        self.assertEqual([label for label, _ in comparison.stages], ["Afirmativa", "Negativa", "Interrogativa"])
        for _, example in comparison.stages:
            self.assertEqual("".join(segment.text for segment in example.segments), example.example.en)
            self.assertTrue(example.example.es)
        for invalid in ("scene", "translation", "annotation"):
            draft = json.loads(PRESENTATION_PATH.read_text(encoding="utf8"))
            if invalid == "scene":
                draft["concepts"]["concept.prep-time-calendar"]["diagrams"][0]["panels"][0]["scene"] = "under"
            else:
                entry = draft["concepts"]["concept.simple-questions"]["comparisons"][0]["stages"][0]["example"]
                if invalid == "translation":
                    entry["es"] = ""
                else:
                    entry["segments"][0][1] = "Otto"
            with self.subTest(invalid=invalid), self.assertRaises(CatalogError):
                parse_presentation(self.catalog, draft)
        diagrams = [block for page in self.books["topic.prepositions"].pages for block in page.blocks
                    if isinstance(block, Diagram)]
        self.assertEqual({item.kind for item in diagrams}, {"space", "time"})

    def test_present_simple_has_three_annotated_structures_and_conjugation(self):
        pages = self.books["topic.present-simple"].pages
        structural = {page.title: [type(block) for block in page.blocks] for page in pages}
        for label in ("Estructura afirmativa", "Estructura negativa", "Estructura interrogativa"):
            self.assertIn(Structure, structural[label])
        tables = [block for page in pages for block in page.blocks if isinstance(block, EducationTable)]
        self.assertEqual(len(tables), 1)
        self.assertIn(("study", "studies"), tables[0].rows)
        self.assertIn(("have", "has"), tables[0].rows)
        self.assertTrue(any(isinstance(block, Bilingual) and block.segments for page in pages for block in page.blocks))

    def test_structures_validate_references_and_preserve_the_exact_example(self):
        for change in ("schema", "topic", "concept", "role", "text", "table"):
            with self.subTest(change=change):
                source = json.loads(PRESENTATION_PATH.read_text(encoding="utf8"))
                annotation = source["concepts"]["concept.simple-uses"]
                if change == "schema":
                    source["schema_version"] = True
                elif change in ("topic", "concept"):
                    source[f"{change}s"]["unknown"] = {}
                elif change == "role":
                    annotation["structure"][0][0] = "adverb_of_nonsense"
                elif change == "text":
                    annotation["examples"]["We water the plants every Tuesday."][0][1] = "They"
                else:
                    annotation["table_rules"] = ["unknown"]
                with self.assertRaises(CatalogError):
                    parse_presentation(self.catalog, source)

    def test_every_lesson_and_all_editorial_examples_notes_and_errors_are_reachable(self):
        self.assertEqual(len(self.books), 6)
        seen_lessons = []
        annotations = json.loads(PRESENTATION_PATH.read_text(encoding="utf8"))["concepts"]
        for topic in self.catalog.topics:
            pages = self.books[topic.id].pages
            self.assertEqual(pages[0].title, "Introducción")
            self.assertEqual(pages[-1].title, "Resumen y práctica")
            lessons = tuple(dict.fromkeys(page.lesson_title for page in pages if page.lesson_title))
            self.assertEqual(lessons, tuple(lesson.title for lesson in topic.lessons))
            seen_lessons.extend(lessons)
            for lesson in topic.lessons:
                blocks = [block for page in pages if page.lesson_title == lesson.title for block in page.blocks]
                examples = [block.example for block in blocks if isinstance(block, Bilingual)]
                texts = [block.text for block in blocks if isinstance(block, Paragraph)]
                errors = [block for block in blocks if isinstance(block, CommonError)]
                for concept in lesson.concepts:
                    self.assertIn(concept.explanation, texts)
                    replaced = set(annotations.get(concept.id, {}).get("table_rules", ()))
                    for rule in concept.rules:
                        if sha256(rule.encode("utf8")).hexdigest() not in replaced:
                            self.assertIn(rule, texts)
                    for example in concept.examples:
                        self.assertIn(example, examples)
                    for note in concept.exceptions:
                        self.assertIn(note, texts)
                    for error in concept.common_errors:
                        self.assertIn(error, errors)
        self.assertEqual(len(seen_lessons), 9)

    def test_pronoun_comparison_preserves_all_four_roles_and_usage_notes(self):
        blocks = [block for page in self.books["topic.pronouns"].pages for block in page.blocks]
        table = next(block for block in blocks if isinstance(block, EducationTable) and block.title == "Cuatro formas según la función")
        self.assertEqual(table.headers, ("Sujeto", "Objeto", "Determinante posesivo", "Pronombre posesivo"))
        self.assertEqual(table.rows, (("I", "me", "my", "mine"), ("you", "you", "your", "yours"),
                                     ("he", "him", "his", "his"), ("she", "her", "her", "hers"),
                                     ("it", "it", "its", "—"), ("we", "us", "our", "ours"),
                                     ("they", "them", "their", "theirs")))
        self.assertIn("una o varias personas", table.note)
        self.assertIn("uso habitual", table.note)

    def test_every_concept_has_guided_explanation_and_three_to_five_annotated_examples(self):
        draft = json.loads(PRESENTATION_PATH.read_text(encoding="utf8"))
        teaching_count = 0
        for topic in self.catalog.topics:
            pages = self.books[topic.id].pages
            self.assertTrue(all(isinstance(item, Paragraph) for item in pages[-1].blocks))
            for lesson in topic.lessons:
                for concept in lesson.concepts:
                    with self.subTest(concept=concept.id):
                        row = draft["concepts"][concept.id]
                        self.assertIn("spanish", row["teaching"])
                        self.assertEqual(set(row["examples"]), {item.en for item in concept.examples})
                        self.assertIn(len(concept.examples) + len(row["extra_examples"]), (3, 4, 5))
                        teaching_count += 1
            for page in pages:
                self.assertTrue(all(block.segments for block in page.blocks if isinstance(block, Bilingual)))
        self.assertEqual(teaching_count, 28)
