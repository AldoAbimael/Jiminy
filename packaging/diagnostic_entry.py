"""Recorrido sobre el paquete de diagnóstico. No se incluye en la entrega."""

from contextlib import closing
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
from time import monotonic, sleep
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from core import difficult_store, profile_store
from core.config_store import THEMES
from core.exam_engine import build_vocabulary_questions
from core.grammar import ExerciseKind, Ordering, Selection, SessionMode, SessionPlan, build_session
from core.learning import vocabulary_content_id
from core.learning_integration import capture_answer
from core.learning_store import SQLiteLearningStore
from core.paths import data_directory
from core.pdf_parser import (GENERAL_RANGES, filter_vocabulary, init_default_data,
                             load_verbs, load_vocabulary, word_lessons)
from gui.app import ModernEnglishApp
from main import main


def until(app, condition, seconds=20):
    deadline = monotonic() + seconds
    while not condition():
        if monotonic() >= deadline:
            raise TimeoutError(f"Vista={app.active_view}, almacenamiento={app.storage_status.get()}")
        app.update()
        sleep(0.02)


def drain(app):
    until(app, lambda: not (app.answers.has_unsaved or app.answers.busy or app.answers.needs_delivery))
    assert not app.answers.errors, app.answers.errors


def answer(view, correct=True):
    exercise = view.plan.exercises[view._index]
    response = exercise.response
    control = view.response_control
    if isinstance(response, Selection):
        key = response.correct_option_id if correct else next(
            option.id for option in response.options if option.id != response.correct_option_id)
        control.buttons[key].invoke()
    elif isinstance(response, Ordering):
        for key in response.orders[0]:
            control.token_buttons[key].invoke()
        control.submit_button.invoke()
    else:
        value = response.answers[0] if correct else "respuesta incorrecta"
        control.entry.insert("1.0" if hasattr(control.entry, "_textbox") else 0, value)
        control.submit_button.invoke()


def snapshot(path):
    with SQLiteLearningStore(path, read_only=True) as store:
        history = store.snapshot()
        return history, store.progress(), {
            row.event_id: store.editorial_snapshot(row.event_id)
            for row in history.attempts if row.source_module == "grammar"
        }


def finish_grammar(view, app):
    view.next_button.invoke()
    assert view.current_mode == "results"
    drain(app)
    view.back_button.invoke()


