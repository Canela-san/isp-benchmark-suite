"""The tools screen: each card shows the events of its command as an answer."""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages.tools import ToolCard, ToolsPage
from ispbench.gui.widgets import label

pytestmark = pytest.mark.gui

DNS = {"address": "x", "system": False, "lost": 0, "asked": 35, "redirects": False}


@pytest.fixture
def page(window: MainWindow, monkeypatch: pytest.MonkeyPatch) -> ToolsPage:
    window.show_screen("tools")
    for card in window.tools.cards:
        monkeypatch.setattr(card.process, "start", lambda arguments: None)
    return window.tools


def answer(card: ToolCard, *events: dict[str, Any], code: int = 0, errors: str = "") -> str:
    for event in events:
        card._event(event)
    card._ended(code, errors)
    cells = [w.text() for w in card.findChildren(type(label("")))]
    return " | ".join(cells)


def test_the_dns_answer_says_what_to_do(page: ToolsPage) -> None:
    page.dns.compare()
    text = answer(
        page.dns,
        {**DNS, "event": "row", "name": "Do sistema", "system": True, "cached_ms": 3.2,
         "uncached_ms": 172.0},
        {**DNS, "event": "row", "name": "Cloudflare", "cached_ms": 9.8, "uncached_ms": 13.9},
        {"event": "done", "best": "1.1.1.1", "name": "Cloudflare"},
    )  # fmt: skip
    assert "Da operadora ou do roteador (em uso)" in text and "172 ms" in text
    assert "Vale trocar para o Cloudflare: 1.1.1.1" in text
    assert page.dns.go.isEnabled()


@pytest.mark.parametrize(
    ("event", "words"),
    [
        ({"dns_ms": 12.0, "connect_ms": 9.0, "first_byte_ms": 30.0, "total_ms": 51.0}, "No ar"),
        ({"failed_at": "dns"}, "nome não existe"),
        ({"dns_ms": 12.0, "failed_at": "connect"}, "problema é do site"),
        ({"dns_ms": 12.0, "connect_ms": 9.0, "failed_at": "tls"}, "Não digite senhas"),
    ],
)
def test_the_site_answer_names_the_culprit(
    page: ToolsPage, event: dict[str, Any], words: str
) -> None:
    page.site.field.setText("globo.com")
    page.site._start()
    assert words in answer(page.site, {"event": "done", **event})


def test_a_mistake_is_explained(page: ToolsPage) -> None:
    page.site.field.setText("dois nomes")
    page.site._start()
    text = answer(page.site, code=2, errors="Erro: digite um endereço, como globo.com")
    assert "Digite um endereço, como globo.com" in text


def test_silent_hops_are_one_line(page: ToolsPage) -> None:
    page.route._start()
    hop = {"event": "row", "loss_pct": 0.0, "rtt_avg_ms": 5.0, "kind": "private"}
    silent = {"event": "row", "address": None}
    text = answer(
        page.route,
        {**hop, "hop": 1, "address": "192.168.0.1"},
        *({**silent, "hop": n} for n in (2, 3, 4)),
        {**hop, "hop": 5, "address": "10.20.0.1"},
        {**hop, "hop": 6, "address": "1.1.1.1", "kind": "public"},
        {"event": "done", "reached": True},
    )
    assert "1. 192.168.0.1 (sua rede)" in text
    assert "5. 10.20.0.1 (rede da operadora)" in text
    assert "2-4. não respondem" in text and "Chegou ao destino" in text


def test_the_calculator_follows_the_fields(page: ToolsPage) -> None:
    page.calc.speed.setValue(500)
    page.calc.file.setValue(50)
    assert "14 min 11 s" in page.calc.answer.text() and "62,5 MB/s" in page.calc.answer.text()


def test_the_ping_runs_until_stopped(window: MainWindow, qtbot: QtBot) -> None:
    """The real process, against this machine."""
    window.show_screen("tools")
    card = window.tools.ping
    card.field.setText("127.0.0.1")
    card.go.click()
    assert card.go.text() == "Parar"
    qtbot.waitUntil(lambda: bool(card.points) or not card.process.running, timeout=15_000)
    card.stop()
    qtbot.waitUntil(lambda: card.go.text() == "Começar", timeout=10_000)
    assert not card.process.running
