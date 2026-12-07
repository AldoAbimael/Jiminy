"""Ejemplos escritos por término; nunca generar frases de relleno por categoría."""
from core.catalog_cache import read_json_cached
from core.answer_utils import normalize_answer
from core.paths import SEED_ROOT, data_directory, is_packaged

EXAMPLES_JSON = (SEED_ROOT if is_packaged() else data_directory()) / 'examples.json'


def example_bank():
    return read_json_cached(EXAMPLES_JSON)


def context_sentence(term, module='vocabulary', translation=''):
    bank = example_bank()
    key = str(term).strip().lower()
    sense = key + '|' + normalize_answer(translation)
    return bank.get('senses', {}).get(sense, bank.get(module, {}).get(key, ''))
