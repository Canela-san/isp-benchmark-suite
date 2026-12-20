"""Entry point of the desktop app (``ispbench-gui``)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from ispbench import APP_ID, APP_NAME, __version__

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication

    from ispbench.config import Config
    from ispbench.gui.theme import Tokens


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


def choose_tokens(app: QApplication, settings: Config) -> Tokens:
    from PySide6.QtCore import Qt

    from ispbench.gui.theme import DARK, LIGHT

    if settings.theme == "dark":
        return DARK
    if settings.theme == "light":
        return LIGHT
    return DARK if app.styleHints().colorScheme() == Qt.ColorScheme.Dark else LIGHT


def first_settings() -> Config:
    """The saved choices; the first time, the system's language."""
    from ispbench import config as config_module
    from ispbench.i18n import system_language

    if config_module.config_path().exists():
        return config_module.load()
    return config_module.Config(language=system_language())


def main(argv: list[str] | None = None) -> int:
    _ensure_streams()
    args_list = sys.argv[1:] if argv is None else argv
    args = _parse(args_list)
    if args.version:
        sys.stdout.write(f"{APP_NAME} {__version__}\n")
        return 0

    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    from ispbench import i18n, paths
    from ispbench.gui import fonts, icons
    from ispbench.gui.context import AppContext
    from ispbench.gui.main_window import MainWindow
    from ispbench.gui.measure import cli_command
    from ispbench.gui.single_instance import InstanceGuard
    from ispbench.gui.theme import palette, stylesheet

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication([sys.argv[0], *args_list])
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    # The Wayland app_id and the name of the .desktop file: the right icon in the task bar.
    app.setDesktopFileName(APP_ID)

    # One window per person: opening the app again brings the open one to the front (6.9).
    guard: InstanceGuard | None = None
    if not args.exit_on_open:
        guard = InstanceGuard()
        if guard.another_is_running():
            return 0
        try:
            guard.listen()
        except OSError:
            guard = None  # no single window, but the app still opens

    family = fonts.load()
    if family:
        font = app.font()
        font.setFamily(family)
        app.setFont(font)
    icon = icons.app_icon()
    app.setWindowIcon(icon)
    app.setStyle("Fusion")

    settings = first_settings()
    i18n.set_language(settings.language)
    tokens = choose_tokens(app, settings)
    app.setPalette(palette(tokens))
    app.setStyleSheet(stylesheet(tokens))
    ctx = AppContext(tokens, settings, paths.database_path())
    state: dict[str, MainWindow] = {}

    def build(geometry: bytes | None = None) -> MainWindow:
        window = MainWindow(ctx)
        window.rebuild_requested.connect(rebuild)
        if geometry:
            window.restoreGeometry(geometry)
        else:
            window.resize(1240, 820)
        window.show()
        state["window"] = window
        return window

    def rebuild(reason: str) -> None:
        old = state["window"]
        if old.measuring.running:
            from ispbench.gui import dialogs

            dialogs.inform(
                old,
                i18n.tr("A mudança fica para depois"),
                i18n.tr("Ela aparece quando a medição em andamento terminar."),
            )
            return
        i18n.set_language(ctx.config.language)
        ctx.tokens = choose_tokens(app, ctx.config)
        app.setPalette(palette(ctx.tokens))
        app.setStyleSheet(stylesheet(ctx.tokens))
        geometry = bytes(old.saveGeometry().data())
        wizard_step = old.wizard.step if old.wizard is not None else None
        old.hide()
        old.deleteLater()
        window = build(geometry)
        if reason == "wizard-language" and wizard_step is not None:
            window.show_wizard(wizard_step)
        elif reason in ("language", "theme"):
            window.show_screen("settings")

    window = build()

    def bring_to_front() -> None:
        current = state["window"]
        current.setWindowState(
            (current.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive
        )
        current.show()
        current.raise_()
        current.activateWindow()

    if guard is not None:
        guard.activate.connect(bring_to_front)
        app.aboutToQuit.connect(guard.close)

    if args.exit_on_open:
        result = {"code": 1}

        def painted() -> None:
            # grab() renders the window: a broken Qt setup fails here, not on a user's screen.
            # A null icon means the SVG plugin did not make it into the package; no family, the
            # font files; Portuguese where English was asked, the translations.
            # The window measures through the command line beside it in the package.
            with i18n.using("en"):
                translated = i18n.tr("Início") == "Home"
            ok = (
                not window.grab().isNull()
                and not icon.pixmap(64, 64).isNull()
                and not icons.pixmap("house", "#000000", 24).isNull()
                and family is not None
                and translated
                and Path(cli_command()[0]).is_file()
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
