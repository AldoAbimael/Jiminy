"""Medición reproducible, sin dependencias adicionales ni escrituras en el proyecto.

Windows: .venv/Scripts/python.exe -X utf8 -B tests/benchmark_engine.py
Opcionales: --baseline-zip RESPALDO/originales.zip --output TEMPORAL/resultados.json --profile
El ZIP debe ser un respaldo propio y confiable: se ejecuta su módulo exam_engine.
Cada muestra usa la misma selección/semilla y parte de la caché de similitud vacía.
La lectura del catálogo y el perfilado quedan fuera de los tiempos comparados.
"""
import argparse
import cProfile
import hashlib
import io
import json
from pathlib import Path
import pstats
import random
import statistics
import sys
import tempfile
import time
import types
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import exam_engine
from run_isolated import data_hashes, protect_project


def summarize(samples):
    return dict(seconds=samples, median=statistics.median(samples), min=min(samples),
                max=max(samples), mean=statistics.mean(samples), stdev=statistics.stdev(samples))


def measure(module, verbs, count, seed, include_options=None):
    rng = random.Random(seed)
    chosen = rng.sample(verbs, count)
    module._similarity.cache_clear()
    kwargs = {} if include_options is None else {'include_options': include_options}
    start = time.perf_counter()
    questions = module.build_verb_questions(chosen, all_verbs=verbs, rng=rng, **kwargs)
    elapsed = time.perf_counter() - start
    if len(questions) != count * 4:
        raise AssertionError('Cambió la cantidad de preguntas.')
    return elapsed, questions, rng.getstate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-zip', type=Path)
    parser.add_argument('--output', type=Path, help='Archivo fuera del proyecto original.')
    parser.add_argument('--repeats', type=int, default=5)
    parser.add_argument('--counts', type=int, nargs='+', default=[10, 50, 100, 261])
    parser.add_argument('--profile', action='store_true')
    args = parser.parse_args()
    if args.repeats < 3:
        parser.error('Se requieren al menos tres repeticiones.')
    before = data_hashes(ROOT)
    protect_project(ROOT)
    baseline = None
    if args.baseline_zip:
        baseline = types.ModuleType('baseline_exam_engine')
        with ZipFile(args.baseline_zip) as archive:
            source = archive.read('core/exam_engine.py')
        exec(compile(source, 'baseline/exam_engine.py', 'exec'), baseline.__dict__)
    result = {'python': sys.version, 'repeats': args.repeats,
              'seeds': list(range(101, 101 + args.repeats)), 'cache': 'cold', 'rows': []}
    with tempfile.TemporaryDirectory(prefix='EnglishFlow-benchmark-') as directory:
        catalog = Path(directory) / 'verbs.json'
        catalog.write_bytes((ROOT / 'data' / 'verbs.json').read_bytes())
        result['catalog_sha256'] = hashlib.sha256(catalog.read_bytes()).hexdigest()
        verbs = json.loads(catalog.read_text(encoding='utf-8'))['verbs']
        result['candidates'] = len(verbs)
        for count in args.counts:
            if not 1 <= count <= len(verbs):
                parser.error(f'Cantidad fuera de rango: {count}.')
            samples = {'multiple_choice': [], 'writing': []}
            if baseline:
                samples['before'] = []
            for seed in result['seeds']:
                expected = measure(baseline, verbs, count, seed) if baseline else None
                actual = measure(exam_engine, verbs, count, seed, True)
                writing = measure(exam_engine, verbs, count, seed, False)
                samples['multiple_choice'].append(actual[0])
                samples['writing'].append(writing[0])
                if expected:
                    if actual[1:] != expected[1:]:
                        raise AssertionError(f'Cambiaron las opciones, preguntas o aleatorización: {count}, {seed}.')
                    samples['before'].append(expected[0])
                payload = lambda qs: sorted(
                    (json.dumps({k: v for k, v in q.items() if k != 'options'}, sort_keys=True) for q in qs))
                if payload(writing[1]) != payload(actual[1]):
                    raise AssertionError('Cambió el contenido educativo en escritura libre.')
            row = {'verbs': count, 'questions': count * 4,
                   **{key: summarize(values) for key, values in samples.items()}}
            result['rows'].append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
        if args.profile:
            exam_engine._similarity.cache_clear()
            profiler = cProfile.Profile()
            rng = random.Random(101)
            selected = rng.sample(verbs, len(verbs))
            profiler.runcall(exam_engine.build_verb_questions, selected, all_verbs=verbs, rng=rng)
            stream = io.StringIO()
            pstats.Stats(profiler, stream=stream).strip_dirs().sort_stats('cumulative').print_stats(22)
            result['profile_multiple_choice'] = stream.getvalue()
            result['similarity_cache'] = exam_engine._similarity.cache_info()._asdict()
    if data_hashes(ROOT) != before:
        raise RuntimeError('Los datos originales cambiaron durante la medición.')
    result['original_data_unchanged'] = True
    if args.output:
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Comparación finalizada; datos originales intactos.', flush=True)


if __name__ == '__main__':
    main()
