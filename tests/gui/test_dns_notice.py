"""The DNS notice: where it shows, where it leads, and how it goes away."""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QToolButton, QWidget
from pytestqt.qtbot import QtBot

from ispbench import config as config_module
from ispbench import i18n
from ispbench.domain import Scenario
from ispbench.gui.context import AppContext
from ispbench.gui.dns_help import ADDRESSES, SYSTEM_STEPS, HowToDialog
from ispbench.gui.main_window import MainWindow
from ispbench.gui.theme import LIGHT
from ispbench.tools.dns import PUBLIC

pytestmark = pytest.mark.gui


def notice(page: QWidget) -> QFrame | None:
    return page.findChild(QFrame, "dnsNotice")


def words(widget: QWidget) -> str:
    return " | ".join(w.text() for w in widget.findChildren(QLabel))


def press(widget: QWidget, text: str) -> None:
    buttons = [*widget.findChildren(QPushButton), *widget.findChildren(QToolButton)]
    next(b for b in buttons if b.text().strip() == text).click()


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """What the tools would have run."""
    calls: list[list[str]] = []
    monkeypatch.setattr(
        "ispbench.gui.measure.MeasureProcess.start", lambda _, arguments: calls.append(arguments)
    )
    return calls


def test_the_home_screen_leads_to_the_comparison(
    slow_dns: list[str], window: MainWindow, started: list[list[str]]
) -> None:
    card = notice(window.home)
    assert card is not None
    text = words(card)
    assert "O DNS demora para achar sites menos visitados" in text and "Cloudflare" in text
    press(card, "Comparar os DNS")
    assert window.place() == ("tools",)
    assert started == [["tool", "dns", "--json"]]
    assert not window.tools.dns.go.isEnabled()


def test_it_can_be_hidden_for_this_dns(slow_dns: list[str], window: MainWindow) -> None:
    card = notice(window.home)
    assert card is not None
    press(card, "Não mostrar mais")
    window.home.refresh()
    assert window.home.body.count() and window.ctx.config.dns_notice_off
    assert config_module.load().dns_notice_off == window.ctx.config.dns_notice_off
    visible = [c for c in window.home.findChildren(QFrame, "dnsNotice") if c.isVisible()]
    assert not visible


def test_a_good_dns_has_no_notice(
    two_scenarios: tuple[Scenario, Scenario], window: MainWindow
) -> None:
    assert notice(window.home) is None
    window.open_run(window.ctx.db.runs.select(limit=1)[0].id)
    assert notice(window.run_page) is None


def test_the_result_shows_it_and_the_diagnosis_says_it_once(
    slow_dns: list[str], window: MainWindow, started: list[list[str]]
) -> None:
    window.open_run(slow_dns[0], "result")
    assert notice(window.run_page) is not None
    window.open_run(slow_dns[1], "diagnosis")
    shown = [c for c in window.run_page.findChildren(QFrame, "dnsNotice") if c.isVisible()]
    assert not shown, "the diagnosis already says it"
    assert "A conexão está boa, mas o DNS atrasa alguns sites." in words(window.run_page)
    press(window.run_page, "Comparar os DNS")
    assert started == [["tool", "dns", "--json"]]


def test_the_answer_teaches_how_to_change(
    window: MainWindow, started: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[tuple[Any, ...]] = []
    monkeypatch.setattr(HowToDialog, "exec", lambda self: shown.append((self.windowTitle(),)))
    window.show_screen("tools")
    card = window.tools.dns
    card.compare()
    row = {"event": "row", "lost": 0, "asked": 42, "new_lost": 0, "new_asked": 12,
           "redirects": False, "address": "x", "system": False}  # fmt: skip
    card._event({**row, "name": "Do sistema", "system": True, "cached_ms": 4.0,
                 "uncached_ms": 191.0, "new_lost": 4, "lost": 4})  # fmt: skip
    card._event({**row, "name": "Cloudflare", "cached_ms": 10.0, "uncached_ms": 13.0})
    card._event({"event": "done", "best": "1.1.1.1", "name": "Cloudflare"})
    card._ended(0, "")
    assert "33%" in words(card) and "Sem resposta" in words(card)
    assert card.how.isVisibleTo(card)
    card.how.click()
    assert shown == [("Trocar o DNS para o Cloudflare",)]
    card.compare()
    assert not card.how.isVisibleTo(card)  # the new answer is not known yet


@pytest.mark.parametrize("platform", sorted(SYSTEM_STEPS))
@pytest.mark.parametrize("language", ["pt_BR", "en"])
def test_how_to_change_has_the_addresses_and_the_steps(
    qtbot: QtBot, ctx: AppContext, platform: str, language: str
) -> None:
    i18n.set_language(language)
    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = HowToDialog(LIGHT, "Google", "8.8.8.8", parent, platform)
    text = words(dialog)
    assert all(address in text for address in ADDRESSES["8.8.8.8"])
    assert all(i18n.tr(step) in text for step in SYSTEM_STEPS[platform])
    copy = next(b for b in dialog.findChildren(QPushButton) if "8.8.4.4" in b.accessibleName())
    copy.click()
    assert QGuiApplication.clipboard().text() == "8.8.4.4"
    assert "8.8.4.4" in dialog.copied.text()


def test_every_public_dns_can_be_taught() -> None:
    assert {address for _, address in PUBLIC} == set(ADDRESSES)
