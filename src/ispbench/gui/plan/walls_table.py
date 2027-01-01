"""Every wall in a table, to read and to change without the drawing: with the keyboard alone, or
by whoever listens to the screen instead of looking at it."""

from __future__ import annotations

from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from ispbench.domain import plan_edit as edit
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import Wall
from ispbench.gui.plan import names
from ispbench.gui.plan.draft import Draft
from ispbench.gui.plan.panel import LengthField
from ispbench.gui.widgets import Combo, button, label, row, within_screen
from ispbench.i18n import tr


class WallsDialog(QDialog):
    def __init__(self, parent: QWidget, draft: Draft) -> None:
        super().__init__(parent)
        self.draft = draft
        self.setWindowTitle(tr("Paredes"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)
        layout.addWidget(label(tr("Paredes"), "h3"))
        layout.addWidget(label(
            tr("Mude o comprimento, a espessura ou o material aqui mesmo. O resto da casa se "
               "ajusta como no desenho."), "muted",
        ))  # fmt: skip
        self.table = QTableWidget(0, 5)
        self.table.setAccessibleName(tr("Paredes"))
        self.table.setHorizontalHeaderLabels(
            [tr("Onde"), tr("Comprimento"), tr("Espessura"), tr("Material"),
             tr("Portas e janelas")]
        )  # fmt: skip
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setDefaultSectionSize(54)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.currentCellChanged.connect(self._point_at)
        layout.addWidget(self.table, 1)
        undo = button(tr("Desfazer"), on_click=draft.undo)
        close = button(tr("Fechar"), "primary", on_click=self.accept)
        close.setAutoDefault(False)
        undo.setAutoDefault(False)
        layout.addLayout(row(undo, None, close))
        within_screen(self, 860, 560)
        draft.changed.connect(self.fill)
        self.finished.connect(lambda _: draft.changed.disconnect(self.fill))
        self.fill()

    def fill(self) -> None:
        floor, table = self.draft.floor, self.table
        at = table.currentRow()
        table.blockSignals(True)
        table.setRowCount(0)
        for index, wall in enumerate(floor.walls):
            table.insertRow(index)
            where = QTableWidgetItem(names.wall_between(floor, wall))
            where.setData(Qt.ItemDataRole.UserRole, wall.id)
            table.setItem(index, 0, where)
            size = shapes.clear_length(floor, wall, self.draft.plan.measure)
            length = LengthField(tr("Comprimento da parede {n}").format(n=index + 1), size)
            length.given.connect(partial(self._stretch, wall))
            table.setCellWidget(index, 1, length)
            thick = LengthField(tr("Espessura da parede {n}").format(n=index + 1), wall.thick,
                                unit="cm")  # fmt: skip
            thick.given.connect(partial(self._thick, wall))
            table.setCellWidget(index, 2, thick)
            material = Combo()
            material.setAccessibleName(tr("Material da parede {n}").format(n=index + 1))
            for key, name, _ in names.MATERIALS:
                material.addItem(tr(name), key)
            material.setCurrentIndex(max(0, material.findData(wall.material)))
            material.activated.connect(partial(self._made_of, wall, material))
            table.setCellWidget(index, 3, material)
            held = [names.opening_name(o) for o in floor.openings if o.wall == wall.id]
            table.setItem(index, 4, QTableWidgetItem(", ".join(held)))
        for column, width in enumerate((280, 130, 110, 200)):
            table.setColumnWidth(column, width)
        table.blockSignals(False)
        if at >= 0:
            table.setCurrentCell(min(at, table.rowCount() - 1), 0)

    def _point_at(self, line: int, *_: int) -> None:
        """The wall of the line in hand is the one chosen on the drawing."""
        item = self.table.item(line, 0)
        if item is not None:
            self.draft.choose({str(item.data(Qt.ItemDataRole.UserRole))})

    def _stretch(self, wall: Wall, size: int) -> None:
        keys, plan = self.draft.keys, self.draft.plan
        now = shapes.clear_length(self.draft.floor, wall, plan.measure)
        self.draft.do(edit.with_length(self.draft.floor, [wall.id], size, measure=plan.measure,
                                       end=keys.end, push=keys.push, now=now))  # fmt: skip

    def _thick(self, wall: Wall, size: int) -> None:
        self.draft.do(edit.changed(self.draft.floor, {wall.id}, thick=size))

    def _made_of(self, wall: Wall, combo: Combo, _: int) -> None:
        self.draft.do(edit.changed(self.draft.floor, {wall.id}, material=str(combo.currentData())))


__all__ = ["WallsDialog"]
