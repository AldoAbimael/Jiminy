"""Importaciones atómicas en segundo plano; conserva el catálogo JSON existente."""
import os
import re
import shutil
from pathlib import Path
from datetime import datetime
from core import pdf_parser as parser
from core.storage import write_json


def _merge(imported):
    if not imported:
        raise ValueError('No hay palabras legibles en los PDF seleccionados.')
    existing = parser.load_vocabulary()
    def key(word):
        return (word['word'].strip().lower(), word['translation'].strip().lower(),
                word.get('book'), tuple(sorted(parser.word_lessons(word))))
    merged = {key(word): dict(word) for word in existing}
    for word in imported:
        identity = key(word)
        record = dict(word)
        # Reimportar el mismo término no debe reemplazar un ejemplo guardado.
        example = merged.get(identity, {}).get('example')
        if isinstance(example, str) and example.strip():
            record['example'] = example
        merged[identity] = record
    words = list(merged.values())
    for index, word in enumerate(words, 1):
        word['id'] = index
    write_json(parser.VOCABULARY_JSON, {'version': '2.2', 'updated_at': datetime.now().isoformat(),
                                       'total': len(words), 'words': words})
    return words


def import_vocabulary(source):
    source = Path(source)
    words = parser.parse_vocabulary_pdf(str(source), auto_save=False)
    destination = Path(parser.PDFS_DIR) / source.name
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != destination.resolve():
        temporary = destination.with_suffix('.importing')
        try:
            shutil.copy2(source, temporary)
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
    return _merge(words)


def sync_vocabulary():
    paths = sorted(path for path in Path(parser.PDFS_DIR).glob('*.pdf') if not re.search('verb', path.name, re.I))
    if not paths:
        raise ValueError('No hay PDF de vocabulario para sincronizar.')
    words = []
    for path in paths:
        words.extend(parser.parse_vocabulary_pdf(str(path), auto_save=False))
    return _merge(words)
