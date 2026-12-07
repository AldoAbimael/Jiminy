# Jiminy — Sistema interactivo de aprendizaje del inglés

![Logotipo oficial de Jiminy](core/resources/branding/jiminy-256.png)

Jiminy es una aplicación de escritorio de Proyect T para estudiar inglés, practicar y decidir qué repasar. Integra vocabulario, verbos, Gramática interactiva y seguimiento adaptativo. La publicación del repositorio y de la descarga portable está pendiente.

- **Vocabulario y verbos.** Consulta muestrarios, busca por término o significado y practica mediante escritura libre u opción múltiple. La edición distribuible trae 12 entradas de vocabulario y 12 verbos originales, seis regulares y seis irregulares. Puedes incorporar tus propios PDF compatibles.
- **Gramática.** Seis temas, nueve lecciones, **118 páginas, 106 ejemplos bilingües, 28 conceptos y 120 ejercicios**. Incluye un libro interactivo, prácticas con ayudas opcionales y evaluaciones.
- **Mi aprendizaje.** Muestra el progreso, recomienda repasos y permite recuperar errores. La repetición espaciada prioriza unidades vencidas. Las respuestas con ayudas se distinguen de los aciertos independientes.
- **Pronunciación y progreso.** El portable usa una voz inglesa de System.Speech. Puedes exportar el progreso desde Configuración y restaurar exportaciones anteriores de EnglishFlow.

![Inicio de Jiminy con un perfil ficticio](docs/inicio.png)

## Arquitectura

```mermaid
flowchart LR
    GUI[Interfaz CustomTkinter] --> Core[Motor de ejercicios y repetición espaciada]
    JSON[Recursos educativos JSON] --> Core
    Core --> Queue[Cola de respuestas]
    Queue --> SQLite[(Aprendizaje en SQLite)]
    Queue --> Vault[Bóveda de errores JSON]
    GUI --> Profile[Perfil y preferencias]
```

Python 3.14.7 x64, Tcl/Tk 9.0.4, CustomTkinter 6.0.0, SQLite, Pillow y pypdf. Empaquetado onedir mediante PyInstaller 6.22.3. [Arquitectura y compilación](docs/TECNICA.md)

## Ejecutar desde fuentes en Windows

```powershell
py -3.14 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements-demo.txt
& .\.venv\Scripts\python.exe -X utf8 -B run_public.py
```

Usa CPython 3.14.7 de 64 bits para reproducir el entorno validado. Si esa instalación de Tcl/Tk requiere extraer las bibliotecas de sus ZIP, `tests/run_isolated.py --demo` prepara una demostración temporal. La ejecución desde fuentes guarda en `data/`.

## Portable para Windows

Cuando se autorice la descarga, extrae el ZIP completo y abre `Jiminy.exe`. Conserva `_internal` junto al ejecutable. El portable mantiene `%LOCALAPPDATA%\EnglishFlow` para conservar el progreso y los catálogos existentes. [Manual](docs/MANUAL.md) · [Notas de la candidata 7C](docs/NOTAS_LANZAMIENTO.md)

## Pruebas y limitaciones

```powershell
& .\.venv\Scripts\python.exe -X utf8 -B tests/run_isolated.py
```

La suite completa de 7C aprobó 366 pruebas en su entorno original. En la copia limpia aprobaron 263 pruebas sin interfaz y ocho pruebas gráficas de Gramática. Se omitió un caso que requiere dos PDF de origen excluidos. El binario de 7C se comprobó en el equipo Windows 11 x64 de desarrollo. Quedan pendientes la prueba en otro Windows sin Python, la audibilidad en el equipo de exposición, el DPI físico entre monitores y la evidencia de barra de tareas y selector. Se mantienen los artefactos de repintado transitorio y el ejecutable carece de firma.

El logotipo oficial fue generado mediante ChatGPT por iniciativa del usuario. Su incorporación al repositorio está autorizada por el usuario, sujeta a los derechos de terceros aplicables.

## Referencias y asistencia

Los materiales de Gramática se apoyan en [British Council LearnEnglish](https://learnenglish.britishcouncil.org/free-resources/grammar/a1-a2) y [Cambridge Grammar](https://dictionary.cambridge.org/grammar/british-grammar/). ChatGPT y Codex asistieron en la revisión, implementación, pruebas y documentación. Los informes distinguen los resultados ejecutados de las limitaciones pendientes. Los avisos de terceros se conservan en [packaging/notices](packaging/notices).
