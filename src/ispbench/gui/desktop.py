"""What the app needs from the desktop around it: its light or dark choice, its file windows, its
language, and opening folders and links in other programs."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication

PLATFORM_THEME = "QT_QPA_PLATFORMTHEME"
BUILT_IN_THEMES = ("kde", "gnome", "generic")
LIBRARY_PATH = "LD_LIBRARY_PATH"


def _available(names: str) -> bool:
    """Whether one of the integrations asked for (``qt6ct:gtk3``) exists for this Qt."""
    folder = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath), "platformthemes")
    return any(
        name in BUILT_IN_THEMES or (folder / f"libq{name}.so").is_file()
        for name in names.split(":")
        if name
    )


def use_the_portal(platform: str = sys.platform) -> None:
    """Ask the desktop through its portal, before Qt starts.

    Qt only knows a few desktops by name. On the others (COSMIC, for one) it cannot tell light
    from dark, and shows its own file window instead of the system's. The portal is the standard
    way to ask, and every current desktop answers. KDE keeps its own integration, and so does
    whoever chose one that this Qt has: ``qt5ct``, common in the environment of whole sessions,
    is not in the package, and asking for it leaves Qt knowing nothing again."""
    if platform != "linux" or _available(os.environ.get(PLATFORM_THEME, "")):
        return
    if "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":"):
        return
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    if os.environ.get("DBUS_SESSION_BUS_ADDRESS") or (runtime and Path(runtime, "bus").exists()):
        os.environ[PLATFORM_THEME] = "xdgdesktopportal"


def use_own_loop(platform: str = sys.platform) -> None:
    """The event loop of Qt itself, before Qt starts, and not the one of GLib.

    The loop of GLib draws and answers the clicks between the signals ``aboutToBlock`` and
    ``awake``, which is when ``screen_first`` takes the window for idle: the heavy calculations ran
    exactly while the window had something to do, and it stopped for a tenth of a second at a time.
    Nothing here needs GLib's."""
    if platform == "linux":
        os.environ.setdefault("QT_NO_GLIB", "1")


_translator: list[QTranslator] = []


def translate_qt(app: QApplication, language: str) -> bool:
    """Qt's own texts (copy and paste menus, its file window) in the app's language."""
    QLocale.setDefault(QLocale(language))  # the decimal comma of the number fields
    while _translator:
        app.removeTranslator(_translator.pop())
    if language == "en":
        return True
    translator = QTranslator(app)
    folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if not translator.load(f"qtbase_{language}", folder):
        return False
    app.installTranslator(translator)
    _translator.append(translator)
    return True


@contextmanager
def _system_libraries() -> Iterator[None]:
    """The packaged app points the loader at its own libraries. A program started from here (the
    file manager, the browser) must get the system's, or it may not even open."""
    bundled = os.environ.get(LIBRARY_PATH)
    if not getattr(sys, "frozen", False) or bundled is None:
        yield
        return
    original = os.environ.get(f"{LIBRARY_PATH}_ORIG")
    if original:
        os.environ[LIBRARY_PATH] = original
    else:
        del os.environ[LIBRARY_PATH]
    try:
        yield
    finally:
        os.environ[LIBRARY_PATH] = bundled


def open_url(address: str) -> bool:
    with _system_libraries():
        return QDesktopServices.openUrl(QUrl(address))


def open_path(path: Path) -> bool:
    """A folder in the file manager, a report in the browser."""
    with _system_libraries():
        return QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
