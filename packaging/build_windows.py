"""Construye Jiminy onedir con una copia de fuentes y recursos permitidos."""

import argparse
from importlib.metadata import distribution
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "packaging"
GRAMMAR = Path("core/resources/grammar")
BRANDING = Path("core/resources/branding")
SEEDS = ("vocabulary.json", "verbs.json", "examples.json")
LICENCES = ("CustomTkinter", "darkdetect", "packaging", "Pillow", "pypdf",
            "PyInstaller", "pyinstaller-hooks-contrib")


def stage_sources(target, diagnostic, seeds):
    for directory in ("core", "gui"):
        for source in (ROOT / directory).rglob("*.py"):
            relative = source.relative_to(ROOT)
            dest = target / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)
    (target / GRAMMAR).mkdir(parents=True)
    for name in ("catalog-v1.json", "presentation-v1.json"):
        shutil.copy2(ROOT / GRAMMAR / name, target / GRAMMAR / name)
    (target / BRANDING).mkdir(parents=True)
    for name in ("jiminy-128.png", "jiminy-icon.ico"):
        shutil.copy2(ROOT / BRANDING / name, target / BRANDING / name)
    (target / "englishflow_seed").mkdir()
    for name in SEEDS:
        shutil.copy2(seeds / name, target / "englishflow_seed" / name)
    for source in (ROOT / "main.py", HERE / "Jiminy.spec", HERE / "jiminy-version.txt"):
        shutil.copy2(source, target / source.name)
    if diagnostic:
        shutil.copy2(HERE / "diagnostic_entry.py", target / "diagnostic_entry.py")
        shutil.copy2(ROOT / "tests/fixtures/learning_schema_v1.sql", target / "learning_schema_v1.sql")


def prepare_tcl(folder, env):
    """Da acceso a las bibliotecas instaladas como ZIP en Python 3.14."""
    import tkinter

    library = Path(sys.base_prefix) / "tcl"
    for name, version in (("tcl", tkinter.TclVersion), ("tk", tkinter.TkVersion)):
        archives = list(library.glob(f"lib{name}{version}.*.zip"))
        if not archives:
            continue
        if len(archives) != 1:
            raise RuntimeError(f"Biblioteca instalada ambigua: {archives}")
        with ZipFile(archives[0]) as archive:
            if any(not (folder / entry).resolve().is_relative_to(folder) for entry in archive.namelist()):
                raise ValueError("Ruta inesperada en un ZIP de Tcl/Tk")
            archive.extractall(folder)
        env[f"{name.upper()}_LIBRARY"] = str(folder / f"{name}_library")


def notices(bundle):
    directory = bundle / "Avisos"
    shutil.copytree(HERE / "notices", directory)
    shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", directory / "Python.txt")
    for name in LICENCES:
        package = distribution(name)
        for member in package.files or ():
            if (member.parts[0].endswith(".dist-info") and any(
                    part.lower().startswith(("license", "copying", "notice", "copyright"))
                    for part in member.parts[1:])):
                if package.locate_file(member).is_file():
                    dest = directory.joinpath(name, *member.parts[1:])
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(package.locate_file(member), dest)
    for resource in ("_tcl_data", "_tk_data"):
        origin = bundle / "_internal" / resource / "license.terms"
        if origin.is_file():
            shutil.copy2(origin, directory / f"{resource}.terms")
        else:
            raise FileNotFoundError(origin)
    shutil.copy2(HERE / "LEEME.txt", bundle / "LEEME.txt")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Carpeta nueva para esta compilación")
    parser.add_argument("--diagnostic", action="store_true", help="Consola y recorrido de diagnóstico")
    args = parser.parse_args()
    if sys.platform != "win32" or sys.prefix == sys.base_prefix:
        parser.error("Ejecuta el script con un entorno virtual de Windows.")
    if sys.version_info[:3] != (3, 14, 7) or sysconfig.get_platform() != "win-amd64":
        parser.error("Esta configuración requiere CPython 3.14.7 para Windows x64.")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, JIMINY_BUILD_MODE="diagnostic" if args.diagnostic else "release")
    with tempfile.TemporaryDirectory(prefix="jiminy-build-") as folder:
        staging = Path(folder).resolve()
        source = staging / "src"
        stage_sources(source, args.diagnostic, HERE / "resources")
        prepare_tcl(staging / "tk", env)
        subprocess.run(
            [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
             "--distpath", str(output / "dist"), "--workpath", str(output / "work"),
             "Jiminy.spec"], cwd=source, env=env, check=True,
        )
    notices(output / "dist" / "Jiminy")


if __name__ == "__main__":
    main()
