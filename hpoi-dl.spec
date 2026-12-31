# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for building standalone Windows executable dist/hpoi-dl.exe."""

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

datas = (
    collect_data_files("certifi")
    + collect_data_files("playwright")
    + collect_data_files("rapidocr_onnxruntime")
)

hiddenimports = [
    "hpoi_dl.gui",
    "hpoi_dl.pipeline",
    "hpoi_dl.process",
    "hpoi_dl.download",
    "hpoi_dl.parser",
    "hpoi_dl.secrets",
    "hpoi_dl.vision",
    "hpoi_dl.joytoy",
    "hpoi_dl.templates",
    "hpoi_dl.pdd_browser",
    "hpoi_dl.ui",
    "hpoi_dl.ui.theme",
    "hpoi_dl.ui.publish_tab",
    "hpoi_dl.ui.template_tab",
    "hpoi_dl.ui.pdd_tab",
    "hpoi_dl.ui.batch_tab",
    "hpoi_dl.ui.settings_tab",
    "lxml.etree",
    "lxml._elementpath",
    "rapidocr_onnxruntime",
    "onnxruntime",
] + collect_submodules("playwright")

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
