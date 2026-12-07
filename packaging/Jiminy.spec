# -*- mode: python ; coding: utf-8 -*-

import os
from pathlib import Path

root = Path(SPECPATH)
diagnostic = os.environ["JIMINY_BUILD_MODE"] == "diagnostic"
branding = root / "core" / "resources" / "branding"
educational = [
    (str(root / "core" / "resources" / "grammar" / name), "core/resources/grammar")
    for name in ("catalog-v1.json", "presentation-v1.json")
]
seeds = [
    (str(root / "englishflow_seed" / name), "englishflow_seed")
    for name in ("vocabulary.json", "verbs.json", "examples.json")
]
diagnostic_data = [(str(root / "learning_schema_v1.sql"), ".")] if diagnostic else []

analysis = Analysis(
    [str(root / ("diagnostic_entry.py" if diagnostic else "main.py"))],
    pathex=[str(root)],
    datas=educational + seeds + diagnostic_data + [
        (str(branding / name), "core/resources/branding")
        for name in ("jiminy-128.png", "jiminy-icon.ico")
    ],
    excludes=["pyttsx3"],
)
analysis.datas = [entry for entry in analysis.datas if Path(entry[0]).name != ".DS_Store"]
pyz = PYZ(analysis.pure)
exe = EXE(pyz, analysis.scripts, [], exclude_binaries=True, name="Jiminy",
          console=diagnostic, icon=str(branding / "jiminy-icon.ico"),
          version=str(root / "jiminy-version.txt"), upx=False)
coll = COLLECT(exe, analysis.binaries, analysis.datas, name="Jiminy", upx=False)
