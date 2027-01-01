"""Dialogs: a chart as a table, questions before destructive actions, file pickers."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from functools import partial

from PySide6.QtCore import QDate, QDateTime, Qt, QTime
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ispbench.domain.clock import format_utc
from ispbench.gui import icons, theme
from ispbench.gui.widgets import DateBox, Sheet, button, label, row, within_screen
from ispbench.i18n import tr


class TableDialog(QDialog):
    """Every chart has a "ver como tabela" (6.7): the same numbers, readable by a screen reader."""

    def __init__(
        self, title: str, head: Sequence[str], rows: Sequence[Sequence[str]], parent: QWidget
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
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
        columns = table.horizontalHeader()
        columns.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        columns.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        columns.setStretchLastSection(True)
        # As tall as the rows ask for, up to a comfortable height; as wide as the headers.
        wide = sum(columns.sectionSizeHint(c) for c in range(len(head)))
        within_screen(self, max(480, min(900, wide + 80)), min(560, 190 + 34 * max(1, len(rows))))
        table.setAccessibleName(title)
        layout.addWidget(table, 1)
        layout.addLayout(row(None, button(tr("Fechar"), on_click=self.reject)))


def show_table(parent: QWidget, title: str, chart: object) -> None:
    rows = getattr(chart, "rows", None)
    if rows is None:
        return
    head, body = rows()
    TableDialog(title, head, body, parent).exec()


def show_rows(
    parent: QWidget, title: str, head: Sequence[str], rows: Sequence[Sequence[str]]
) -> None:
    TableDialog(title, head, rows, parent).exec()


def edit_lines(
    parent: QWidget,
    title: str,
    text: str,
    lines: Sequence[str],
    usual: Sequence[str],
    problem: Callable[[list[str]], str],
) -> list[str] | None:
    """A short list to write by hand, one in each line. ``problem`` says what is wrong with it, or
    nothing; ``usual`` is what a button brings back."""
    dialog = Sheet(parent, title, level="h3", spacing=12)
    layout = dialog.body
    layout.addWidget(label(text, "muted"))
    editor = QPlainTextEdit("\n".join(lines))
    editor.setAccessibleName(title)
    editor.setAccessibleDescription(text)
    editor.setTabChangesFocus(True)
    editor.setMinimumSize(420, 190)
    layout.addWidget(editor, 1)
    wrong = label("", "error")
    layout.addWidget(wrong)
    save = button(tr("Guardar"), "primary", on_click=dialog.accept)
    save.setDefault(True)

    def written() -> list[str]:
        return [line.strip() for line in editor.toPlainText().splitlines() if line.strip()]

    def check() -> None:
        found = problem(written())
        wrong.setText(found)
        wrong.setVisible(bool(found))
        save.setEnabled(not found)

    editor.textChanged.connect(check)
    check()
    back = button(
        tr("Voltar à lista de sempre"),
        "ghost",
        on_click=lambda: editor.setPlainText("\n".join(usual)),
    )
    dialog.buttons(back, None, button(tr("Cancelar"), on_click=dialog.reject), save)
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    found = written()
    dialog.deleteLater()
    return found if accepted else None


def ask(
    parent: QWidget,
    title: str,
    text: str,
    choices: Sequence[tuple[str, str | None]],
    *,
    icon_name: str = "info",
    tone: str = "text_muted",
) -> int | None:
    """A question or a notice in the app's own look: the index of the button clicked, or ``None``
    if the person closed it. ``choices`` are ``(text, kind)``; the last one has the focus, so
    Enter never does something destructive."""
    tokens = theme.current()
    dialog = Sheet(parent, title, width=460, heading="")
    dialog.setAccessibleDescription(text)
    picture = QLabel()
    picture.setPixmap(icons.pixmap(icon_name, getattr(tokens, tone), 26))
    texts = QVBoxLayout()
    texts.setSpacing(6)
    texts.addWidget(label(title, "h3"))
    if text:
        texts.addWidget(label(text, selectable=True))
    texts.addStretch(1)
    top = QHBoxLayout()
    top.setSpacing(16)
    top.addWidget(picture, 0, Qt.AlignmentFlag.AlignTop)
    top.addLayout(texts, 1)
    dialog.body.addLayout(top)
    clicked: list[int] = []

    def choose(index: int) -> None:
        clicked.append(index)
        dialog.accept()

    dialog.buttons(None)
    for index, (name, kind) in enumerate(choices):
        choice = button(name, kind, on_click=partial(choose, index), tokens=tokens)
        choice.setAutoDefault(True)
        dialog.buttons(choice)
    # Only now the buttons belong to the dialog: focus given before would not stick.
    choice.setDefault(True)
    choice.setFocus()
    dialog.exec()
    dialog.deleteLater()
    return clicked[0] if clicked else None


def ask_text(
    parent: QWidget, title: str, text: str, value: str, action: str, *, most: int = 60
) -> str | None:
    """One thing to write. ``None`` when the person gives up."""
    dialog = Sheet(parent, title, width=440, level="h3", spacing=12)
    dialog.setAccessibleDescription(text)
    layout = dialog.body
    if text:
        layout.addWidget(label(text, "muted"))
    field = QLineEdit(value)
    field.setAccessibleName(title)
    field.setMaxLength(most)
    field.selectAll()
    layout.addWidget(field)
    ok = button(action, "primary", on_click=dialog.accept)
    ok.setDefault(True)
    dialog.buttons(None, button(tr("Cancelar"), on_click=dialog.reject), ok)
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    written = field.text().strip()
    dialog.deleteLater()
    return written if accepted else None


def ask_when(parent: QWidget, title: str, text: str, action: str) -> str | None:
    """A moment, in UTC. ``None`` when the person gives up."""
    dialog = Sheet(parent, title, width=440, level="h3", spacing=12)
    dialog.setAccessibleDescription(text)
    layout = dialog.body
    layout.addWidget(label(text, "muted"))
    when = DateBox(theme.current())
    when.setAccessibleName(title)
    when.setMaximumDateTime(QDateTime.currentDateTime())
    when.setDateTime(QDateTime(QDate.currentDate(), QTime(0, 0)))
    layout.addWidget(when)
    ok = button(action, "primary", on_click=dialog.accept)
    ok.setDefault(True)
    dialog.buttons(None, button(tr("Cancelar"), on_click=dialog.reject), ok)
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    moment = datetime.fromtimestamp(when.dateTime().toSecsSinceEpoch(), UTC)
    dialog.deleteLater()
    return format_utc(moment) if accepted else None


def confirm(
    parent: QWidget, title: str, text: str, action: str, *, destructive: bool = False
) -> bool:
    kind = "danger" if destructive else "primary"
    icon_name, tone = (
        ("circle-exclamation-point", "error") if destructive else ("circle-question-mark", "info")
    )
    choices = [(action, kind), (tr("Cancelar"), None)]
    return ask(parent, title, text, choices, icon_name=icon_name, tone=tone) == 0


def confirm_typed(
    parent: QWidget, title: str, text: str, word: str, action: str, choice: QWidget | None = None
) -> bool:
    """For what cannot be undone: the person types a word to confirm. ``choice`` is something else
    to decide before that."""
    dialog = Sheet(parent, title, width=480, level="h3", spacing=10)
    layout = dialog.body
    layout.addWidget(label(text))
    if choice is not None:
        layout.addWidget(choice)
    layout.addWidget(label(tr("Para confirmar, digite {word}:").format(word=word), "muted"))
    field = QLineEdit()
    field.setAccessibleName(tr("Palavra de confirmação"))
    layout.addWidget(field)
    ok = button(action, "danger", on_click=dialog.accept)
    ok.setEnabled(False)
    field.textChanged.connect(lambda text: ok.setEnabled(text.strip().lower() == word.lower()))
    dialog.buttons(None, button(tr("Cancelar"), on_click=dialog.reject), ok)
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    dialog.deleteLater()
    return accepted


def inform(parent: QWidget, title: str, text: str, *, error: bool = False) -> None:
    icon_name, tone = ("circle-x", "error") if error else ("circle-check", "ok")
    ask(parent, title, text, [(tr("OK"), None)], icon_name=icon_name, tone=tone)
