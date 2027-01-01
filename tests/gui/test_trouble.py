"""When something goes wrong: it is written and told, and the app opens even with damaged data."""

from __future__ import annotations

import logging
import sqlite3
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout
from pytestqt.qtbot import QtBot

from ispbench import paths
from ispbench.config import Config
from ispbench.gui import dialogs, recover, theme, trouble
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.widgets import Page, clear_layout
from ispbench.storage import (
    Database,
    SchemaTooNewError,
    SchemaTooOldError,
    copies,
    migrations,
    salvage,
)
from ispbench.storage.copies import Kind
from tests.factories import make_scenario


@pytest.fixture
def watcher(monkeypatch: pytest.MonkeyPatch) -> Iterator[trouble.Trouble]:
    monkeypatch.setattr(trouble, "qInstallMessageHandler", lambda _: None)
    monkeypatch.setattr(trouble.faulthandler, "enable", lambda _: None)
    monkeypatch.setattr(trouble.faulthandler, "disable", lambda: None)  # pytest has its own
    before = list(logging.getLogger().handlers), sys.excepthook, trouble.threading.excepthook
    found = trouble.Trouble()
    found.start()
    yield found
    found.stop()
    for handler in set(logging.getLogger().handlers) - set(before[0]):
        logging.getLogger().removeHandler(handler)
        handler.close()
    sys.excepthook, trouble.threading.excepthook = before[1:]


def broken(text: str = "quebrou") -> trouble.Raised:
    try:
        raise ValueError(f"{text} em {Path.home() / 'casa'}")
    except ValueError as exc:
        return type(exc), exc, exc.__traceback__


def test_an_error_is_written_and_told_once(
    qtbot: QtBot, window: MainWindow, watcher: trouble.Trouble
) -> None:
    told: list[str] = []
    watcher.happened.connect(told.append)
    watcher.happened.connect(window.tell_trouble)
    for _ in range(5):
        watcher.caught(broken())
    assert len(told) == 1 and "ValueError: quebrou" in told[0]
    assert str(Path.home()) not in told[0] and "~" in told[0]
    assert "O resto do app continua" in window.toast.text.text()
    written = (paths.log_dir() / trouble.NAME).read_text("utf-8")
    assert written.count("Traceback") == 5
    assert "quebrou" in trouble.tail() and str(Path.home()) not in trouble.tail()


def test_it_waits_for_nobody(watcher: trouble.Trouble, monkeypatch: pytest.MonkeyPatch) -> None:
    told: list[str] = []
    watcher.happened.connect(told.append)
    watcher.caught((KeyboardInterrupt, KeyboardInterrupt(), None))
    assert not told
    monkeypatch.setattr(sys, "stderr", None)  # a windowed program of Windows has none
    watcher.caught(broken("sem console"))
    assert len(told) == 1


def test_a_damaged_file_is_looked_at_the_next_time(ctx: AppContext, window: MainWindow) -> None:
    mark = salvage.open_mark(ctx.db_path)
    assert mark.exists()
    window.tell_trouble("sqlite3.DatabaseError: database disk image is malformed")
    assert "Feche e abra o app" in window.toast.text.text() and ctx.damaged


# --- opening --------------------------------------------------------------------------------------


@pytest.fixture
def answers(monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], list[str]]:
    """What is asked, answered with the button of each text in turn; and what is told."""
    clicks: list[str] = []
    told: list[str] = []

    def ask(_: object, title: str, text: str, choices: list[tuple[str, str | None]],
            **__: object) -> int:  # fmt: skip
        told.append(f"{title}: {text}")
        return [name for name, _ in choices].index(clicks.pop(0))

    monkeypatch.setattr(dialogs, "ask", ask)
    monkeypatch.setattr(dialogs, "inform", lambda _, title, text, **__: told.append(text))
    return clicks, told


def made(path: Path) -> AppContext:
    return AppContext(theme.LIGHT, Config(), path)


