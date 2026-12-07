"""Logros calculados a partir del progreso real; no modifican el perfil."""
from datetime import date, timedelta


def best_streak(profile):
    days = sorted(date.fromisoformat(day) for day, seconds in profile.get('daily_study', {}).items()
                  if seconds >= 60)
    best = run = 0
    previous = None
    for day in days:
        run = run + 1 if previous is not None and day == previous + timedelta(days=1) else 1
        best = max(best, run)
        previous = day
    return best


def achievement_status(profile):
    stats = profile.get('stats', {})
    exams = stats.get('completed_exams', 0)
    precision = any(item.get('total', 0) >= 10 and item.get('accuracy', 0) >= 90
                    for item in profile.get('exam_history', []))
    rules = [
        ('primer_examen', 'Primer paso', 'Concluye tu primer examen.', exams, 1, 'exámenes'),
        ('diez_examenes', 'Constancia', 'Concluye diez exámenes.', exams, 10, 'exámenes'),
        ('cien_aciertos', 'Cien aciertos', 'Acumula cien respuestas correctas.', stats.get('correct_answers', 0), 100, 'aciertos'),
        ('una_hora', 'Una hora de práctica', 'Acumula sesenta minutos de estudio activo.', stats.get('study_seconds', 0) / 60, 60, 'min'),
        ('tres_dias', 'Tres días seguidos', 'Estudia al menos un minuto durante tres días consecutivos.', best_streak(profile), 3, 'días'),
        ('precision', 'Gran precisión', 'Obtén 90% en un examen de al menos diez preguntas.', int(precision), 1, 'exámenes'),
    ]
    return [dict(id=key, title=title, description=description, unlocked=value >= target,
                 progress=min(value / target, 1), detail=f'{min(value, target):g} / {target} {unit}')
            for key, title, description, value, target, unit in rules]
