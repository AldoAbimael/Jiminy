"""Perfil persistente y estadísticas reales, guardadas una sola vez por examen."""

import json
from datetime import datetime, timezone, date, timedelta
from functools import wraps
import math
from pathlib import Path
from threading import RLock

from PIL import Image, ImageChops, ImageDraw, ImageOps

from core.storage import write_json
from core.paths import data_directory, is_packaged

ROOT_DIR = Path(__file__).resolve().parent.parent
PROFILE_JSON = data_directory() / "profile.json"
_profile_lock = RLock()


def _profile_write(function):
    @wraps(function)
    def write(*args, **kwargs):
        with _profile_lock:
            return function(*args, **kwargs)
    return write


def default_profile():
    return {
        "version": 1, "name": "Estudiante", "photo": "", "level": "B2",
        "daily_goal_minutes": 20,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "stats": {"completed_exams": 0, "total_questions": 0,
                  "correct_answers": 0, "global_accuracy": 0.0,
                  "answer_accuracy": 0.0, "study_seconds": 0.0},
        "exam_history": [], "study_sessions": {}, "daily_study": {}, "legacy_study_seconds": 0.0,
    }


def load_profile(path=None):
    path = Path(path or PROFILE_JSON)
    defaults = default_profile()
    if not path.exists():
        with _profile_lock:
            if not path.exists():
                write_json(path, defaults)
                return defaults
    # Los errores de lectura se notifican; nunca se destruye un perfil dañado.
    with path.open(encoding="utf-8") as stream:
        saved = json.load(stream)
    if not isinstance(saved, dict):
        raise ValueError("El perfil debe ser un objeto JSON.")
    defaults.update(saved)
    defaults["stats"] = {**default_profile()["stats"], **saved.get("stats", {})}
    if "study_sessions" not in saved:
        defaults["legacy_study_seconds"] = float(defaults["stats"].get("study_seconds", 0))
    defaults["stats"]["study_seconds"] = round(defaults["legacy_study_seconds"] +
        sum(item["seconds"] for item in defaults["study_sessions"].values()), 3)
    if not isinstance(defaults["exam_history"], list):
        raise ValueError("El historial del perfil debe ser una lista.")
    return defaults


@_profile_write
def update_profile(path=None, **changes):
    allowed = {"name", "photo", "level", "daily_goal_minutes"}
    if set(changes) - allowed:
        raise ValueError("Campo de perfil no editable.")
    if "name" in changes:
        changes["name"] = " ".join(changes["name"].split())
        if not 1 <= len(changes["name"]) <= 60:
            raise ValueError("Escribe un nombre de 1 a 60 caracteres.")
    if "level" in changes and changes["level"] not in ("A1", "A2", "B1", "B2", "C1", "C2"):
        raise ValueError("Nivel no válido.")
    profile = load_profile(path)
    profile.update(changes)
    write_json(path or PROFILE_JSON, profile)
    return profile


@_profile_write
def record_exam(session_id, module, correct, total, duration_seconds=0, path=None, *, completed_at=None):
    if module not in ("vocabulary", "verbs", "review", "grammar") or not session_id:
        raise ValueError("Examen no válido.")
    if not isinstance(total, int) or not isinstance(correct, int) or total <= 0 or not 0 <= correct <= total:
        raise ValueError("Puntuación no válida.")
    if module == "grammar":
        profile = load_profile(path)
        previous = next((item for item in profile["exam_history"] if item.get("id") == session_id), None)
        if previous is not None:
            if (previous["module"], previous["correct"], previous["total"]) != (module, correct, total):
                raise ValueError("El examen ya tiene un resultado distinto.")
            return profile
    profile = checkpoint_study(session_id, duration_seconds, path=path)
    history = profile["exam_history"]
    if any(item.get("id") == session_id for item in history):
        return profile
    history.append({
        "id": session_id, "module": module, "correct": correct, "total": total,
        "accuracy": correct / total * 100,
        "duration_seconds": max(0.0, float(duration_seconds)),
        "completed_at": (completed_at or datetime.now(timezone.utc)).isoformat(),
    })
    # Promedio aritmético de los porcentajes de los exámenes concluidos.
    stats = profile["stats"]
    stats["completed_exams"] = len(history)
    stats["total_questions"] = sum(item["total"] for item in history)
    stats["correct_answers"] = sum(item["correct"] for item in history)
    stats["global_accuracy"] = round(sum(item["accuracy"] for item in history) / len(history), 2)
    stats["answer_accuracy"] = round(stats["correct_answers"] / stats["total_questions"] * 100, 2)
    write_json(path or PROFILE_JSON, profile)
    return profile