@pytest.mark.parametrize("way", ["Recuperar o que der", "Voltar à cópia", "Começar do zero"])
def test_the_ways_out_of_a_damaged_file(
    qapp: QApplication, tmp_path: Path, answers: tuple[list[str], list[str]], way: str
) -> None:
    del qapp
    clicks, told = answers
    path = tmp_path / "ispbench.db"
    with Database.open(path) as db:
        db.scenarios.add(make_scenario())
        copies.make(db.conn, db.copies_folder, Kind.AUTO)
        for _ in range(300):  # enough for the schema and the rest to be on other pages
            db.scenarios.add(make_scenario(description="x" * 500))
        db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.conn.execute("PRAGMA journal_mode = DELETE")
    raw = bytearray(path.read_bytes())
    raw[-9 * 4096 : -7 * 4096] = b"\xa5" * (2 * 4096)
    path.write_bytes(raw)
    salvage.open_mark(path).touch()  # the last time did not end well
    clicks.append(way)
    ctx = recover.open_data(lambda: made(path), path)
    assert ctx is not None and "precisam de conserto" in told[0] and "Há uma cópia de" in told[0]
    count = ctx.db.scenarios.count()
    ctx.close()
    assert not clicks and len(list(tmp_path.glob("*danificado*"))) == 1
    assert not salvage.open_mark(path).exists()
    if way.startswith("Recuperar"):
        assert 200 < count < 301
    else:
        assert count == (1 if way.startswith("Voltar") else 0)


def test_giving_up_changes_nothing(
    qapp: QApplication, tmp_path: Path, answers: tuple[list[str], list[str]]
) -> None:
    del qapp
    path = tmp_path / "x.db"
    path.write_bytes(b"nada" * 3000)
    answers[0].append("Fechar")
    assert recover.open_data(lambda: made(path), path) is None
    answers[0].extend(["Recuperar o que der"])  # nothing can be read: it stays as it was
    assert recover.open_data(lambda: made(path), path) is None
    assert path.read_bytes() == b"nada" * 3000 and len(list(tmp_path.glob("*danificado*"))) == 0


def test_data_of_another_app_and_a_full_disk(
    qapp: QApplication, tmp_path: Path, answers: tuple[list[str], list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    del qapp
    clicks, told = answers

    def newer() -> AppContext:
        raise SchemaTooNewError(99, 8)

    clicks.append("Fechar")
    assert recover.open_data(newer, tmp_path / "x.db") is None and "mais nova" in told[-1]

    def older() -> AppContext:
        raise SchemaTooOldError(7)

    opened: list[str] = []
    monkeypatch.setattr("ispbench.gui.desktop.open_url", opened.append)
    clicks.append("Baixar a 0.9.1")
    assert recover.open_data(older, tmp_path / "x.db") is None and "nada se perde" in told[-1]
    assert opened == [migrations.BRIDGE]
    tries: list[int] = []

    def full() -> AppContext:
        tries.append(1)
        raise sqlite3.OperationalError("database or disk is full")

    clicks.extend(["Tentar de novo", "Fechar"])
    assert recover.open_data(full, tmp_path / "x.db") is None
    assert len(tries) == 2 and "disk is full" in told[-1]


def test_a_piece_drawn_again_does_not_get_its_old_cards_back(qtbot: QtBot) -> None:
    """The window changes of size between the piece being drawn again and Qt throwing the old one
    away. With the old cards back in the old grid, the app fell."""
    page = Page()
    qtbot.addWidget(page)
    inside = QVBoxLayout()
    page.add(inside)
    page.resize(900, 600)
    page.show()
    old = page.flow([QLabel("um cartão") for _ in range(4)], most=3)
    inside.addLayout(old)
    assert old.count() == 4
    clear_layout(inside)
    page.resize(700, 600)
    assert old.count() == 0
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    page.resize(800, 600)
