"""Entry point of the desktop app (``ispbench-gui``)."""

from __future__ import annotations

import argparse
import os
import sys
from importlib import resources
from pathlib import Path

from ispbench import APP_ID, APP_NAME, __version__


def _ensure_streams() -> None:
    # A windowed Windows executable has no stdout/stderr unless someone redirects them.
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, Path(os.devnull).open("w", encoding="utf-8"))  # noqa: SIM115


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="ispbench-gui", description=f"{APP_NAME}: o aplicativo.")
    parser.add_argument("--version", action="store_true", help="mostra a versão e sai")
    # Used by the packaging tests: open, paint the first frame, close with 0.
    parser.add_argument("--exit-on-open", action="store_true", help=argparse.SUPPRESS)
    known, _ = parser.parse_known_args(argv)  # the rest is for Qt (-platform, -style...)
    return known


def main(argv: list[str] | None = None) -> int:
    _ensure_streams()
    args_list = sys.argv[1:] if argv is None else argv
    args = _parse(args_list)
    if args.version:
        sys.stdout.write(f"{APP_NAME} {__version__}\n")
        return 0

    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QGuiApplication, QIcon
    from PySide6.QtWidgets import QApplication

    from ispbench.gui import fonts
    from ispbench.gui.main_window import MainWindow
    from ispbench.gui.theme import DARK, LIGHT, stylesheet

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication([sys.argv[0], *args_list])
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    # The Wayland app_id and the name of the .desktop file: the right icon in the task bar.
    app.setDesktopFileName(APP_ID)

    family = fonts.load()
    if family:
        font = app.font()
        font.setFamily(family)
        app.setFont(font)

    icon_path = resources.files("ispbench.gui") / "resources" / "icon.svg"
    icon = QIcon(str(icon_path))
    app.setWindowIcon(icon)
    dark = app.styleHints().colorScheme() == Qt.ColorScheme.Dark
    tokens = DARK if dark else LIGHT
    app.setStyle("Fusion")
    app.setStyleSheet(stylesheet(tokens))

    window = MainWindow(tokens, icon)
    window.resize(860, 760)
    window.show()

    if args.exit_on_open:
        result = {"code": 1}

        def painted() -> None:
            # grab() renders the window: a broken Qt setup fails here, not on a user's screen.
            # A null icon means the SVG plugin did not make it into the package; no family, the
            # font files.
            ok = (
                not window.grab().isNull()
                and not icon.pixmap(64, 64).isNull()
                and family is not None
            )
            result["code"] = 0 if ok else 1
            app.quit()

        QTimer.singleShot(0, painted)
        app.exec()
        sys.stdout.write(
            "janela aberta e fechada\n" if result["code"] == 0 else "falha ao pintar\n"
        )
        return result["code"]
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
