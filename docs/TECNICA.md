# Arquitectura y compilación

`run_public.py` prepara las semillas de ejecución desde fuentes y arranca `main.py`. `gui/` organiza las vistas, y `core/` contiene los correctores, catálogos, política de repaso, perfil y adaptadores. `AnswerQueue` registra las respuestas y finaliza las entregas de la bóveda. La base adaptativa guarda los intentos y sus estados. La distribución portable lee los recursos internos y escribe en la carpeta histórica de usuario para conservar la compatibilidad.

Desde la raíz de la copia, con CPython 3.14.7 de 64 bits en Windows:

```powershell
py -3.14 -m venv .venv-build
& .\.venv-build\Scripts\python.exe -m pip install -r packaging/requirements-build.txt
& .\.venv-build\Scripts\python.exe -X utf8 -B packaging/build_windows.py --output salida-7c
```

El script prepara una copia temporal con los JSON de Gramática, las tres semillas de `packaging/resources/`, los módulos y los recursos de marca oficiales. Si el intérprete trae Tcl/Tk en ZIP, extrae esas bibliotecas en el temporal de compilación. PyInstaller usa [Jiminy.spec](../packaging/Jiminy.spec) y genera `salida-7c/dist/Jiminy/`. La compilación admite únicamente las semillas públicas. El PNG de 128 píxeles y el ICO coinciden por SHA-256 con los recursos del portable de 7C.

El ejecutor de pruebas copia únicamente los catálogos de muestra al temporal. Las pruebas de volumen agregan filas verbales ficticias. Las pruebas del material privado de origen requieren esos archivos y quedan identificadas en el resultado como omitidas. Esta preparación conserva los avisos y no asigna una licencia nueva al proyecto.
