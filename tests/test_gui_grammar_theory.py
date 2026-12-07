"""Navegación aislada y acceso al catálogo real de Gramática."""

from dataclasses import replace
import json
import sys
from time import perf_counter
from tkinter import Label
import unittest
from unittest.mock import patch

import customtkinter as ctk

from core.grammar import ExerciseKind
from gui import theme
from gui.components.grammar_book import ComparisonGrid, DiagramGrid, SceneDrawing, SegmentBand

import test_gui_smoke as desktop
import test_gui_dropdown_clicks as dropdown


class GrammarTheoryTests(unittest.TestCase):
    setUpClass = classmethod(desktop.DesktopInteractionTests.setUpClass.__func__)
    setUp = desktop.DesktopInteractionTests.setUp
    close_app = desktop.DesktopInteractionTests.close_app
    until = desktop.DesktopInteractionTests.until
    click = desktop.DesktopInteractionTests.click
    windows_click = dropdown.DropdownClickTests.windows_click

    def open_book(self):
        self.click(self.app.sidebar.nav_buttons["grammar"])
        view = self.app.views["grammar"]
        self.until(lambda: view.catalog is not None)
        return view

    @staticmethod
    def page_texts(widget):
        if isinstance(widget, SegmentBand):
            separator = " " if widget._formula else ""
            return (separator.join(control.cget("text") for control, _, _, _ in widget._parts),)
        if isinstance(widget, (ctk.CTkLabel, Label)):
            return (widget.cget("text"),)
        return tuple(text for child in widget.winfo_children() for text in GrammarTheoryTests.page_texts(child))

    def test_welcome_and_three_modes_have_separate_screens(self):
        view = self.open_book()
        self.assertEqual(view.screen, "welcome")
        self.assertFalse(view.session_panel.winfo_ismapped())
        view.begin_button.invoke()
        self.assertEqual(view.screen, "modes")
        for title, route in (("Practicar", "practice"), ("Evaluaciones", "assessment"), ("Aprender", "topics")):
            view.mode_buttons[title].invoke()
            self.assertEqual(view.screen, route)
            view.return_button.invoke()
            self.assertEqual(view.screen, "modes")
        view.return_button.invoke()
        self.assertEqual(view.screen, "welcome")
        view.begin_button.invoke()
        self.app.sidebar.nav_buttons["dashboard"].invoke()
        self.assertEqual(self.app.active_view, "dashboard")
        self.until(lambda: not view.winfo_ismapped())
        self.assertFalse(view.winfo_ismapped())
        self.app.sidebar.nav_buttons["grammar"].invoke()
        self.app.update()
        self.assertTrue(view.winfo_ismapped())
        self.assertEqual(view.screen, "welcome")
        self.assertFalse(self.errors, self.errors)

    def test_ten_topics_per_page_and_return_to_correct_list_page(self):
        view = self.open_book()
        view.begin_button.invoke()
        view.mode_buttons["Aprender"].invoke()
        self.app.update()
        self.assertEqual(len(view.topic_buttons), 6)
        self.assertEqual(view.pager.caption.cget("text"), "Página 1 de 1")
        self.assertEqual(view.pager.previous.cget("state"), "disabled")
        self.assertEqual(view.pager.next.cget("state"), "disabled")

        original = view.catalog
        for count in (9, 10, 11, 23):
            with self.subTest(count=count):
                extra = tuple(replace(original.topics[0], id=f"topic.extra-{i}", title=f"Tema adicional {i}")
                              for i in range(7, count + 1))
                view._catalog_loaded(replace(original, topics=(*original.topics, *extra)))
                self.assertEqual(len(view.topic_buttons), min(10, count))
                self.assertEqual(view.pager.previous.cget("state"), "disabled")
                for offset in range(10, count, 10):
                    self.assertEqual(view.pager.next.cget("state"), "normal")
                    view.pager.next.invoke()
                    self.assertEqual(len(view.topic_buttons), min(10, count - offset))
                    self.assertEqual(view.pager.caption.cget("text"), f"Página {offset // 10 + 1} de {(count + 9) // 10}")
                self.assertEqual(view.pager.next.cget("state"), "disabled")
                visible = list(view.topic_buttons)
                view.topic_buttons[visible[-1]].invoke()
                self.assertEqual(view.screen, "book")
                view.return_button.invoke()
                self.assertEqual(view.screen, "topics")
                self.assertEqual(list(view.topic_buttons), visible)
                while view.pager.previous.cget("state") == "normal":
                    view.pager.previous.invoke()
        self.assertFalse(self.errors, self.errors)

    def test_welcome_shows_live_totals_and_mode_focus(self):
        view = self.open_book()
        self.assertEqual(view.begin_button.cget("text"), "Comenzar a aprender →")
        welcome = view.welcome_body
        self.assertEqual(len(welcome.find_withtag("topic-title")), 6)
        texts = tuple(welcome.itemcget(item, "text") for item in welcome.find_withtag("total"))
        self.assertEqual(texts, ("6", "Temas", "9", "Lecciones", "120", "Ejercicios"))
        view.begin_button.invoke()
        card = view.mode_buttons["Aprender"]
        self.app.update()
        self.assertGreaterEqual(card.winfo_height() / view._get_widget_scaling(), 120)
        self.app.focus_force()
        card.focus_set()
        self.app.update()
        card.event_generate("<KeyPress-Return>")
        card.event_generate("<KeyRelease-Return>")
        self.assertEqual(view.screen, "topics")

    @unittest.skipUnless(sys.platform == "win32", "Clics nativos de Windows.")
    def test_native_card_clicks_on_icon_description_and_surface(self):
        self.native_clicks = 0
        view = self.open_book()
        self.app.lift()
        self.app.focus_force()
        view.begin_button.invoke()
        for title, part, result in (("Aprender", "icon", "topics"), ("Practicar", "description", "practice"),
                                    ("Evaluaciones", None, "assessment")):
            self.app.update()
            card = view.mode_buttons[title]
            target = getattr(card, part) if part else card
            self.windows_click(target, target.winfo_width() // 2 if part else 5, target.winfo_height() // 2)
            self.assertEqual(view.screen, result)
            view.return_button.invoke()
        self.assertEqual(self.native_clicks, 3)

    def test_present_simple_has_visual_structures_tables_and_fixed_page_controls(self):
        view = self.open_book()
        view.begin_button.invoke()
        view.mode_buttons["Aprender"].invoke()
        view.topic_buttons["topic.present-simple"].invoke()
        view.pager.next.invoke()
        self.app.update()
        page = view.reading_page
        self.assertEqual(page.page.title, "Estructura afirmativa")
        bands = [widget for child in page.winfo_children() for widget in child.winfo_children()
                 if isinstance(widget, SegmentBand)]
        self.assertEqual(len(bands), 2)
        chips = [part[0] for part in bands[0]._parts if part[2]]
        self.assertEqual(len({chip.cget("fg") for chip in chips}), 3)
        while view.reading_page.page.title != "Conjugación de tercera persona":
            self.assertEqual(view.pager.next.cget("state"), "normal")
            view.pager.next.invoke()
        self.app.geometry("1000x660")
        self.app.update()
        self.assertFalse(page.winfo_exists())
        table = next(child for child in view.reading_page.winfo_children() if isinstance(child, ComparisonGrid))
        self.assertTrue(table.winfo_ismapped())
        self.assertIn("studies", [cell.cget("text") for cell, _ in table._cells])
        self.assertTrue(view.pager.next.winfo_viewable())
        self.assertGreater(view.pager.winfo_rooty(), view._parent_canvas.winfo_rooty())
        self.assertFalse(self.errors, self.errors)

    def test_interior_pages_start_at_the_known_width_without_resetting_the_arrows(self):
        view = self.open_book()
        view.begin_button.invoke()
        view.mode_buttons["Aprender"].invoke()
        view.topic_buttons["topic.present-simple"].invoke()
        view.pager.next.invoke()
        self.app.update_idletasks()
        width = view.reading_page.winfo_width()
        expected_wrap = max(60, width - 2 * round(16 * view._get_widget_scaling()))
        self.assertGreater(width, 100)
        self.assertTrue(all(control.cget("state") == "normal" for control in (view.pager.previous, view.pager.next)))

        with (patch.object(view.pager.previous, "configure", wraps=view.pager.previous.configure) as previous,
              patch.object(view.pager.next, "configure", wraps=view.pager.next.configure) as next_arrow):
            view.pager.next.invoke()
            self.assertFalse(any("state" in call.kwargs for probe in (previous, next_arrow) for call in probe.call_args_list))
        label = view.reading_page._text_labels[0]
        self.assertEqual(int(label.cget("wraplength")), expected_wrap)
        self.app.geometry("1000x660")
        self.app.update()
        self.assertEqual(int(label.cget("wraplength")),
                         max(60, view.reading_page.winfo_width() - 2 * round(16 * view._get_widget_scaling())))

    def test_native_diagrams_reflow_and_leave_the_pager_visible(self):
        view = self.open_book()
        view.begin_button.invoke()
        view.mode_buttons["Aprender"].invoke()
        view.topic_buttons["topic.prepositions"].invoke()
        for page_title in ("De un periodo a una hora", "Dentro, en contacto o debajo"):
            while view.reading_page.page.title != page_title:
                self.assertEqual(view.pager.next.cget("state"), "normal")
                view.pager.next.invoke()
            self.app.update()
            diagram = next(child for child in view.reading_page.winfo_children() if isinstance(child, DiagramGrid))
            for palette, scale, width in zip(theme.PALETTES, (1.0, 1.25, 1.5), (1360, 1180, 1000)):
                self.app.update_preferences(theme=palette)
                ctk.set_widget_scaling(scale)
                self.app.geometry(f"{width}x700")
                self.app.update()
                self.assertTrue(view.pager.winfo_viewable())
                for tile in diagram.winfo_children():
                    drawing = next(child for child in tile.winfo_children() if isinstance(child, SceneDrawing))
                    self.assertGreater(drawing.winfo_height(), 110)
                    self.assertGreater(len(drawing.find_all()), 1)
                    self.assertEqual(drawing.cget("bg"), theme.BG_INNER)
                    right = view._parent_canvas.winfo_rootx() + view._parent_canvas.winfo_width()
                    self.assertLessEqual(tile.winfo_rootx() + tile.winfo_width(), right)
        self.assertFalse(self.errors, self.errors)

    def test_all_nine_lessons_are_rendered_and_topic_practice_preserves_filters(self):
        view = self.open_book()
        view.begin_button.invoke()
        view.mode_buttons["Aprender"].invoke()
        lessons = set()
        timings = []
        for topic in view.catalog.topics:
            view.topic_buttons[topic.id].invoke()
            self.assertEqual(view.pager.previous.cget("state"), "disabled")
            return_button = view.return_button
            rendered = []
            while True:
                self.app.update_idletasks()
                page = view.reading_page.page
                if page.lesson_title:
                    lessons.add(page.lesson_title)
                rendered.extend(self.page_texts(view.reading_page))
                if view.pager.next.cget("state") == "disabled":
                    break
                previous = view.reading_page
                start = perf_counter()
                view.pager.next.invoke()
                self.app.update_idletasks()
                timings.append((perf_counter() - start) * 1000)
                self.assertFalse(previous.winfo_exists())
                self.assertIs(view.return_button, return_button)
                self.assertEqual(view._parent_canvas.yview()[0], 0)
            text = "\n".join(rendered)
            for lesson in topic.lessons:
                self.assertIn(lesson.title, text)
                for concept in lesson.concepts:
                    self.assertIn(concept.explanation, text)
                    self.assertIn(concept.examples[0].en, text)
                    self.assertIn(concept.examples[0].es, text)
                    self.assertIn(concept.common_errors[0].correction, text)
            view.return_button.invoke()
        self.assertEqual(len(lessons), 9)
        print("GRAMMAR_THEORY_PAGE_MS", json.dumps(timings), flush=True)

        view.return_button.invoke()
        view.mode_buttons["Practicar"].invoke()
        view.quantity.set(2)
        view.format_checks[ExerciseKind.ORDER].toggle()
        view.return_button.invoke()
        view.mode_buttons["Aprender"].invoke()
        view.topic_buttons["topic.pronouns"].invoke()
        while view.pager.next.cget("state") == "normal":
            view.pager.next.invoke()
        view.practice_topic_button.invoke()
        self.assertEqual(view.screen, "practice")
        self.assertEqual(view._filters()["topic_id"], "topic.pronouns")
        self.assertNotIn(ExerciseKind.ORDER, view._filters()["kinds"])
        self.assertEqual(view.quantity.get(), 2)
        self.assertFalse(self.errors, self.errors)

    def test_semantic_colors_update_in_place_and_layout_stays_inside_viewport(self):
        view = self.open_book()
        view.begin_button.invoke()
        view.mode_buttons["Aprender"].invoke()
        view.topic_buttons["topic.present-simple"].invoke()
        view.pager.next.invoke()
        page = view.reading_page
        formula = next(widget for child in page.winfo_children() for widget in child.winfo_children()
                       if isinstance(widget, SegmentBand))
        colors = []
        for palette, scale, size in zip(theme.PALETTES, (1, 1.25, 1.5), ("1260x820", "1100x760", "1000x700")):
            with self.subTest(palette=palette, scale=scale):
                self.app.update_preferences(theme=palette)
                ctk.set_widget_scaling(scale)
                self.app.geometry(size)
                self.app.update()
                self.assertIs(view.reading_page, page)
                self.assertTrue(view.pager.winfo_viewable())
                viewport = view._parent_canvas
                self.assertGreater(view.pager.winfo_rooty(), viewport.winfo_rooty())
                colors.append(formula._parts[0][0].cget("fg"))
                for control, _, _, _ in formula._parts:
                    self.assertLessEqual(control.winfo_rootx() + control.winfo_width(),
                                         viewport.winfo_rootx() + viewport.winfo_width())
                    center = control.winfo_rooty() + control.winfo_height() / 2 - viewport.winfo_rooty()
                    if center >= viewport.winfo_height():
                        view._manual_scroll("moveto", viewport.yview()[0] + (center - viewport.winfo_height() / 2) / view._extent()[0])
                        self.app.update_idletasks()
                    covered = self.app.winfo_containing(control.winfo_rootx() + control.winfo_width() // 2,
                                                         control.winfo_rooty() + control.winfo_height() // 2)
                    self.assertIsNotNone(covered)
                    self.assertTrue(str(covered) == str(control) or str(covered).startswith(f"{control}."),
                                    f"La ficha {control.cget('text')} queda debajo de {covered}")
        self.assertEqual(len(set(colors)), 3)
        for _ in range(3):
            view.pager.next.invoke()
            view.pager.previous.invoke()
        view.return_button.invoke()
        self.app.show_view("settings")
        self.app.update()
        self.assertFalse(view.pager.winfo_ismapped())
        self.assertIsNone(view._scroll_job)
        self.assertFalse(self.errors, self.errors)
