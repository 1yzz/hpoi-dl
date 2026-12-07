# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for building standalone Windows executable dist/hpoi-dl.exe."""

from PyInstaller.utils.hooks import collect_data_files

datas = collect_data_files("certifi")

hiddenimports = [
    "hpoi_dl.gui",
    "hpoi_dl.pipeline",
    "hpoi_dl.process",
    "hpoi_dl.download",
    "hpoi_dl.parser",
    "lxml.etree",
    "lxml._elementpath",
]

excludes = [
    "tkinter",
    "unittest",
    "pydoc",
    "doctest",
    "PySide6.QtDBus",
    "PySide6.QtNetwork",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPrintSupport",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtSql",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtTest",
    "PySide6.QtXml",
]

a = Analysis(
    ["src/hpoi_dl/__main__.py"],
    pathex=["src"],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="hpoi-dl",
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
)
