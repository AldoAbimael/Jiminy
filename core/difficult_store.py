"""Bóveda persistente de errores y progreso de recuperación por término/campo."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from core.answer_utils import normalize_answer
from core.storage import write_json

from core.paths import data_directory

DIFFICULT_JSON = data_directory() / 'difficult_words.json'


def empty_vault():
    return {'version': 1, 'items': [], 'processed_events': []}


def load_vault(path=None):
    path = Path(path or DIFFICULT_JSON)
    if not path.exists():
        write_json(path, empty_vault())
    with path.open(encoding='utf-8') as stream:
        vault = json.load(stream)
    if not isinstance(vault, dict) or not isinstance(vault.get('items'), list):
        raise ValueError('La bóveda de errores no tiene un formato válido.')
    vault.setdefault('processed_events', [])
    return vault


def question_key(module, question):
    identity = (module, normalize_answer(question['term']), question.get('field', 'translation'),
                normalize_answer(question['correct_answer']))
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode('utf-8')).hexdigest()[:24]


def record_answer(module, question, answer, correct, event_id, path=None, *, answered_at=None):
    vault = load_vault(path)
    if event_id in vault['processed_events']:
        return vault
    source_module = question.get('source_module', module)
    if source_module not in ('vocabulary', 'verbs'):
        raise ValueError('Módulo de origen no válido.')
    key = question.get('review_key') or question_key(source_module, question)
    item = next((row for row in vault['items'] if row['key'] == key), None)
    if correct and not question.get('review_key'):
        return vault
    now = (answered_at or datetime.now(timezone.utc)).isoformat()
    if not correct:
        snapshot = {k: v for k, v in question.items() if k not in ('review_key', 'options', 'source_module')}
        if item is None:
            item = {'key': key, 'module': source_module, 'question': snapshot, 'mistakes': 0,
                    'correct_streak': 0, 'resolved': False, 'first_seen': now}
            vault['items'].append(item)
        item.update(question=snapshot, last_answer=answer, last_seen=now, resolved=False, correct_streak=0)
        item['mistakes'] += 1
    elif item is not None:
        item['correct_streak'] += 1
        item['resolved'] = item['correct_streak'] >= 2
        item['last_reviewed'] = now
    vault['processed_events'].append(event_id)
    write_json(path or DIFFICULT_JSON, vault)
    return vault


def record_grammar_answer(attempt, snapshot, path=None):
    """Conserva errores por ejercicio y recupera con dos repasos independientes."""
    if attempt.source_module != 'grammar':
        raise ValueError('La entrega no es de Gramática.')
    if attempt.assisted or (attempt.correct and attempt.session_module != 'review'):
        return
    key = 'grammar:exercise:v1:' + snapshot['exercise']['id']
    vault = load_vault(path)
    if attempt.event_id in vault['processed_events']:
        return
    item = next((row for row in vault['items'] if row['key'] == key), None)
    now = attempt.answered_at.isoformat(timespec='microseconds')
    if not attempt.correct:
        if item is None:
            item = {'key': key, 'module': 'grammar', 'mistakes': 0, 'first_seen': now, 'recovery_times': []}
            vault['items'].append(item)
        item['mistakes'] += 1
        item['first_seen'] = min(item['first_seen'], now)
        if now >= item.get('last_seen', now):
            item.update(question=snapshot, last_answer=snapshot['answer'], last_seen=now)
            item['recovery_times'] = [when for when in item['recovery_times'] if when > now]
    elif item is not None and now >= item['last_seen']:
        item['recovery_times'] = sorted([*item['recovery_times'], now])[-2:]
    if item is not None:
        recovered = item['recovery_times']
        item.update(correct_streak=len(recovered), resolved=len(recovered) >= 2)
        if recovered:
            item['last_reviewed'] = recovered[-1]
        else:
            item.pop('last_reviewed', None)
    vault['processed_events'].append(attempt.event_id)
    write_json(path or DIFFICULT_JSON, vault)


def pending_errors(module='Todos', path=None, *, include_grammar=False):
    return [item for item in load_vault(path)['items']
            if not item.get('resolved')
            and (item['module'] == module
                 or (module == 'Todos' and (include_grammar or item['module'] != 'grammar')))]
