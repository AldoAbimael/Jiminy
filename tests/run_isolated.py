"""Ejecuta pruebas en una copia temporal, sin escribir en el proyecto original.

Uso: .venv/Scripts/python.exe -B tests/run_isolated.py [--gui]
Los ZIP de Tcl/Tk ya instalados se usan temporalmente si falta init.tcl.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile


def protect_project(root):
    """Impide escrituras Python accidentales en la carpeta real del proyecto."""
    root = root.resolve()

    def inside(value):
        return (isinstance(value, (str, bytes, os.PathLike))
                and Path(os.fsdecode(value)).resolve().is_relative_to(root))

    def audit(event, args):
        if event == 'open' and inside(args[0]):
            mode, flags = args[1:3]
            if ((isinstance(mode, str) and any(c in mode for c in 'wax+'))
                    or flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)):
                raise PermissionError('Las pruebas no pueden escribir en el proyecto original.')
        if event in ('os.remove', 'os.rmdir', 'os.mkdir', 'os.chmod', 'os.utime') and inside(args[0]):
            raise PermissionError('Las pruebas no pueden modificar el proyecto original.')
        if event == 'os.rename' and any(inside(path) for path in args[:2]):
            raise PermissionError('Las pruebas no pueden reemplazar archivos del proyecto original.')

    sys.addaudithook(audit)


def data_hashes(root):
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (root / 'data').rglob('*') if path.is_file()}


def test_environment(folder, native_tcl):
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    if native_tcl:
        return environment
    probe = [sys.executable, '-B', '-c',
             "import tkinter; print(tkinter.Tcl().call('info', 'patchlevel'))"]
    result = subprocess.run(probe, env=environment, capture_output=True, text=True)
    if result.returncode == 0:
        print(f'Tcl disponible: {result.stdout.strip()}', flush=True)
        return environment
    if sys.platform != 'win32' or 'init.tcl' not in result.stderr:
        print('Tcl no disponible; las pruebas informarán los errores correspondientes.', flush=True)
        return environment
    if environment.get('TCL_LIBRARY') or environment.get('TK_LIBRARY'):
        print('No se sustituyen rutas TCL_LIBRARY/TK_LIBRARY definidas por el usuario.', flush=True)
        return environment

    import tkinter
    library_root = Path(sys.base_prefix) / 'tcl'
    archives = [(variable, directory, list(library_root.glob(pattern)))
                for variable, directory, pattern in (
                    ('TCL_LIBRARY', 'tcl_library', f'libtcl{tkinter.TclVersion}.*.zip'),
                    ('TK_LIBRARY', 'tk_library', f'libtk{tkinter.TkVersion}.*.zip'))]
    if any(len(paths) != 1 for _, _, paths in archives):
        print('No se encontró una pareja inequívoca de ZIP Tcl/Tk instalados.', flush=True)
        return environment
    destination = (folder / 'tcl_runtime').resolve()
    for variable, directory, paths in archives:
        with ZipFile(paths[0]) as archive:
            if any(not (destination / name).resolve().is_relative_to(destination)
                   for name in archive.namelist()):
                raise ValueError('Ruta no válida dentro del ZIP Tcl/Tk.')
            archive.extractall(destination)
        environment[variable] = str(destination / directory)
    print('Tcl/Tk: copia temporal de los ZIP instalados; sin modificar la instalación.', flush=True)
    return environment


def run_suite(root, pattern, gui):
    sys.path[:0] = [str(root), str(root / 'tests')]
    # Identidad, preferencias y progreso nuevos; nunca se copian los del usuario.
    from core.config_store import load_config
    from core.difficult_store import load_vault
    from core.profile_store import load_profile
    load_config()
    load_vault()
    load_profile()
    suite = unittest.TestSuite()
    for path in sorted((root / 'tests').glob(pattern)):
        if not path.stem.startswith('test_gui_') or gui:
            suite.addTests(unittest.defaultTestLoader.loadTestsFromName(path.stem))
    print(f'Intérprete: {sys.executable}', flush=True)
    print(f'Pruebas seleccionadas: {suite.countTestCases()}; GUI: {gui}', flush=True)
    if suite.countTestCases() == 0:
        print('No se encontraron pruebas.', file=sys.stderr)
        return 2
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print(f'RESULTADO: ejecutadas={result.testsRun}, fallos={len(result.failures)}, '
          f'errores={len(result.errors)}, omisiones={len(result.skipped)}', flush=True)
    return 0 if result.wasSuccessful() else 1


def run_demo(root):
    """Demostración real con catálogos copiados y un perfil temporal nuevo."""
    sys.path.insert(0, str(root))
    from core.identity import APP_NAME
    from core.profile_store import update_profile
    from gui.app import ModernEnglishApp
    update_profile(name='Perfil de demostración')
    print(f'DEMO AISLADA: {root}\nLos resultados temporales se descartan al cerrar.', flush=True)
    app = ModernEnglishApp()
    app.title(f'{APP_NAME} · DEMO AISLADA')
    app.mainloop()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gui', action='store_true', help='Incluir pruebas que abren ventanas Tk.')
    parser.add_argument('--pattern', default='test_*.py', help='Patrón de archivos de pruebas.')
    parser.add_argument('--native-tcl', action='store_true', help='No preparar bibliotecas Tcl/Tk temporales.')
    parser.add_argument('--demo', action='store_true', help='Abrir una demostración con perfil temporal, sin ejecutar pruebas.')
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.worker:
        protect_project(Path(os.environ['ENGLISHFLOW_READONLY_ROOT']))
        if args.demo:
            return run_demo(root)
        return run_suite(root, args.pattern, args.gui)

    before = data_hashes(root)
    protect_project(root)
    with tempfile.TemporaryDirectory(prefix='EnglishFlow-tests-') as directory:
        folder = Path(directory)
        isolated = folder / 'project'
        for name in ('core', 'gui', 'tests'):
            shutil.copytree(root / name, isolated / name,
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        shutil.copy2(root / 'main.py', isolated / 'main.py')
        (isolated / 'data').mkdir()
        for name in ('vocabulary.json', 'verbs.json', 'examples.json'):
            shutil.copy2(root / 'packaging' / 'resources' / name, isolated / 'data' / name)
        environment = test_environment(folder, args.native_tcl)
        environment['ENGLISHFLOW_READONLY_ROOT'] = str(root)
        command = [sys.executable, '-X', 'utf8', '-B', str(isolated / 'tests' / 'run_isolated.py'),
                   '--worker', '--pattern', args.pattern]
        if args.gui:
            command.append('--gui')
        if args.demo:
            command.append('--demo')
        result = subprocess.run(command, cwd=isolated, env=environment)
    if data_hashes(root) != before:
        raise RuntimeError('Los datos originales cambiaron durante las pruebas.')
    print('Datos originales intactos: SHA-256 verificado.', flush=True)
    return result.returncode


if __name__ == '__main__':
    raise SystemExit(main())
