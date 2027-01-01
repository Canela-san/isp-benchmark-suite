"""Files made away from the window: in order, with the window answering meanwhile, and the next one
not stuck behind one that failed."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QTimer
from pytestqt.qtbot import QtBot

from ispbench import i18n
from ispbench.domain import Scenario
from ispbench.gui import desktop, dialogs, reports
from ispbench.gui.chores import ClosingError
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.storage import Database
from tests.homes import draw_home

pytestmark = pytest.mark.gui


def test_one_after_the_other_and_the_window_is_free(ctx: AppContext, qtbot: QtBot) -> None:
    told: list[object] = []
    places: list[bool] = []

    def work(db: Database) -> int:
        places.append(threading.current_thread() is threading.main_thread())
        time.sleep(0.05)
        return db.scenarios.count()

    def broken(_: Database) -> int:
        raise TypeError("isto não devia acontecer")

    ticks = []
    timer = QTimer(interval=5)
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start()
    ctx.chores.add(work, told.append, told.append)
    ctx.chores.add(broken, told.append, told.append)
    ctx.chores.add(work, told.append, told.append)
    assert ctx.chores.busy and not told
    qtbot.waitUntil(lambda: not ctx.chores.busy, timeout=5000)
    qtbot.waitUntil(lambda: len(told) == 3, timeout=5000)
    assert told == [0, "isto não devia acontecer", 0] and places == [False, False]
    assert len(ticks) >= 4


def test_the_window_draws_for_the_work(ctx: AppContext) -> None:
    told: list[object] = []

    def draw() -> bool:
        return threading.current_thread() is threading.main_thread()

    def bad() -> bool:
        raise ValueError("não deu para desenhar")

    ctx.chores.add(lambda _: ctx.chores.on_window(draw), told.append, told.append)
    ctx.chores.add(lambda _: ctx.chores.on_window(bad), told.append, told.append)
    ctx.chores.settle()
    assert told == [True, "não deu para desenhar"]
    assert ctx.chores.on_window(draw)  # already there


def test_closing_does_not_wait_for_a_drawing_that_will_not_come(ctx: AppContext) -> None:
    ended: list[str] = []
    asked = threading.Event()

    def work(_: Database) -> None:
        asked.set()
        try:
            ctx.chores.on_window(lambda: None)
        except ClosingError:
            ended.append("closed")
            raise

    ctx.chores.add(work, lambda _: ended.append("done"), ended.append)
    assert asked.wait(5)
    start = time.monotonic()
    ctx.chores.close()
    assert time.monotonic() - start < 2 and ended == ["closed"]


def test_the_report_comes_with_the_map_and_in_its_language(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, qtbot: QtBot,
) -> None:  # fmt: skip
    ctx.db.plans.save(draw_home())
    target, opened = tmp_path / "relatorio.html", []
    monkeypatch.setattr(reports, "_ask_path", lambda *_: target)
    monkeypatch.setattr(desktop, "open_path", lambda path: opened.append(path) or True)
    reports.save_report(window, ctx, two_scenarios)
    assert window.toast.text.text() == "Fazendo o relatório…"
    i18n.set_language("en")  # meanwhile, in the window
    try:
        qtbot.waitUntil(lambda: bool(opened), timeout=20_000)
    finally:
        i18n.set_language("pt_BR")
    text = target.read_text(encoding="utf-8")
    assert opened == [target] and 'lang="pt-BR"' in text and "Qualidade da internet" in text


def test_a_report_that_cannot_be_written(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    told = []
    monkeypatch.setattr(reports, "_ask_path", lambda *_: tmp_path / "nenhuma" / "x.html")
    monkeypatch.setattr(dialogs, "inform", lambda _, title, text, **__: told.append(title))
    reports.save_report(window, ctx, two_scenarios)
    ctx.chores.settle()
    assert told == ["Não deu para salvar o relatório"]
