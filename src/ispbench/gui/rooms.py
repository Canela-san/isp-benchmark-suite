"""Where the computer is: the list of rooms, and the question when it is a new one. The home
screen, a result, the history, a campaign and the map all ask it the same way."""

from __future__ import annotations

from collections.abc import Sequence
from functools import partial

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDialog, QLineEdit, QVBoxLayout, QWidget

from ispbench.domain import Scenario
from ispbench.domain.floorplan import MAX_NAME
from ispbench.gui.context import AppContext
from ispbench.gui.widgets import NameCombo, button, grid, label, row
from ispbench.i18n import N_, tr
from ispbench.services import clean_room, known_rooms

COMMON = (
    N_("Sala"),
    N_("Quarto"),
    N_("Cozinha"),
    N_("Escritório"),
    N_("Banheiro"),
    N_("Corredor"),
    N_("Varanda"),
    N_("Quintal"),
)
NEW = "\0new"
"""No room has this name."""


class RoomDialog(QDialog):
    """Which room: a click on one already known or on a common one, or its name in writing."""

    def __init__(
        self, parent: QWidget, title: str, known: Sequence[str], *, can_clear: bool = False
    ) -> None:
        super().__init__(parent)
        self.known = list(known)
        self.room: str | None = None
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(14)
        layout.addWidget(label(title, "h3"))
        taken = {name.casefold() for name in known}
        others = [name for name in map(tr, COMMON) if name.casefold() not in taken]
        names = [*known, *others][: max(8, len(known))]
        choices = grid(4, 8)
        for index, name in enumerate(names):
            each = button(name, on_click=partial(self._choose, name))
            each.setAutoDefault(False)
            choices.addWidget(each, index // 4, index % 4)
        layout.addLayout(choices)
        self.name = QLineEdit()
        self.name.setMaxLength(MAX_NAME)
        self.name.setPlaceholderText(tr("Ou escreva outro, ex.: Quarto de hóspedes"))
        self.name.setAccessibleName(tr("Nome do cômodo"))
        self.name.textChanged.connect(self._typed)
        layout.addWidget(self.name)
        self.accept_button = button(tr("Usar este nome"), "primary", on_click=self._written)
        self.accept_button.setDefault(True)
        self.accept_button.setEnabled(False)
        clear = button(tr("Tirar o cômodo"), on_click=partial(self._choose, None))
        clear.setVisible(can_clear)
        layout.addLayout(
            row(clear, None, button(tr("Cancelar"), on_click=self.reject), self.accept_button)
        )
        self.setMinimumWidth(520)
        self.name.setFocus()

    def _typed(self, text: str) -> None:
        self.accept_button.setEnabled(clean_room(text) is not None)

    def _written(self) -> None:
        name = clean_room(self.name.text())
        if name is not None:
            # ``quarto`` is the ``Quarto`` already there.
            same = (k for k in self.known if k.casefold() == name.casefold())
            self._choose(next(same, name))

    def _choose(self, room: str | None) -> None:
        self.room = room
        self.accept()


def ask_room(
    parent: QWidget, title: str, known: Sequence[str], *, can_clear: bool = False
) -> tuple[bool, str | None]:
    """``(False, None)`` when the person gave up; ``(True, None)`` to take the room away."""
    dialog = RoomDialog(parent, title, known, can_clear=can_clear)
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    dialog.deleteLater()
    return accepted, dialog.room if accepted else None


class RoomCombo(NameCombo):
    """The rooms of a scenario, none of them, or a new one."""

    chosen = Signal(object)
    """The room the person picked, or ``None``."""

    def __init__(self, ctx: AppContext, *, on_dark: bool = False) -> None:
        super().__init__(on_dark=on_dark)
        self.ctx = ctx
        self._scenario: Scenario | None = None
        self._last: str | None = None
        self.setAccessibleName(tr("Em que cômodo o computador está"))
        self.activated.connect(self._activated)

    @property
    def room(self) -> str | None:
        return self._last

    def fill(self, scenario: Scenario | None, room: str | None) -> None:
        self._scenario = scenario
        self._last = room
        names = known_rooms(self.ctx.db, scenario) if scenario is not None else []
        if room is not None and room not in names:
            names.insert(0, room)
        self.blockSignals(True)
        self.clear()
        self.addItem(tr("Sem dizer o cômodo"), None)
        for name in names:
            self.addItem(name, name)
        self.addItem(tr("Outro cômodo…"), NEW)
        self._show(room)
        self.blockSignals(False)
        self.setToolTip(self.currentText())

    def _show(self, room: str | None) -> None:
        # ``findData(None)`` finds nothing: the first item is the one without a room.
        self.setCurrentIndex(0 if room is None else max(0, self.findData(room)))

    def _activated(self, index: int) -> None:
        value = self.itemData(index)
        if value == NEW:
            known = known_rooms(self.ctx.db, self._scenario) if self._scenario else []
            accepted, value = ask_room(self, tr("Em que cômodo você está?"), known)
            if not accepted or value is None:
                self._show(self._last)
                return
            self.fill(self._scenario, value)
        if value != self._last or index == self.count() - 1:
            self._last = value
            self.chosen.emit(value)


__all__ = ["RoomCombo", "RoomDialog", "ask_room"]