def sample_import(path):
    """PDF mínimo con contenido propio y columnas de texto reconocibles."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=500, height=700)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Courier")})
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 630 Td (1  folding lantern          farol plegable) Tj ET")
    page[NameObject("/Contents")] = stream
    writer.write(path)


def validate_classic(app, root, work):
    app.sidebar.nav_buttons["vocabulary"].invoke()
    vocabulary = app.views["vocabulary"]
    source = work / "Vocabulario original á.pdf"
    sample_import(source)
    with patch("gui.views.vocabulary_view.filedialog.askopenfilename", return_value=str(source)):
        vocabulary.import_button.invoke()
    until(app, lambda: not app.jobs.busy("catalog_write"))
    assert any(item["word"] == "folding lantern" for item in load_vocabulary())
    assert (root / "pdfs" / source.name).read_bytes() == source.read_bytes()
    vocabulary.search_var.set("folding lantern")
    vocabulary._apply_filters()
    assert [item["word"] for item in vocabulary.filtered_words] == ["folding lantern"]

    app.sidebar.nav_buttons["verbs"].invoke()
    verbs = app.views["verbs"]
    for kind in ("Regulares", "Irregulares"):
        verbs.verb_type_selector.set(kind)
        verbs.secondary_menu.set("Ninguna")
        verbs.quantity_control.set(1)
        verbs.test_mode.set("Opción Múltiple" if kind == "Regulares" else "Escritura Libre")
        verbs.timer_verb_switch.select()
        verbs.start_button.invoke()
        until(app, lambda: app.exam_view is verbs)
        assert verbs.timer_enabled
        question, = verbs.questions
        expected = question["correct_answer"]
        if kind == "Regulares":
            choice, = (button for button, option in verbs.option_buttons if option == expected)
            choice.invoke()
            verbs._advance_to_next_question()
            assert verbs.current_mode == "results"
            verbs.cancel_exam()
        else:
            verbs.entry_field.insert(0, expected)
            assert verbs._submit_entry() == "break"
            with patch("gui.views.exam_view.messagebox.askyesno", return_value=True) as confirm:
                assert app._exit_exam_shortcut() == "break"
                confirm.assert_called_once()
        drain(app)
        assert app.exam_view is None and app.sidebar.winfo_ismapped()


def run(export, expected_counts):
    root = data_directory()
    assert sys.frozen and not root.exists(), root
    init_default_data()
    words, verbs = load_vocabulary(), load_verbs()
    types = Counter(v["type"] for v in verbs)
    counts = (len(words), types["Regular"], types["Irregular"])
    assert counts == expected_counts, counts
    ranges = [len(filter_vocabulary(words, name)) for name in GENERAL_RANGES]
    assert ranges[0] == len(words) and all(ranges)
    lessons = sorted({lesson for word in words for lesson in word_lessons(word)})
    initial_catalogs = {name: (root / name).read_bytes() for name in ("vocabulary.json", "verbs.json")}
    init_default_data()
    for name, content in initial_catalogs.items():
        assert (root / name).read_bytes() == content
    due = build_vocabulary_questions(words[:1], words, include_options=False)[0]
    event = capture_answer("vocabulary", due, due["correct_answer"], True, "packaging:0",
                           clock=lambda: datetime.now(timezone.utc) - timedelta(days=20))
    db = root / "learning.sqlite3"
    fixture = Path(__file__).with_name("learning_schema_v1.sql")
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.executescript(fixture.read_text(encoding="utf-8"))
        connection.execute("INSERT INTO policy VALUES (1, 1, '[1, 3, 7, 14]')")
    with SQLiteLearningStore(db) as store:
        store.record_once(event.attempt, snapshot=event.question)
        store.confirm_delivery(event.attempt.event_id)
    started = monotonic()
    app = ModernEnglishApp()
    callback_errors = []
    app.report_callback_exception = lambda *error: callback_errors.append(str(error))
    app.update()
    startup_ms = (monotonic() - started) * 1000
    assert app.profile["name"] == "Estudiante" and app.active_view == "dashboard"
    assert app.title().startswith("Jiminy")
    metrics = app.views["dashboard"].metric_labels
    assert (int(metrics["words"].cget("text")), int(metrics["verbs"].cget("text"))) == (len(words), len(verbs))
    for view in ("vocabulary", "verbs", "settings", "learning"):
        app.sidebar.nav_buttons[view].invoke()
        app.update()
        assert app.active_view == view
    hub = app.views["learning"]
    until(app, lambda: hub.practice.overview is not None)
    overview = hub.practice.overview
    assert overview.categories["vocabulary"].recommended[0] == vocabulary_content_id(due["word"])
    assert snapshot(db)[0].schema_version == 1
    hub.tabs["recommended"].invoke()
    classic = hub.practice
    classic.quantity.set(1)
    classic.start_button.invoke()
    until(app, lambda: app.exam_view is classic)
    assert vocabulary_content_id(classic.questions[0]["word"]) == vocabulary_content_id(due["word"])
    classic._submit_answer(classic.questions[0]["correct_answer"])
    classic._advance_to_next_question()
    assert classic.current_mode == "results"
    drain(app)
    classic.cancel_exam()
    assert hub.section == "recommended"
    validate_classic(app, root, export.parent)

    app.sidebar.nav_buttons["grammar"].invoke()
    grammar = app.views["grammar"]
    until(app, lambda: grammar.begin_button is not None)
    grammar.begin_button.invoke()
    grammar.mode_buttons["Aprender"].invoke()
    grammar.topic_buttons["topic.pronouns"].invoke()
    while grammar.pager.next.cget("state") == "normal":
        grammar.pager.next.invoke()
    grammar.practice_topic_button.invoke()
    assert grammar._filters()["topic_id"] == "topic.pronouns"
    exercises = [item for topic in grammar.catalog.topics for lesson in topic.lessons
                 for item in lesson.exercises]
    assert len(exercises) == 120 and len(grammar.catalog.topics) == 6
    exercise = build_session(grammar.catalog, kinds=(ExerciseKind.CHOICE,), count=1, seed=19).exercises[0]
    grammar.start_session(SessionPlan((exercise,), SessionMode.PRACTICE, None))
    answer(grammar, False)
    assert "Incorrecta" in grammar.feedback.cget("text")
    finish_grammar(grammar, app)
    assert snapshot(db)[0].schema_version == 2

    app.sidebar.nav_buttons["grammar"].invoke()
    grammar.begin_button.invoke()
    grammar.review_errors_button.invoke()
    review = hub.review
    vault = app.answers.integration.vault
    for index in range(3):
        until(app, lambda: not app.jobs.busy("review:grammar-errors"))
        assert review.module_menu.get() == "Gramática"
        review.start_button.invoke()
        until(app, lambda: app.exam_view is grammar)
        assert grammar.plan.exercises == (exercise,)
        if index == 0:
            grammar.rule_button.invoke()
        answer(grammar)
        finish_grammar(grammar, app)
        assert (app.active_view, hub.section) == ("learning", "errors")
        assert [item["correct_streak"] for item in difficult_store.pending_errors("grammar", vault)] == (
            [index] if index < 2 else [])

    app.sidebar.nav_buttons["grammar"].invoke()
    formats = tuple(build_session(grammar.catalog, kinds=(kind,), count=1, seed=19).exercises[0]
                    for kind in ExerciseKind)
    grammar.start_session(SessionPlan(formats, SessionMode.ASSESSMENT, 120))
    assert not grammar.help_frame.winfo_ismapped()
    for index in range(len(formats)):
        if index == 6:
            grammar.skip_button.invoke()
        else:
            answer(grammar)
            assert grammar.feedback.cget("text") == "Respuesta registrada."
        grammar.next_button.invoke()
    assert grammar.current_mode == "results" and "Sin responder: 1" in grammar.summary.cget("text")
    drain(app)
    grammar.back_button.invoke()

    app.sidebar.nav_buttons["settings"].invoke()
    for theme in THEMES:
        app.update_preferences(theme=theme)
    app.update_preferences(reduce_motion=True)
    photo = export.parent / "retrato ficticio.png"
    Image.new("RGB", (40, 40), "#6c7493").save(photo)
    profile_store.set_profile_photo(photo)
    app.speak("Welcome to Jiminy.")
    until(app, lambda: app.audio_status.get().startswith(("Pronunciación", "Audio no disponible")), seconds=25)
    audio = app.audio_status.get()
    with patch("gui.views.settings_view.filedialog.asksaveasfilename", return_value=str(export)):
        app.views["settings"].export_button.invoke()
    until(app, lambda: export.is_file() and not app.answers.jobs.busy("export_progress"))
    expected = snapshot(db)
    assert (len(expected[0].attempts), expected[1].assisted_attempts) == (14, 1)
    assert not expected[0].pending_deliveries
    expected_profile = profile_store.load_profile()
    expected_vault = difficult_store.load_vault()
    app.speak(" ".join(["Jiminy"] * 26))
    until(app, lambda: app.speech.process is not None)
    audio_process = app.speech.process
    app._close_app()
    until(app, lambda: app.closed)
    audio_process.wait(5)
    assert not callback_errors, callback_errors
    with ZipFile(export) as archive:
        assert archive.testzip() is None
        restored = export.parent / "restauración"
        restored.mkdir()
        for name in ("profile.json", "config.json", "difficult_words.json", "learning.sqlite3", "avatar.png"):
            (restored / name).write_bytes(archive.read(f"data/{name}"))
    assert snapshot(restored / db.name) == expected
    assert profile_store.load_profile(restored / "profile.json") == {**expected_profile, "photo": "avatar.png"}
    assert difficult_store.load_vault(restored / "difficult_words.json") == expected_vault
    print(json.dumps({"schema": "v1 to v2", "attempts": len(expected[0].attempts), "assisted": 1,
          "export_restore": True, "audio": audio, "audio_child_closed": audio_process.poll() is not None,
          "exercise_formats": len(formats), "startup_ms": round(startup_ms, 1),
          "pdf_import": True, "classic_verb_modes": 2, "avatar_exported": True,
          "initial_counts": counts, "lesson_counts_by_range": ranges, "lessons": lessons}))


if __name__ == "__main__":
    if len(sys.argv) in (3, 6) and sys.argv[1] == "--acceptance":
        counts = tuple(map(int, sys.argv[3:])) if len(sys.argv) == 6 else (12, 6, 6)
        run(Path(sys.argv[2]).resolve(), counts)
    else:
        main()
