"""Separa los recursos de la aplicación de los datos modificables."""

import os
from pathlib import Path
import shutil
import sys
import tempfile


APP_ROOT = Path(__file__).resolve().parents[1]
SEED_ROOT = APP_ROOT / "englishflow_seed"


def is_packaged():
    return bool(getattr(sys, "frozen", False))


def data_directory():
    if is_packaged():
        local = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        # 7C conserva la carpeta histórica para reutilizar el perfil sin migrarlo.
        return Path(local) / "EnglishFlow"
    return APP_ROOT / "data"


def install_seed(name, destination):
    """Publica una copia completa únicamente si no existe el catálogo de usuario."""
    target = Path(destination)
    if target.exists():
        return
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            with (SEED_ROOT / name).open("rb") as source:
                shutil.copyfileobj(source, stream)
            stream.close()
            # En Windows, rename falla si otro arranque creó ya el destino.
            temporary.rename(target)
        except FileExistsError:
            pass
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)
