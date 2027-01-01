"""Entry point of the desktop app (``ispbench-gui``)."""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from ispbench import APP_ID, APP_NAME, __version__
from ispbench.i18n import tr

if TYPE_CHECKING:
    from PySide6.QtCore import QSize
    from PySide6.QtWidgets import QApplication

    from ispbench.config import Config
    from ispbench.gui.theme import Tokens


def _ensure_streams() -> None:
    # A windowed Windows executable has no stdout/stderr unless someone redirects them.
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, Path(os.devnull).open("w", encoding="utf-8"))  # noqa: SIM115


OUR_SIZE = "ISPBENCH_SIZE"
"""Says that the size in the environment was put there by us."""
LOOK_MS = 3000
"""After the window opens, when it looks for a newer version."""


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="ispbench-gui", description=f"{APP_NAME}: o aplicativo.")
    parser.add_argument("--version", action="store_true", help="mostra a versão e sai")
    # Used by the packaging tests: open, paint the first frame, close with 0.
    parser.add_argument("--exit-on-open", action="store_true", help=argparse.SUPPRESS)
    known, _ = parser.parse_known_args(argv)  # the rest is for Qt (-platform, -style...)
    return known


def choose_tokens(app: QApplication, settings: Config) -> Tokens:
    from ispbench.gui.theme import DARK, LIGHT, THEMES, system_is_dark

    if settings.theme in THEMES:
        return THEMES[settings.theme]
    return DARK if system_is_dark(app) else LIGHT


def use_size(settings: Config) -> None:
    """Everything bigger or smaller, the drawings included. Qt only reads it when it starts, so a
    new size opens the app again. Whoever set the variable by hand knows better."""
    if settings.size != 100 and not os.environ.get("QT_SCALE_FACTOR"):
        os.environ["QT_SCALE_FACTOR"] = str(settings.size / 100)
        os.environ[OUR_SIZE] = "1"


def open_again() -> None:
    """Another of us, in the place of this one that ends."""
    from ispbench.launch import app_command

    env = dict(os.environ)
    if env.pop(OUR_SIZE, None):
        env.pop("QT_SCALE_FACTOR", None)
    subprocess.Popen(app_command(), env=env, close_fds=True)  # noqa: S603 - ourselves


def opening_size(settings: Config, room: QSize) -> tuple[int, int]:
    """As it was when it was closed, if it still fits: the screen may be another one."""
    width, height = 1240, 820
    if match := re.fullmatch(r"(\d{3,5})x(\d{3,5})", settings.window):
        width, height = int(match[1]), int(match[2])
    return min(width, room.width() - 40), min(height, room.height() - 60)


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
    from ispbench.gui import desktop, dialogs, fonts, icons, motion, screen_first, theme
    from ispbench.gui.context import AppContext
    from ispbench.gui.main_window import MainWindow
    from ispbench.gui.recover import open_data
    from ispbench.gui.single_instance import InstanceGuard
    from ispbench.gui.tray import Tray
    from ispbench.gui.trouble import Trouble
    from ispbench.gui.warm import Warm
    from ispbench.launch import cli_command

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    desktop.use_the_portal()
    desktop.use_own_loop()
    settings = first_settings()
    use_size(settings)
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
        motion.set_motion(access.motionPreference() is not Qt.MotionPreference.ReducedMotion)

    still()
    access.motionPreferenceChanged.connect(lambda _: still())
    i18n.set_language(settings.language)
    translated_qt = desktop.translate_qt(app, settings.language)
    tokens = choose_tokens(app, settings)
    theme.apply(app, tokens, follow_system=settings.theme == "system")
    path = paths.database_path()
    trouble = Trouble()
    if args.exit_on_open:
        ctx = AppContext(tokens, settings, path)
    else:
        trouble.start()
        opened = open_data(lambda: AppContext(tokens, settings, path), path)
        if opened is None:
            if guard is not None:
                guard.close()
            return 1
        ctx = opened
    state: dict[str, MainWindow] = {}
    waiting: list[str] = []
    again: list[bool] = []

    app.setQuitOnLastWindowClosed(False)  # the window says when it is over: there is the tray
    tray = Tray(lambda: ctx)

    tray.listen(ctx)

    def build(geometry: bytes | None = None) -> MainWindow:
        window = MainWindow(ctx)
        window.stays = lambda: tray.shown
        window.left.connect(app.quit)
        window.tray_changed.connect(tray.update)
        window.measurement_over.connect(tray.fill)
        window.rebuild_requested.connect(rebuild)
        window.measurement_over.connect(apply_waiting)
        if geometry:
            window.restoreGeometry(geometry)
        else:
            window.resize(*opening_size(ctx.config, app.primaryScreen().availableSize()))
        if not geometry and ctx.config.window == "max":
            window.showMaximized()
        else:
            window.show()
        if not args.exit_on_open:
            warm = Warm(window)
            warm.then = window.compare.preload
            warm.start()
            QTimer.singleShot(LOOK_MS, window, window.look_for_updates)
        state["window"] = window
        return window

    def rebuild(reason: str) -> None:
        """The colors and texts are part of every widget: a new language or theme is a new
        window, opened where the old one was."""
        nonlocal ctx
        old = state["window"]
        if reason == "size":
            again.append(True)
            if not old.leave():
                again.clear()
            return
        if ctx.measuring():
            waiting[:] = [reason]
            if reason != "system":
                dialogs.inform(
                    old,
                    i18n.tr(tr("A mudança fica para depois")),
                    i18n.tr(tr("Ela aparece quando a medição em andamento terminar.")),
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
                dialogs.inform(old, i18n.tr(tr("Não deu para abrir")), str(exc), error=True)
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
            tray.listen(ctx)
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
    trouble.happened.connect(lambda details: state["window"].tell_trouble(details))
    if not args.exit_on_open:
        tray.update()

    def from_tray(act: Callable[[MainWindow], object]) -> None:
        bring_to_front("")
        act(state["window"])

    tray.open_window.connect(lambda: bring_to_front(""))
    tray.test.connect(lambda: from_tray(lambda w: w.start_measurement("test")))
    tray.watch.connect(lambda: from_tray(lambda w: w.watch()))
    tray.follow.connect(lambda kind: from_tray(lambda w: w.follow(kind)))
    tray.leave.connect(lambda: state["window"].leave())
    app.aboutToQuit.connect(tray.close)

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
    code = app.exec()
    trouble.stop()
    if again:
        open_again()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
