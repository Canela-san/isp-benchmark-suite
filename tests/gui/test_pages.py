"""The actions behind the menus: scenarios (duplicate, archive, delete) and settings (provider,
backup, import, erase). Dialogs are answered by the test, never left open."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QWidget,
)
from pytestqt.qtbot import QtBot

from ispbench.domain import Scenario
from ispbench.gui import dialogs
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages import settings as settings_page
from ispbench.gui.pages.scenario_editor import ScenarioEditor
from tests.conftest import LEGACY
from tests.homes import draw_home

pytestmark = pytest.mark.gui


class Answers:
    """Stands in for the dialogs: says yes or no, and remembers what was shown."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, yes: bool) -> None:
        self.yes = yes
        self.asked: list[str] = []
        self.told: list[tuple[str, str]] = []
        monkeypatch.setattr(dialogs, "confirm", self.confirm)
        monkeypatch.setattr(dialogs, "confirm_typed", self.confirm_typed)
        monkeypatch.setattr(dialogs, "inform", self.inform)

    def confirm(self, parent: object, title: str, *args: Any, **kwargs: Any) -> bool:
        self.asked.append(title)
        return self.yes

    def confirm_typed(self, parent: object, title: str, *args: Any) -> bool:
        self.asked.append(f"typed: {title}")
        return self.yes

    def inform(self, parent: object, title: str, text: str, **kwargs: Any) -> None:
        self.told.append((title, text))


