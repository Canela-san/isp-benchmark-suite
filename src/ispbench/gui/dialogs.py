"""Dialogs: a chart as a table, questions before destructive actions, file pickers."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ispbench.gui.widgets import label
from ispbench.i18n import tr


class TableDialog(QDialog):
    """Every chart has a "ver como tabela" (6.7): the same numbers, readable by a screen reader."""

    def __init__(
        self, title: str, head: Sequence[str], rows: Sequence[Sequence[str]], parent: QWidget
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(640, 460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.addWidget(label(title, "h3"))
        model = QStandardItemModel(len(rows), len(head), self)
        model.setHorizontalHeaderLabels(list(head))
        for r, values in enumerate(rows):
            for c, value in enumerate(values):
                item = QStandardItem(value)
                item.setEditable(False)
                model.setItem(r, c, item)
        table = QTableView()
        table.setModel(model)
        table.setAlternatingRowColors(True)
        table.verticalHeader().hide()
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setAccessibleName(title)
        layout.addWidget(table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText(tr("Fechar"))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


def show_table(parent: QWidget, title: str, chart: object) -> None:
    rows = getattr(chart, "rows", None)
    if rows is None:
        return
    head, body = rows()
    TableDialog(title, head, body, parent).exec()


def confirm(
    parent: QWidget, title: str, text: str, action: str, *, destructive: bool = False
) -> bool:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(f"<b>{title}</b>")
    box.setInformativeText(text)
    box.setIcon(QMessageBox.Icon.Warning if destructive else QMessageBox.Icon.Question)
    yes = box.addButton(action, QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton(tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return box.clickedButton() is yes


def confirm_typed(parent: QWidget, title: str, text: str, word: str, action: str) -> bool:
    """For what cannot be undone: the person types a word to confirm."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(20, 20, 20, 16)
    layout.setSpacing(10)
    layout.addWidget(label(title, "h3"))
    layout.addWidget(label(text))
    layout.addWidget(label(tr("Para confirmar, digite {word}:").format(word=word), "muted"))
    field = QLineEdit()
    field.setAccessibleName(tr("Palavra de confirmação"))
    layout.addWidget(field)
    buttons = QDialogButtonBox()
    ok = buttons.addButton(action, QDialogButtonBox.ButtonRole.AcceptRole)
    ok.setProperty("kind", "danger")
    ok.setEnabled(False)
    buttons.addButton(tr("Cancelar"), QDialogButtonBox.ButtonRole.RejectRole)
    field.textChanged.connect(lambda text: ok.setEnabled(text.strip().lower() == word.lower()))
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.resize(440, 220)
    return dialog.exec() == QDialog.DialogCode.Accepted


def inform(parent: QWidget, title: str, text: str, *, error: bool = False) -> None:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(f"<b>{title}</b>")
    box.setInformativeText(text)
    box.setTextFormat(Qt.TextFormat.RichText)
    box.setIcon(QMessageBox.Icon.Critical if error else QMessageBox.Icon.Information)
    box.addButton(tr("OK"), QMessageBox.ButtonRole.AcceptRole)
    box.exec()
