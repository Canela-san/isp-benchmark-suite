"""Operadoras: the scoreboard, one against the other, whether the plan fits, what changed and the
complaints."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent, QGuiApplication
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QWidget
from pytestqt.qtbot import QtBot

from ispbench import complaint, paths
from ispbench import config as config_module
from ispbench.domain import Medium
from ispbench.example import create
from ispbench.gui import dialogs, theme
from ispbench.gui.context import AppContext
from ispbench.gui.isps import complain
from ispbench.gui.isps.fits import Stepper
from ispbench.gui.isps.marks import PriceDialog, Question
from ispbench.gui.isps.rulers import Butterfly
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages.isps import TABS, IspsPage
from ispbench.gui.theme import LIGHT
from ispbench.storage import Database
from tests.factories import make_scenario
from tests.gui.conftest import WIDE


@pytest.fixture(scope="session")
def example_file(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return create(tmp_path_factory.mktemp("example") / "e.db", per_day=4)


@pytest.fixture
def two(isolated_data_dir: Path, example_file: Path, qtbot: QtBot) -> Iterator[MainWindow]:
    """The window with two ISPs measured for a month."""
    path = paths.database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(example_file, path)
    with Database.open(path) as db:
        first = db.scenarios.list()[0].id
    ctx = AppContext(LIGHT, config_module.Config(onboarded=True, active_scenario=first), path)
    window = MainWindow(ctx)
    qtbot.addWidget(window)
    window.resize(1280, 860)
    window.show()
    yield window
    window.shut_down()
    ctx.close()


def settle(page: IspsPage) -> None:
    for _ in range(3):
        page.away.wait()
        QApplication.processEvents()


def said(widget: QWidget) -> str:
    QApplication.processEvents()  # what was just put in a layout only shows then
    return " ".join(w.text() for w in widget.findChildren(QLabel) if w.isVisibleTo(widget))


def written(widget: QWidget, text: str) -> list[QAbstractButton]:
    return [b for b in widget.findChildren(QAbstractButton) if b.text().strip() == text]


def shown(window: MainWindow, tab: str = "board") -> IspsPage:
    window.show_screen("isps")
    settle(window.isps)
    window.isps.show_tab(tab)
    return window.isps


def test_the_scoreboard_and_what_matters(two: MainWindow) -> None:
    page = shown(two)
    asked = page.findChildren(Question)
    assert len(asked) == 5 and "Melhor em:" in said(page) and "Por cabo" in said(page)
    assert "nota" in asked[0].ruler.accessibleName()
    asked[0].unfold()
    assert "Download no horário de pico" in said(asked[0])
    asked[0].unfold()
    assert "Download no horário de pico" not in said(asked[0])
    likes = asked[2].likes
    likes.setCurrentIndex(2)
    likes.activated.emit(2)
    assert two.ctx.config.likes == {"response": 3} == config_module.load().likes
    assert "no que importa para você" in said(page)
    page.grab()


def test_the_price_stays_here(two: MainWindow) -> None:
    for each in two.ctx.db.scenarios.list():  # the example comes with prices
        two.ctx.db.scenarios.update(each.to_share())
    page = shown(two)
    side = page.found.sides[0] if page.found else None
    assert side is not None and len(written(page, "Dizer quanto custa")) == 2
    dialog = PriceDialog(two.ctx, page, side.scenario)
    dialog.month.setValue(99.9)
    dialog.contract.setValue(12)
    dialog.save.click()
    two.ctx.data_changed.emit()
    settle(page)
    kept = two.ctx.db.scenarios.get(side.scenario.id)
    assert kept is not None and (kept.price_month, kept.contract_months) == (99.9, 12)
    assert "99,90 por mês" in said(page).replace("\N{NO-BREAK SPACE}", " ")


def test_one_against_the_other(two: MainWindow) -> None:
    page = shown(two, "versus")
    assert page.found is not None and page.found.versus is not None
    text = said(page)
    assert "Já dá para decidir" in text and "Quem ganha em quê" in text
    assert "é melhor em entrega" in text and "A comparação é justa" in text
    assert "Entrega" in page.findChildren(Butterfly)[0].accessibleName()
    a, b = page.found.versus.a.scenario.id, page.found.versus.b.scenario.id
    page._pair(b, a)
    settle(page)
    assert page.found.versus is not None and page.found.versus.a.scenario.id == b
    assert two.ctx.config.pair == (b, a)
    page.compare_requested.emit(a, b)
    assert two.pages.currentWidget() is two.compare
    page.grab()


def test_the_next_step_is_on_the_home_screen(
    two: MainWindow, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    there = make_scenario(title="C · Vizinha", isp_name="C", medium=Medium.ANY)
    two.ctx.db.scenarios.add(there)
    active = two.ctx.active_scenario()
    assert active is not None
    two.ctx.save_config(two.ctx.config.with_(pair=(active.id, there.id)))
    two.ctx.data_changed.emit()
    two._think_ahead()
    settle(two.isps)
    assert "Meça C · Vizinha pela primeira vez" in said(two.home)
    two.home.open_isps.emit("versus")
    page = two.isps
    settle(page)
    assert two.pages.currentWidget() is page and page.tab == "versus"
    assert "Próximo passo" in said(page) and written(page, "Medir na outra casa…")
    # The file for the other home has the scenario and nothing measured.
    file = tmp_path / "lá.ispbench"
    monkeypatch.setattr(dialogs, "confirm", lambda *_: True)
    monkeypatch.setattr("ispbench.gui.pages.isps.takeaway.ask_path", lambda *_, **__: file)
    assert page.found is not None and page.found.versus is not None
    assert page.take_away(page.found.versus.b, page.found.versus) == file
    from ispbench.exchange.ispbench_file import import_file

    with Database.open(tmp_path / "other.db") as other:
        report = import_file(other, file)
        assert report.scenarios_added == ["C · Vizinha"] and report.runs_added == 0
        assert [c.scenario_id for c in other.campaigns.list()] in ([], [there.id])
    written(two.home, "Esconder")[0].click()
    assert "Meça C" not in said(two.home)


def test_a_file_dropped_on_the_window(two: MainWindow, tmp_path: Path) -> None:
    from ispbench.exchange.ispbench_file import kit

    with Database.open(tmp_path / "other.db") as other:
        there = make_scenario(title="Da outra casa", price_month=77.0)
        other.scenarios.add(there)
        kit(other, tmp_path / "lá.ispbench", there, None)
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(tmp_path / n)) for n in ("lá.ispbench", "foto.png")])
    where, keys = QPointF(400, 400), Qt.KeyboardModifier.NoModifier
    drop = QDropEvent(where, Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton, keys)
    two.dropEvent(drop)
    two.ctx.chores.settle()
    brought = two.ctx.db.scenarios.get(there.id)
    assert brought == there.to_share() and brought.price_month is None


def test_whether_the_plan_fits(two: MainWindow) -> None:
    page = shown(two, "fit")
    assert "Serve com folga" in said(page)
    film = next(s for s in page.findChildren(Stepper) if s.need.key == "video_4k")
    for _ in range(25):
        film.more.click()
    assert film.count == 20 and not film.more.isEnabled()
    assert "Serve com folga" not in said(page)
    active = two.ctx.active_scenario()
    assert active is not None and dict(active.needs)["video_4k"] == 20
    page.grab()


def test_what_changed_and_the_month(two: MainWindow) -> None:
    page = shown(two, "news")
    assert "Resumo do mês" in said(page) and "Mudanças que ficaram" in said(page)
    written(page, "Copiar")[0].click()
    text = QGuiApplication.clipboard().text()
    assert "Download" in text and "medições" in text
    assert page.found is not None and page.found.news is not None
    page._month(page.found.news.months[-1])
    settle(page)
    assert page.found.news is not None and page.found.news.month is not None
    assert page.found.news.month.month == page.found.news.months[-1]


def test_the_way_and_the_checks(two: MainWindow, qtbot: QtBot) -> None:
    ctx = two.ctx
    active = ctx.active_scenario()
    assert active is not None
    page = shown(two, "way")
    assert "Com e sem VPN" in said(page) and "Ligue a VPN" in said(page)
    ctx.simulate = True
    written(page, "Conferir agora")[0].click()
    assert written(page, "Conferindo… leva até meio minuto")
    qtbot.waitUntil(lambda: bool(ctx.db.checks.list(active.id)), timeout=20_000)
    qtbot.waitUntil(lambda: not page.process.running, timeout=5_000)
    qtbot.waitUntil(lambda: bool(written(page, "Conferir de novo")), timeout=5_000)
    text = said(page)
    assert "O DNS inventa endereços" in text and "Rede de trânsito" in text
    page.grab()


def test_with_and_without_a_vpn(two: MainWindow) -> None:
    ctx = two.ctx
    active = ctx.active_scenario()
    assert active is not None
    runs = [r for r in ctx.db.runs.select(scenario_id=active.id)
            if r.iface_kind is Medium.ETHERNET][:6]  # fmt: skip
    ctx.db.conn.executemany("UPDATE run SET flags = ? WHERE id = ?",
                            [('["vpn"]', r.id) for r in runs])  # fmt: skip
    ctx.db.forget()
    page = shown(two, "way")
    page.ask()
    settle(page)
    assert "Sem VPN" in said(page) and "6 medições com ela" in said(page)


def test_complaining(two: MainWindow, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ctx = two.ctx
    slow = ctx.db.scenarios.list()[0]
    ctx.db.scenarios.update(replace(slow, plan_down_mbps=2000.0))  # it delivers a quarter
    page = shown(two, "complain")
    assert "O que dá para mostrar" in said(page) and "Reclame com a operadora" in said(page)
    active = ctx.active_scenario()
    assert active is not None
    dialog = complain.ContactDialog(ctx, page, active.id)
    dialog.protocol.setText("2026-77")
    dialog.promised.setChecked(True)
    dialog.save.click()
    page._draw()
    assert "2026-77" in said(page) and "Prazo:" in said(page)
    page.grab()
    file = tmp_path / "reclamação.html"
    monkeypatch.setattr("ispbench.gui.reports._ask_path", lambda *_: file)
    monkeypatch.setattr("ispbench.gui.reports.desktop.open_path", lambda *_: True)
    assert page.found is not None and page.found.active is not None and page.found.news
    page._report(page.found.active, page.found.news, ctx.db.contacts.list(active.id))
    ctx.chores.settle()
    text = file.read_text(encoding="utf-8")
    assert "2026-77" in text and "Reclamação sobre a internet" in text
    page._forget_contact(ctx.db.contacts.list()[0])
    assert ctx.db.contacts.list() == [] and "2026-77" not in said(page)
    assert ctx.undo() and len(ctx.db.contacts.list()) == 1


@pytest.mark.parametrize("letters", ["", WIDE], ids=["usual", "wide"])
def test_every_tab_fits_the_smallest_window(
    qapp: QApplication, two: MainWindow, letters: str, request: pytest.FixtureRequest
) -> None:
    request.addfinalizer(lambda: qapp.setStyleSheet(""))
    qapp.setStyleSheet(theme.stylesheet(LIGHT) + letters)
    two.resize(two.minimumSize())
    active = two.ctx.active_scenario()
    assert active is not None
    complaint.write(two.ctx.db, active.id, datetime.now(UTC), protocol="2026" * 12, notes="x " * 90)
    cut = []
    for key, _, _ in TABS:
        page = shown(two, key)
        for _ in range(3):
            QApplication.processEvents()
        needed = page.widget().minimumSizeHint().width()
        if needed > page.viewport().width():
            cut.append(f"{key}: {needed} of {page.viewport().width()} px")
    assert not cut


def test_before_there_is_anything(window: MainWindow, ctx: AppContext) -> None:
    window.show_screen("isps")
    settle(window.isps)
    assert "Comece criando um cenário" in said(window.isps)
    ctx.db.scenarios.add(make_scenario(title="Só"))
    ctx.data_changed.emit()
    for key, _, _ in TABS:
        window.isps.show_tab(key)
        settle(window.isps)
        assert said(window.isps.place)
