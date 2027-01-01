"""What is prepared while nobody is waiting, and what the window needs for that."""

from __future__ import annotations

import subprocess
import sys
import threading
import time

import pytest
from PySide6.QtCore import QAbstractEventDispatcher, QTimer
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from ispbench import calm
from ispbench.domain import Scenario
from ispbench.gui import screen_first, warm
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import SCREENS, MainWindow
from ispbench.gui.warm import Warm


def test_every_screen_is_ready_before_the_first_click(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario], qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    del two_scenarios
    monkeypatch.setattr(warm, "START_MS", 0)
    ready = Warm(window)
    told: list[bool] = []
    ready.then = lambda: told.append(True)
    monkeypatch.setattr(ctx, "measuring", lambda: True)
    monkeypatch.setattr(warm, "LATER_MS", 5)
    ready.start()
    qtbot.wait(60)
    assert set(window.made) < set(warm.ORDER) | set(SCREENS) and "map" not in window.made
    monkeypatch.setattr(ctx, "measuring", lambda: False)  # it is over
    qtbot.waitUntil(lambda: ready.done, timeout=20_000)
    assert set(warm.ORDER) <= set(window.made) and told == [True]
    assert window._current() == "home"
    assert len(ctx.db.ready) == ctx.db.runs.count() > 0


def test_closing_in_the_middle_of_it(window: MainWindow, ctx: AppContext) -> None:
    ready = Warm(window)
    ready.start()
    ctx.closing.emit()
    assert ready.done
    ready._next()
    assert "map" not in window.made


def test_nothing_of_the_window_is_left_on_the_disk() -> None:
    """An update replaces the files of an open app: a module read after that comes out broken."""
    code = (
        "import sys; from ispbench import reading; import ispbench.gui.main_window\n"
        "list(reading.rest(all_of_it=True))\n"
        "left = [k for n, m in list(sys.modules.items()) if n.startswith('ispbench')\n"
        "        for k, v in vars(m).items() if type(v).__name__ == 'LazyImportType']\n"
        "import pkgutil, ispbench\n"
        "gone = [f.name for f in pkgutil.walk_packages(ispbench.__path__, 'ispbench.')\n"
        "        if f.name not in sys.modules and not f.name.startswith(reading.OTHER_PROGRAM)]\n"
        "print('left', left, sorted(gone))\n"
    )
    done = subprocess.run(  # noqa: S603 - our own interpreter
        [sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8",
        timeout=100, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    left, _, gone = done.stdout.removeprefix("left ").partition("] ")
    assert left == "[" and all(
        name.endswith(("windows", "linux", "_win", "_windows")) or "windows" in name
        for name in gone.strip("[]\n'").split("', '") if name
    ), done.stdout  # fmt: skip


@pytest.mark.skipif(sys.platform != "linux", reason="only there it has to be chosen")
def test_the_loop_is_the_one_of_qt() -> None:
    """With the one of GLib, what draws the window runs while it says that it is resting."""
    loop = QAbstractEventDispatcher.instance()
    assert loop is not None and "Glib" not in loop.metaObject().className()


def test_a_calculation_waits_for_the_window(qtbot: QtBot, qapp: QApplication) -> None:
    """While a click is being answered, the other threads give their turn."""
    first = screen_first.ScreenFirst(qapp)
    steps, over = [0], threading.Event()

    def work() -> None:
        while not over.is_set():
            calm.breathe()
            steps[0] += 1
            time.sleep(0.0005)

    answered: list[int] = []

    def click() -> None:
        before, until = steps[0], time.perf_counter() + 0.08
        while time.perf_counter() < until:
            sum(range(200))
        answered.append(steps[0] - before)

    thread = threading.Thread(target=work)
    thread.start()
    try:
        qtbot.waitUntil(lambda: steps[0] > 20, timeout=5000)  # with nothing to do, it works
        QTimer.singleShot(0, click)
        qtbot.waitUntil(lambda: bool(answered), timeout=3000)
        then = steps[0]
        qtbot.waitUntil(lambda: steps[0] > then + 10, timeout=5000)  # and it goes on afterwards
    finally:
        over.set()
        thread.join(5)
        first.stop()
    assert answered[0] <= 8, answered
