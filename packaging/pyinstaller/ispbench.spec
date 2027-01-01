# PyInstaller recipe: one folder (dist/ispbench) with two executables sharing the same Python,
# Qt and libraries. Built by packaging/build.sh; the .deb and the MSIX are made from this folder.
# ruff: noqa
import sys
import tempfile
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).resolve().parents[1]
sys.path[:0] = [str(ROOT / "packaging"), str(ROOT / "packaging" / "pyinstaller")]
import icons  # noqa: E402
import trim  # noqa: E402

WINDOWS = sys.platform == "win32"
ICON = str(icons.write_ico(Path(tempfile.mkdtemp()) / "ispbench.ico")) if WINDOWS else None

a = Analysis(
    [str(ROOT / "packaging" / "pyinstaller" / "entry.py")],
    pathex=[str(ROOT / "src")],
    # The SQL migrations and the icon travel as data files of the package.
    datas=collect_data_files("ispbench"),
    # tzdata: zoneinfo imports it by name, and PyInstaller only adds it on Windows.
    hiddenimports=["ispbench.cli", "ispbench.gui.app", "PySide6.QtSvg", "tzdata"],
    excludes=[
        "tkinter",
        "unittest",
        "pydoc_data",
        # Qt modules the app does not use (smaller package, docs/plano/10-riscos-e-decisoes.md R10).
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtQuickWidgets",
        "PySide6.QtSql",
        "PySide6.QtTest",
        "PySide6.QtDesigner",
        "PySide6.QtHelp",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
        "PySide6.QtOpenGLWidgets",
    ],
    noarchive=False,
)
# What the hooks collect and the app does not use (trim.py), checked against what stays; on
# Linux, the libraries that must come from the system, and what only they needed.
a.binaries, removed_binaries = trim.split(a.binaries)
a.datas, _ = trim.split(a.datas)
trim.check_dependencies(a.binaries, removed_binaries)
a.binaries, _ = trim.system_provided(a.binaries)
a.binaries = trim.without_orphans(a.binaries)
pyz = PYZ(a.pure)

# The hook of Qt loads it at every start, 150 ms that the terminal does not need: the command that
# draws charts loads it by itself, and the wheel of PySide6 already knows where its files are.
without_qt = [script for script in a.scripts if script[0] != "pyi_rth_pyside6"]
assert len(without_qt) == len(a.scripts) - 1, "the hook of Qt has another name now"

cli = EXE(
    pyz,
    without_qt,
    [],
    exclude_binaries=True,
    name="ispbench",
    console=True,
    icon=ICON,
    upx=False,
)
gui = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ispbench-gui",
    console=False,
    icon=ICON,
    upx=False,
)
COLLECT(cli, gui, a.binaries, a.datas, name="ispbench", upx=False)
