"""The whole backup from the settings: making it, and the three ways back."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtWidgets import QAbstractButton, QApplication, QFileDialog, QLabel, QWidget
from pytestqt.qtbot import QtBot

from ispbench.domain import Scenario
from ispbench.exchange import whole
from ispbench.gui import dialogs
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages.backup import BackupDialog
from ispbench.storage import copies
from tests.factories import make_scenario
from tests.plans import make_plan, two_rooms


def said(widget: QWidget) -> str:
    QApplication.processEvents()
    return " ".join(w.text() for w in widget.findChildren(QLabel) if w.isVisibleTo(widget))


def press(widget: QWidget, text: str) -> None:
    [found] = [b for b in widget.findChildren(QAbstractButton) if b.text().strip() == text]
    assert found.isEnabled()
    found.click()


@pytest.fixture
def told(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    told: list[str] = []
    monkeypatch.setattr(dialogs, "inform", lambda _parent, _title, text, **_: told.append(text))
    return told


@pytest.fixture
def home(ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]) -> Scenario:
    """The first scenario, with a plan drawn."""
    ctx.db.plans.save(make_plan(two_rooms()))
    ctx.db.scenarios.update(replace(two_scenarios[0], plan_id="p"))
    return two_scenarios[0]


@pytest.fixture
def saved(qtbot: QtBot, window: MainWindow, home: Scenario, tmp_path: Path) -> Path:
    del home
    window.show_screen("settings")
    path = tmp_path / "tudo.ispbackup"
    window.settings.backups.save_to(path)
    qtbot.waitUntil(lambda: not window.settings.backups.doing, timeout=20_000)
    return path


def choose(monkeypatch: pytest.MonkeyPatch, way: int) -> list[str]:
    seen: list[str] = []

    def pick(dialog: BackupDialog) -> int:
        seen.append(" ".join(w.text() for w in dialog.findChildren(QLabel)))
        dialog.group.button(way).setChecked(True)
        assert dialog.settings.isEnabled() == (way == BackupDialog.REPLACE)
        dialog.grab()
        return int(BackupDialog.DialogCode.Accepted)

    monkeypatch.setattr(BackupDialog, "exec", pick)
    return seen


def test_making_one(
    qtbot: QtBot, window: MainWindow, home: Scenario, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    del home
    path = tmp_path / "meu"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(path), ""))
    window.show_screen("settings")
    page = window.settings
    press(page, "Fazer backup…")
    assert "Fazendo e conferindo…" in [b.text() for b in page.findChildren(QAbstractButton)]
    qtbot.waitUntil(lambda: not page.backups.doing, timeout=20_000)
    assert "2 cenários, 10 medições e 1 planta" in window.toast.text.text()
    with whole.open_backup(tmp_path / "meu.ispbackup") as opened:
        assert opened.inside.runs == 10


def test_everything_in_the_place_of_what_there_is(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, saved: Path, told: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    ctx.save_config(ctx.config.with_(currency="US$", copies_to="/pendrive"))
    for scenario in ctx.db.scenarios.list():
        ctx.db.scenarios.delete(scenario.id)
    ctx.data_changed.emit()
    seen = choose(monkeypatch, BackupDialog.REPLACE)
    window.settings.bring(saved)  # as when the file is dropped on the window
    qtbot.waitUntil(lambda: ctx.db.runs.count() == 10, timeout=20_000)
    assert "10 medições" in seen[0] and "Aqui há 0 cenários" in seen[0]
    assert ctx.config.currency != "US$" and ctx.config.copies_to == "/pendrive"
    assert window.toast.text.text().startswith("O backup está no lugar")
    assert ctx.undo() and ctx.db.runs.count() == 0 and ctx.config.currency == "US$"
    assert not told


def test_the_home_comes_back_to_who_erased_it(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, saved: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    ctx.db.erase_all()
    mine = make_scenario(title="Novo")
    ctx.db.scenarios.add(mine)
    ctx.set_active(mine.id)
    ctx.data_changed.emit()
    choose(monkeypatch, BackupDialog.PLANS)
    window.settings.bring(saved)
    qtbot.waitUntil(lambda: bool(ctx.db.plans.list()), timeout=20_000)
    qtbot.waitUntil(lambda: not window.settings.backups.doing, timeout=20_000)
    assert ctx.db.runs.count() == 0 and [s.title for s in ctx.db.scenarios.list()] == ["Novo"]
    assert "1 planta" in window.toast.text.text()
    choose(monkeypatch, BackupDialog.JOIN)
    window.settings.bring(saved)
    qtbot.waitUntil(lambda: ctx.db.runs.count() == 10, timeout=20_000)
    qtbot.waitUntil(lambda: not window.settings.backups.doing, timeout=20_000)
    assert len(ctx.db.scenarios.list()) == 3
    window.settings.bring(saved)
    qtbot.waitUntil(lambda: "já estava aqui" in window.toast.text.text(), timeout=20_000)


def test_a_file_that_is_not_one(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, saved: Path, told: list[str],
) -> None:  # fmt: skip
    saved.write_bytes(saved.read_bytes()[:3000])
    window.settings.bring(saved)
    qtbot.waitUntil(lambda: bool(told), timeout=20_000)
    assert "Nada mudou" in told[0] and "danificado" in told[0] and ctx.db.runs.count() == 10


def test_a_copy_in_another_folder(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, home: Scenario, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    del home
    away = tmp_path / "pendrive"
    away.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(away))
    window.show_screen("settings")
    page = window.settings
    press(page, "Escolher pasta…")
    qtbot.waitUntil(lambda: not page.backups.doing, timeout=20_000)
    assert len(list(away.glob("*.ispbackup"))) == 1 and ctx.config.copies_to == str(away)
    assert "também vai para lá" in said(page) and "Ocupam" in said(page)
    copies.weekly(ctx.db, str(away))
    assert len(list(away.iterdir())) == 1  # the same one does not go twice
    press(page, "Parar")
    assert ctx.config.copies_to == "" and len(list(away.iterdir())) == 1


@pytest.mark.parametrize("works", [True, False])
def test_erasing_waits_for_the_backup_asked_before(
    window: MainWindow, ctx: AppContext, home: Scenario, tmp_path: Path, told: list[str],
    monkeypatch: pytest.MonkeyPatch, works: bool,
) -> None:  # fmt: skip
    """And does not happen at all when the backup did not work."""
    del home
    path = tmp_path / "antes.ispbackup"
    if not works:
        path.mkdir()
        (path / "x").touch()

    def first(*asked: object) -> bool:
        assert isinstance(asked[-1], QWidget)
        press(asked[-1], "Fazer um backup antes…")
        return True

    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(path), ""))
    monkeypatch.setattr(dialogs, "confirm_typed", first)
    window.show_screen("settings")
    window.settings._erase()
    assert ctx.db.runs.count() == (0 if works else 10) and bool(told) != works
    if works:
        with whole.open_backup(path) as opened:
            assert opened.inside.runs == 10
    else:
        assert "Nada foi apagado" in window.toast.text.text()