@_profile_write
def checkpoint_study(session_id, cumulative_seconds, path=None, day=None):
    """Guarda tiempo acumulado idempotente, incluso de exámenes cancelados."""
    seconds = float(cumulative_seconds)
    if not session_id or not math.isfinite(seconds) or seconds < 0:
        raise ValueError("Tiempo de estudio no válido.")
    profile = load_profile(path)
    sessions = profile["study_sessions"]
    previous = sessions.get(session_id, {}).get("seconds", 0.0)
    delta = max(0.0, seconds - previous)
    if delta <= 0:
        return profile
    day = str(day or date.today().isoformat())
    date.fromisoformat(day)
    sessions[session_id] = {"seconds": round(seconds, 3), "last_day": day}
    profile["daily_study"][day] = round(profile["daily_study"].get(day, 0.0) + delta, 3)
    profile["stats"]["study_seconds"] = round(profile["legacy_study_seconds"] +
        sum(item["seconds"] for item in sessions.values()), 3)
    write_json(path or PROFILE_JSON, profile)
    return profile


def study_streak(profile, today=None):
    """Días consecutivos con al menos un minuto; admite actividad ayer."""
    today = today or date.today()
    days = {date.fromisoformat(day) for day, seconds in profile.get("daily_study", {}).items() if seconds >= 60}
    cursor = today if today in days else today - timedelta(days=1)
    streak = 0
    while cursor in days:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


@_profile_write
def reset_statistics(path=None):
    profile = load_profile(path)
    fresh = default_profile()
    for key in ("stats", "exam_history", "study_sessions", "daily_study", "legacy_study_seconds"):
        profile[key] = fresh[key]
    write_json(path or PROFILE_JSON, profile)
    return profile


def export_progress(destination, path=None, config_path=None, difficult_path=None, *, learning_backup=None):
    """Copia el perfil y, cuando se proporciona, el respaldo SQLite adaptativo."""
    from zipfile import ZipFile, ZIP_DEFLATED
    from core.config_store import load_config
    from core.difficult_store import load_vault
    import os
    import tempfile
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    profile = load_profile(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".zip", delete=False) as stream:
            temporary = Path(stream.name)
        with ZipFile(temporary, "w", ZIP_DEFLATED) as archive:
            photo = Path(profile.get("photo") or "__no_photo__")
            if not photo.is_absolute():
                photo = Path(path or PROFILE_JSON).parent / photo
            if photo.is_file():
                archive.write(photo, "data/avatar.png")
                profile["photo"] = "avatar.png"
            else:
                profile["photo"] = ""
            for name, payload in (("profile", profile), ("config", load_config(config_path)),
                                   ("difficult_words", load_vault(difficult_path))):
                archive.writestr(f"data/{name}.json", json.dumps(payload, ensure_ascii=False, indent=2))
            if learning_backup is not None:
                archive.write(learning_backup, "data/learning.sqlite3")
                learning_note = ("Incluye data/learning.sqlite3. Si configuraste otra ruta adaptativa, "
                                 "restaura ese archivo en la ruta configurada.\n")
            else:
                learning_note = "Este ZIP no contiene una base de aprendizaje adaptativo.\n"
            location = "%LOCALAPPDATA%\\EnglishFlow" if is_packaged() else "la carpeta data del proyecto"
            archive.writestr("LEEME.txt", "Exportación Jiminy. Cierra la aplicación y haz una copia "
                             f"de seguridad. Para restaurar, copia el contenido de data/ a {location}.\n"
                             + learning_note)
        os.replace(temporary, target)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    return target


def circular_image(image, size=512):
    """Recorte centrado proporcional, orientación EXIF y máscara con antialias."""
    square = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGBA"),
                          (size, size), method=Image.Resampling.LANCZOS,
                          centering=(0.5, 0.5))
    scale = 4
    mask = Image.new("L", (size * scale, size * scale), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * scale - 1, size * scale - 1), fill=255)
    mask = mask.resize((size, size), Image.Resampling.LANCZOS)
    square.putalpha(ImageChops.multiply(square.getchannel("A"), mask))
    return square


def set_profile_photo(source, path=None):
    path = Path(path or PROFILE_JSON)
    source = Path(source)
    if source.suffix.lower() not in (".png", ".jpg", ".jpeg"):
        raise ValueError("Selecciona una imagen PNG o JPG.")
    with Image.open(source) as image:
        avatar = circular_image(image)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Nombre nuevo para no romper la foto previa si falla la escritura del JSON.
    from uuid import uuid4
    target = path.parent / f"avatar_{uuid4().hex}.png"
    avatar.save(target, format="PNG")
    profile = load_profile(path)
    old_photo = profile.get("photo", "")
    try:
        profile = update_profile(path, photo=target.name)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    if old_photo.startswith("avatar_") and Path(old_photo).name == old_photo:
        try:
            (path.parent / old_photo).unlink(missing_ok=True)
        except OSError:
            pass  # Una foto antigua no debe bloquear el perfil ya guardado.
    return profile


def load_profile_photo(profile, size, path=None):
    if not profile.get("photo"):
        return None
    photo = Path(profile["photo"])
    if not photo.is_absolute():
        photo = Path(path or PROFILE_JSON).parent / photo
    try:
        with Image.open(photo) as image:
            return circular_image(image, size)
    except (OSError, ValueError):
        return None


def initials(name):
    return "".join(part[0].upper() for part in name.split()[:2]) or "?"
