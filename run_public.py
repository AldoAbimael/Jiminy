"""Abre Jiminy desde fuentes con los catálogos de inicio distribuibles."""

from core import paths
from main import main


if __name__ == "__main__":
    destination = paths.data_directory()
    destination.mkdir(parents=True, exist_ok=True)
    paths.SEED_ROOT = paths.APP_ROOT / "packaging" / "resources"
    for name in ("vocabulary.json", "verbs.json", "examples.json"):
        paths.install_seed(name, destination / name)
    main()
