"""Going back to a copy from the settings, seeing what each one has."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QLabel, QPushButton

from ispbench.domain import Scenario
from ispbench.gui import dialogs
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages import settings as settings_module
from ispbench.gui.pages.copies_dialog import CopiesDialog
from ispbench.storage import copies
from ispbench.storage.copies import Kind

pytestmark = pytest.mark.gui


def test_go_back_to_a_copy(
    window: MainWindow,
    ctx: AppContext,
    two_scenarios: tuple[Scenario, Scenario],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copies.make(ctx.db.conn, ctx.db.copies_folder, Kind.AUTO)
    cable, _ = two_scenarios
    ctx.db.scenarios.delete(cable.id)
    ctx.data_changed.emit()
    assert ctx.db.runs.count() == 5

    offered: list[str] = []

    def pick(dialog: CopiesDialog) -> int:
        assert not dialog.accept_button.isEnabled()
        offered.extend(label.text() for label in dialog.findChildren(QLabel))
        dialog.group.buttons()[0].setChecked(True)
        assert dialog.accept_button.isEnabled()
        return int(CopiesDialog.DialogCode.Accepted)

    told: list[str] = []
    monkeypatch.setattr(CopiesDialog, "exec", pick)
    monkeypatch.setattr(dialogs, "inform", lambda _parent, _title, text, **_: told.append(text))
    window.show_screen("settings")
    page = window.settings
    assert isinstance(page, settings_module.SettingsPage)
    [back] = [b for b in page.findChildren(QPushButton) if b.text() == "Voltar a uma cópia…"]
    back.click()

    assert any(text.startswith("10 medições, a última em") for text in offered)
    assert ctx.db.runs.count() == 10
    assert ctx.db.scenarios.get(cable.id) is not None
    assert told == ["O app voltou a ter 10 medições. O que havia antes também ficou guardado como "
                    "cópia."]  # fmt: skip
    assert {c.kind for c in copies.copies(ctx.db.copies_folder)} == {Kind.AUTO, Kind.UNDO}
