# -*- mode: python ; coding: utf-8 -*-
"""Spécification PyInstaller pour myIA (exécutable Windows autonome)."""

import os

from PyInstaller.utils.hooks import collect_all

# tkinterdnd2 embarque des binaires Tcl/Tk (tkdnd) qu'il faut copier dans l'exe.
datas, binaries, hiddenimports = collect_all("tkinterdnd2")
hiddenimports += [
    "pypdf",
    "openpyxl",
    "docx",
    # Imports différés dans myia.data_stats : à déclarer explicitement.
    "pandas",
    "numpy",
]

icon_path = os.path.join("assets", "myIA.ico")
icon = icon_path if os.path.exists(icon_path) else None

a = Analysis(
    ["main.py"],
    pathex=[os.path.abspath(".")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "unittest", "tests"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="myIA",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon,
)