def accept_editor(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(editor: ScenarioEditor) -> int:
        editor._accept()
        return int(editor.result())

    monkeypatch.setattr(ScenarioEditor, "exec", run)


def test_duplicate_makes_an_independent_copy(
    window: MainWindow,
    ctx: AppContext,
    two_scenarios: tuple[Scenario, Scenario],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cable, _ = two_scenarios
    accept_editor(monkeypatch)
    window.scenarios.duplicate(cable)
    copies = [s for s in ctx.db.scenarios.list() if s.title == "Cabo (cópia)"]
    assert len(copies) == 1
    assert copies[0].id != cable.id
    assert copies[0].plan_down_mbps == cable.plan_down_mbps
    assert ctx.db.runs.select(scenario_id=copies[0].id) == []


def test_archiving_the_active_scenario(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    cable, _ = two_scenarios
    window.scenarios.set_archived(cable, True)
    assert ctx.config.active_scenario is None
    assert cable.id not in {s.id for s in ctx.db.scenarios.list()}
    assert len(ctx.db.runs.select(scenario_id=cable.id)) == 5  # archived, not deleted
    window.scenarios.show_archived.setChecked(True)
    archived = ctx.db.scenarios.get(cable.id)
    assert archived is not None and archived.archived
    window.scenarios.set_archived(archived, False)
    assert cable.id in {s.id for s in ctx.db.scenarios.list()}


@pytest.mark.parametrize("yes", [False, True], ids=["kept", "deleted"])
def test_deleting_asks_for_the_word(
    window: MainWindow,
    ctx: AppContext,
    two_scenarios: tuple[Scenario, Scenario],
    monkeypatch: pytest.MonkeyPatch,
    yes: bool,
) -> None:
    cable, _ = two_scenarios
    answers = Answers(monkeypatch, yes=yes)
    window.scenarios.delete(cable, 5)
    assert answers.asked == ["typed: Excluir “Cabo”?"]
    assert (ctx.db.scenarios.get(cable.id) is None) is yes
    assert (ctx.db.runs.select(scenario_id=cable.id) == []) is yes
    assert (ctx.config.active_scenario is None) is yes


def test_an_empty_scenario_needs_only_a_click(
    window: MainWindow, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.factories import make_scenario

    empty = make_scenario(title="Vazio")
    ctx.db.scenarios.add(empty)
    answers = Answers(monkeypatch, yes=True)
    window.scenarios.delete(empty, 0)
    assert answers.asked == ["Excluir “Vazio”?"]
    assert ctx.db.scenarios.get(empty.id) is None


def provider_radios(window: MainWindow) -> dict[str, QRadioButton]:
    found = window.settings.findChildren(QRadioButton)
    return {str(r.property("provider")): r for r in found if r.property("provider")}


@pytest.mark.parametrize("yes", [False, True], ids=["refused", "accepted"])
def test_ndt7_needs_consent(
    window: MainWindow, ctx: AppContext, monkeypatch: pytest.MonkeyPatch, yes: bool
) -> None:
    answers = Answers(monkeypatch, yes=yes)
    window.show_screen("settings")
    radios = provider_radios(window)
    radios["ndt7"].setChecked(True)
    assert answers.asked == ["Usar o NDT7 do M-Lab?"]
    assert ctx.config.provider == ("ndt7" if yes else "cloudflare")
    assert ctx.config.ndt7_consent is yes
    assert radios["cloudflare"].isChecked() is not yes


def fake_files(monkeypatch: pytest.MonkeyPatch, **answers: object) -> None:
    """Replace the file dialogs with fixed answers, e.g. ``getSaveFileName=(path, "")``."""

    def answer(value: object) -> Any:
        return lambda *args, **kwargs: value

    fake = SimpleNamespace(**{name: answer(value) for name, value in answers.items()})
    monkeypatch.setattr(settings_page, "QFileDialog", fake)


def test_export_then_import(
    window: MainWindow,
    ctx: AppContext,
    two_scenarios: tuple[Scenario, Scenario],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    answers = Answers(monkeypatch, yes=True)
    target = tmp_path / "backup"  # the extension is added
    fake_files(
        monkeypatch,
        getSaveFileName=(str(target), ""),
        getOpenFileName=(str(target.with_suffix(".ispbench")), ""),
    )
    window.settings._export()
    assert target.with_suffix(".ispbench").exists()
    assert window.toast.text.text() == "10 medições de 2 cenários em backup.ispbench"
    window.settings._import()
    said = "0 medições novas (10 já existiam), 0 cenários novos."
    assert window.toast.text.text() == said and not answers.told


def test_a_damaged_file_is_refused(
    window: MainWindow, ctx: AppContext, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    answers = Answers(monkeypatch, yes=True)
    bad = tmp_path / "bad.ispbench"
    bad.write_bytes(b"not a zip")
    fake_files(monkeypatch, getOpenFileName=(str(bad), ""))
    window.settings._import()
    assert answers.told[-1][0] == "Arquivo recusado"
    assert ctx.db.scenarios.count() == 0


def test_import_from_the_old_tool(
    window: MainWindow, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers = Answers(monkeypatch, yes=True)
    files = sorted(str(p) for p in LEGACY.glob("Dataset_*.jsonl"))
    fake_files(monkeypatch, getOpenFileNames=(files, ""))
    window.settings._import_legacy()
    assert answers.told[-1][0] == "Importado"
    assert len(ctx.db.runs.select()) > 0


def test_erase_everything(
    window: MainWindow,
    ctx: AppContext,
    two_scenarios: tuple[Scenario, Scenario],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backups = ctx.db_path.parent / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    (backups / "before-v2.db").write_bytes(b"old copy")
    Answers(monkeypatch, yes=False)
    window.settings._erase()
    assert ctx.db.scenarios.count() == 2
    answers = Answers(monkeypatch, yes=True)
    window.settings._erase()
    assert answers.asked == ["typed: Apagar todos os seus dados?"]
    assert ctx.db.scenarios.count() == 0
    assert ctx.db.runs.select() == []
    assert ctx.db.conn.execute("SELECT count(*) FROM run_private").fetchone()[0] == 0
    assert not backups.exists()
    assert ctx.config.active_scenario is None


def test_check_and_copy_the_diagnostics(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    Answers(monkeypatch, yes=True)
    window.show_screen("settings")
    window.settings._check()
    assert "Banco de dados" in window.settings.checks.text()
    window.settings._copy()
    clipboard = QGuiApplication.clipboard()
    assert clipboard is not None
    data = json.loads(clipboard.text())
    assert data["database"] >= 1
    assert "checks" in data


def test_the_warning_is_never_cut_off(
    window: MainWindow, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx.db.plans.save(draw_home())
    cut: list[str] = []

    def look() -> None:
        dialog = next(w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog))
        words = dialog.findChildren(QLabel)
        assert len(words) == 3
        cut.extend(w.text() for w in words if w.height() < w.heightForWidth(w.width()))
        dialog.reject()

    QTimer.singleShot(0, look)
    window.settings._erase()
    assert cut == []
    assert len(ctx.db.plans.list()) == 1  # it was called off


def test_typed_confirmation_needs_the_exact_word(qtbot: QtBot) -> None:
    parent = QWidget()
    qtbot.addWidget(parent)
    seen: list[bool] = []

    def answer() -> None:
        dialog = next(w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog))
        field = dialog.findChild(QLineEdit)
        go = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Apagar tudo")
        assert field is not None
        field.setText("apaga")
        seen.append(go.isEnabled())
        field.setText("apagar")
        seen.append(go.isEnabled())
        go.click()

    QTimer.singleShot(0, answer)
    ok = dialogs.confirm_typed(parent, "Apagar?", "Texto", "apagar", "Apagar tudo")
    assert seen == [False, True]
    assert ok
