"""Entry point of the desktop app (``ispbench-gui``)."""

from __future__ import annotations

import argparse
import contextlib
import os
import sqlite3
import sys
import threading
from functools import partial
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


PRELOAD_MS = 1500
"""After the window opens, when the analysis reads the runs: it then opens at once."""


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="ispbench-gui", description=f"{APP_NAME}: o aplicativo.")
    parser.add_argument("--version", action="store_true", help="mostra a versão e sai")
    # Used by the packaging tests: open, paint the first frame, close with 0.
    parser.add_argument("--exit-on-open", action="store_true", help=argparse.SUPPRESS)
    known, _ = parser.parse_known_args(argv)  # the rest is for Qt (-platform, -style...)
    return known


def choose_tokens(app: QApplication, settings: Config) -> Tokens:
    from ispbench.gui.theme import DARK, LIGHT, system_is_dark

    if settings.theme == "dark":
        return DARK
    if settings.theme == "light":
        return LIGHT
    return DARK if system_is_dark(app) else LIGHT


def first_settings() -> Config:
    """The saved choices; the first time, the system's language."""
    from ispbench import config as config_module
    from ispbench.i18n import system_language

    if config_module.config_path().exists():
        return config_module.load()
    return config_module.Config(language=system_language())


def check_schedules(db_path: Path) -> None:
    """Put back the timers of the campaigns that lost theirs (a new computer, a reinstalled
    system), and drop the ones that ended. Away from the window: asking the Task Scheduler of
    Windows takes a second or two."""
    from ispbench.campaigns import service
    from ispbench.campaigns.schedule import SchedulerError, system_scheduler
    from ispbench.storage import Database
    from ispbench.watch import service as watching
    from ispbench.watch.autostart import system_autostart

    def work() -> None:
        with contextlib.suppress(SchedulerError, OSError):
            # Closed by an update on Windows, or fallen too many times: up again.
            if watching.current() is None and (found := system_autostart()).installed():
                found.start()
        with (
            contextlib.suppress(SchedulerError, sqlite3.Error, OSError),
            Database.open(db_path) as db,
        ):
            if db.campaigns.list():
                service.sync(db, system_scheduler(), db_path=db_path)

    threading.Thread(target=work, name="ispbench-schedules", daemon=True).start()


