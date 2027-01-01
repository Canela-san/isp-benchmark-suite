"""Whoever asks for something in another thread may be gone before the answer."""

from __future__ import annotations

import threading
import weakref
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from ispbench.gui import threads
from ispbench.gui.single_instance import InstanceGuard


class Page(QObject):
    answered = Signal(str)

    def __init__(self, gone: list[int]) -> None:
        super().__init__()
        self.destroyed.connect(lambda: gone.append(threading.get_ident()))


def test_the_window_is_the_last_to_let_go(qtbot: QtBot, qapp: QApplication) -> None:
    """A Qt object destroyed by another thread brings the whole app down."""
    del qapp
    gone: list[int] = []
    go = threading.Event()
    page = Page(gone)
    seen = weakref.ref(page)

    def work(page: Page = page) -> None:
        go.wait(5)
        page.answered.emit("late")

    thread = threads.start(work, "test")
    del page, work  # the window was closed: only the thread remembers it
    go.set()
    thread.join(5)
    assert seen() is not None and gone == []
    qtbot.waitUntil(lambda: bool(gone), timeout=5000)
    assert gone == [threading.get_ident()] and seen() is None


def test_many_windows_one_after_the_other(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each one leaves nothing behind: no thread, no file."""
    monkeypatch.setenv("XDG_ACTIVATION_TOKEN", "token")
    path = tmp_path / "instance.json"
    for _ in range(50):
        first = InstanceGuard(path)
        first.listen()
        assert InstanceGuard(path).another_is_running()
        first.close()
        qapp.processEvents()
    assert not path.exists()
    assert not [t for t in threading.enumerate() if t.name == "ispbench-instance"]


def test_the_ones_that_ended_are_let_go_while_others_begin(qtbot: QtBot) -> None:
    """New ones faster than the keeper looks: the old ones cannot pile up."""
    threads.start(lambda: None, "first").join(5)
    keeper = threads._keeper
    assert keeper is not None
    keeper._timer.setInterval(60)
    for _ in range(20):
        threads.start(lambda: None, "more").join(5)
        qtbot.wait(15)
    assert len(keeper.held) < 15
    keeper._timer.setInterval(threads.LOOK_MS)
