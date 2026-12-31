"""Vou jogar, vou entrar numa reunião: following it on the screen, and the ones of before."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QWidget
from pytestqt.qtbot import QtBot

from ispbench.analysis.sitting import Kind, packed
from ispbench.domain import Scenario, Session, new_id
from ispbench.domain.clock import utc_now
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from tests.unit.test_sitting import between, evening


def said(widget: QWidget) -> str:
    QApplication.processEvents()
    return " ".join(w.text() for w in widget.findChildren(QLabel) if w.isVisibleTo(widget))


def written(widget: QWidget, text: str) -> list[QAbstractButton]:
    return [b for b in widget.findChildren(QAbstractButton) if b.text().strip() == text]


def test_from_the_home_screen_to_the_end(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    del two_scenarios
    ctx.simulate = True
    written(window.home, "Vou jogar")[0].click()
    page = window.sitting
    assert window.pages.currentWidget() is page and page.running
    qtbot.waitUntil(lambda: len(page.server) >= 2, timeout=20_000)
    page._show_line()
    assert "Travadas até agora: 0" in said(page) and "até o servidor" in said(page)
    window.show_screen("history")
    assert window.live.isVisible() and "Acompanhando" in window.live.text()
    window.live.click()
    assert window.pages.currentWidget() is page
    written(page, "Terminei")[0].click()
    qtbot.waitUntil(lambda: not page.running, timeout=10_000)
    qtbot.waitUntil(lambda: bool(written(page, "Começar")), timeout=5_000)
    assert ctx.db.sessions.list() == []  # a few seconds are not worth keeping
    page.grab()


@pytest.fixture
def kept(ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]) -> Session:
    now = utc_now()
    moments = evening(1800, between(600, 640, server=None, other=None))
    session = Session(id=new_id(), scenario_id=two_scenarios[0].id, kind="meeting", started_at=now,
                      ended_at=now, created_at=now,
                      data=packed(moments, Kind.MEETING, "Google"))  # fmt: skip
    ctx.db.sessions.save(session)
    return session


def test_the_ones_of_before(window: MainWindow, ctx: AppContext, kept: Session) -> None:
    window.show_screen("sitting")
    page = window.sitting
    text = said(page)
    assert "Reunião" in text and "1 travada em 30 min" in text and "operadora" in text
    written(page, "Ver cada travada")[0].click()
    assert "Ficou 41 s sem resposta" in said(page)
    page._delete(kept)
    assert ctx.db.sessions.list() == [] and "Reunião" not in said(page)
    assert ctx.undo() and ctx.db.sessions.list() == [kept]


def test_what_happened_live(window: MainWindow, two_scenarios: tuple[Scenario, Scenario]) -> None:
    del two_scenarios
    page = window.sitting
    page._live()
    for at in range(30):
        page._event({"event": "tick", "at": at, "server": 14.0 if at != 9 else None, "router": 2.0})
    page._event({"event": "stumble", "start": 9.0, "end": 9.0, "text": "Ficou 1 s sem resposta."})
    page._show_line()
    assert "Ficou 1 s" in said(page) and "Travadas até agora: 1" in said(page)
    assert page.chart.marks == [(9.0, "travada")]
    page.refresh()  # it is over: the chart waits for the next one
    assert written(page, "Começar")