def main(argv: list[str] | None = None) -> int:
    _ensure_streams()
    args_list = sys.argv[1:] if argv is None else argv
    if args_list[:1] in (["--run"], ["--watch"]):
        # The Task Scheduler of Windows: this program has no console window to flash on screen.
        from ispbench.cli import main as cli

        return cli([args_list[0].removeprefix("--"), *args_list[1:]])
    args = _parse(args_list)
    if args.version:
        sys.stdout.write(f"{APP_NAME} {__version__}\n")
        return 0

    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    from ispbench import i18n, paths
    from ispbench.gui import desktop, dialogs, fonts, icons, plots, screen_first, theme
    from ispbench.gui.context import AppContext
    from ispbench.gui.main_window import MainWindow
    from ispbench.gui.single_instance import InstanceGuard
    from ispbench.launch import cli_command

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    desktop.use_the_portal()
    app = QApplication([sys.argv[0], *args_list])
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    screen_first.start(app)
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

    hints = app.styleHints()  # both are kept: what they lead to goes away with them
    access = hints.accessibility()

    def still() -> None:
        """Whoever asked the system for less movement gets it here too."""
        plots.set_motion(access.motionPreference() is not Qt.MotionPreference.ReducedMotion)

    still()
    access.motionPreferenceChanged.connect(lambda _: still())
    settings = first_settings()
    i18n.set_language(settings.language)
    translated_qt = desktop.translate_qt(app, settings.language)
    ctx = AppContext(choose_tokens(app, settings), settings, paths.database_path())
    theme.apply(app, ctx.tokens, follow_system=settings.theme == "system")
    state: dict[str, MainWindow] = {}
    waiting: list[str] = []

    def build(geometry: bytes | None = None) -> MainWindow:
        window = MainWindow(ctx)
        window.rebuild_requested.connect(rebuild)
        window.measurement_over.connect(apply_waiting)
        if geometry:
            window.restoreGeometry(geometry)
        else:
            room = app.primaryScreen().availableGeometry()
            window.resize(min(1240, room.width() - 40), min(820, room.height() - 60))
        window.show()
        if not args.exit_on_open:
            QTimer.singleShot(PRELOAD_MS, window, window.compare.preload)
        state["window"] = window
        return window

    def rebuild(reason: str) -> None:
        """The colors and texts are part of every widget: a new language or theme is a new
        window, opened where the old one was."""
        nonlocal ctx
        old = state["window"]
        if ctx.measuring():
            waiting[:] = [reason]
            if reason != "system":
                dialogs.inform(
                    old,
                    i18n.tr("A mudança fica para depois"),
                    i18n.tr("Ela aparece quando a medição em andamento terminar."),
                )
            return
        i18n.set_language(ctx.config.language)
        desktop.translate_qt(app, ctx.config.language)
        ctx.tokens = choose_tokens(app, ctx.config)
        geometry = bytes(old.saveGeometry().data())
        other: AppContext | None = None
        if reason in ("example", "mine"):
            app.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                other = (
                    AppContext.of_example(ctx.tokens, ctx.config)
                    if reason == "example"
                    else AppContext.create(ctx.tokens)
                )
            except OSError as exc:
                dialogs.inform(old, i18n.tr("Não deu para abrir"), str(exc), error=True)
                return
            finally:
                app.restoreOverrideCursor()
        old.shut_down()
        old.hide()
        theme.apply(app, ctx.tokens, follow_system=ctx.config.theme == "system")
        if other is None:
            build(geometry).take_over(old)
        else:
            before, ctx = ctx, other
            build(geometry)
            before.close()
        old.deleteLater()

    def apply_waiting() -> None:
        if waiting:
            rebuild(waiting.pop())

    def system_changed() -> None:
        """The desktop went from light to dark, or back, and the theme is "Igual ao sistema"."""
        if ctx.config.theme == "system" and choose_tokens(app, ctx.config) is not ctx.tokens:
            rebuild("system")

    schemes = QTimer(app)  # after the signal, not inside it: the window is replaced
    schemes.setSingleShot(True)
    schemes.timeout.connect(system_changed)
    app.styleHints().colorSchemeChanged.connect(lambda _: schemes.start(100))

    window = build()

    def bring_to_front(activation: str) -> None:
        # Wayland only lets a window come forward with the token of the click that asked for it.
        if activation:
            os.environ["XDG_ACTIVATION_TOKEN"] = activation
        current = state["window"]
        current.setWindowState(
            (current.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive
        )
        current.show()
        current.raise_()
        current.activateWindow()

    if not args.exit_on_open and not ctx.simulate:
        QTimer.singleShot(1500, partial(check_schedules, ctx.db_path))

    if guard is not None:
        guard.activate.connect(bring_to_front)
        app.aboutToQuit.connect(guard.close)

    if args.exit_on_open:
        result = {"code": 1}

        from ispbench.gui.plan.picture import unreadable

        def painted() -> None:
            # grab() renders the window: a broken Qt setup fails here, not on a user's screen.
            # A null icon means the SVG plugin did not make it into the package; no family, the
            # font files; Portuguese where English was asked, the translations.
            # Each kind of picture that goes under a plan is read by a plugin of its own.
            # The window measures through the command line beside it in the package. Qt's own
            # texts come from a file of its own.
            with i18n.using("en"):
                translated = i18n.tr("Início") == "Home"
            ok = (
                not window.grab().isNull()
                and not unreadable()
                and not icon.pixmap(64, 64).isNull()
                and not icons.pixmap("house", "#000000", 24).isNull()
                and family is not None
                and translated
                and Path(cli_command()[0]).is_file()
                and translated_qt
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
