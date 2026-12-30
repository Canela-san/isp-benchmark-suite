"""The small fields that open on the drawing itself: a length while a wall is being drawn, the name
of a room. What was understood is said before Enter."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QCompleter,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from ispbench.domain.plan_measures import read_angle, read_length
from ispbench.gui.plan.drawing import length_text
from ispbench.gui.widgets import label
from ispbench.i18n import tr

ENTER = (Qt.Key.Key_Return, Qt.Key.Key_Enter)


@dataclass(frozen=True, slots=True)
class Ask:
    """A field: what it is, and how much it is right now."""

    name: str
    now: str = ""
    angle: bool = False

    def read(self, text: str) -> float | int | None:
        return read_angle(text) if self.angle else read_length(text)

    def said(self, value: float) -> str:
        return f"{value:g}°".replace(".", ",") if self.angle else length_text(value)


class MeasureEntry(QFrame):
    """One or two numbers, beside the pointer."""

    given = Signal(object)
    """What was typed, one for each field; ``None`` for the ones left empty."""
    left = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setProperty("role", "entry")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.asks: tuple[Ask, ...] = ()
        self.fields: list[QLineEdit] = []
        self._line = QHBoxLayout()
        self._line.setSpacing(6)
        self.note = label("", "small", wrap=False)
        body = QVBoxLayout(self)
        body.setContentsMargins(8, 8, 8, 6)
        body.setSpacing(4)
        body.addLayout(self._line)
        body.addWidget(self.note)
        self.hide()

    @property
    def typing(self) -> bool:
        return any(f.text() for f in self.fields)

    def show_for(self, asks: Sequence[Ask], at: QPointF) -> None:
        """Beside ``at``; the numbers not typed follow the pointer."""
        if len(asks) != len(self.asks) or any(
            a.name != b.name for a, b in zip(asks, self.asks, strict=True)
        ):
            self._build(asks)
        self.asks = tuple(asks)
        for ask, each in zip(self.asks, self.fields, strict=True):
            each.setPlaceholderText(ask.now)
        self._say()
        if not self.typing or not self.isVisible():
            self._stand_by(at)
        self.show()
        self.raise_()

    def _build(self, asks: Sequence[Ask]) -> None:
        while (item := self._line.takeAt(0)) is not None:
            if (old := item.widget()) is not None:
                old.hide()
                old.deleteLater()
        self.fields = []
        for ask in asks:
            each = QLineEdit()
            each.setAccessibleName(ask.name)
            each.setToolTip(ask.name)
            each.setFixedWidth(64 if ask.angle else 96)
            each.setAlignment(Qt.AlignmentFlag.AlignCenter)
            each.textChanged.connect(self._say)
            each.installEventFilter(self)
            self._line.addWidget(each)
            self.fields.append(each)

    def _stand_by(self, at: QPointF) -> None:
        self.adjustSize()
        parent = self.parentWidget()
        if parent is None:
            return
        x, y = round(at.x()) + 18, round(at.y()) + 20
        if x + self.width() > parent.width() - 8:
            x = round(at.x()) - self.width() - 18
        if y + self.height() > parent.height() - 8:
            y = round(at.y()) - self.height() - 18
        self.move(QPoint(max(8, x), max(8, y)))

    def begin(self, text: str) -> None:
        """The first key was pressed on the drawing."""
        if self.fields:
            self.fields[0].setFocus()
            self.fields[0].setText(text)

    def _say(self) -> None:
        """What was understood of each field."""
        parts, wrong = [], False
        for ask, each in zip(self.asks, self.fields, strict=False):
            if not each.text():
                continue
            value = ask.read(each.text())
            wrong = wrong or value is None
            if value is not None:
                parts.append(ask.said(value))
        if wrong:
            text = tr("Não entendi esta medida")
        elif parts:
            text = " × ".join(parts) if len(parts) > 1 else f"= {parts[0]}"  # noqa: RUF001
        else:
            text = tr("Digite a medida")
        self.note.setText(text)
        if self.isVisible():
            self.adjustSize()

    def _give(self) -> None:
        values = []
        for ask, each in zip(self.asks, self.fields, strict=False):
            value = ask.read(each.text()) if each.text() else None
            if each.text() and value is None:
                each.setFocus()
                each.selectAll()
                return
            values.append(value)
        self.clear()
        self.given.emit(tuple(values))

    def clear(self) -> None:
        for each in self.fields:
            each.clear()

    def put_away(self) -> None:
        if self.isVisible():
            self.clear()
            self.hide()
            parent = self.parentWidget()
            if parent is not None and any(f.hasFocus() for f in self.fields):
                parent.setFocus()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt
        if isinstance(event, QKeyEvent) and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in ENTER:  # here, or it would go on to the drawing and end the wall
                self._give()
                return True
            if key == Qt.Key.Key_Escape:
                typed = self.typing
                self.clear()
                if (parent := self.parentWidget()) is not None:
                    parent.setFocus()
                if not typed:
                    self.left.emit()
                return True
            if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) and len(self.fields) > 1:
                other = 1 - self.fields.index(watched)  # type: ignore[arg-type]
                self.fields[other].setFocus()
                self.fields[other].selectAll()
                return True
        return super().eventFilter(watched, event)


class NameEntry(QFrame):
    """A name, written where it will be."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setProperty("role", "entry")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.title = QLabel()
        self.title.setProperty("role", "small")
        self.field = QLineEdit()
        self.field.setMinimumWidth(190)
        self.field.installEventFilter(self)
        body = QVBoxLayout(self)
        body.setContentsMargins(10, 8, 10, 10)
        body.setSpacing(4)
        body.addWidget(self.title)
        body.addWidget(self.field)
        self._then: Callable[[str], object] | None = None
        self.hide()

    def ask(
        self, title: str, at: QPointF, then: Callable[[str], object], *, text: str = "",
        known: Sequence[str] = (), most: int = 60,
    ) -> None:  # fmt: skip
        self.title.setText(title)
        self.field.setAccessibleName(title)
        self.field.setMaxLength(most)
        self.field.setText(text)
        self.field.selectAll()
        completer = QCompleter(list(known), self.field)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self.field.setCompleter(completer)
        self._then = then
        self.adjustSize()
        parent = self.parentWidget()
        if parent is not None:
            x = max(8, min(round(at.x() - self.width() / 2), parent.width() - self.width() - 8))
            y = max(8, min(round(at.y() - self.height() / 2), parent.height() - self.height() - 8))
            self.move(x, y)
        self.show()
        self.raise_()
        self.field.setFocus()

    def _give(self) -> None:
        then, text = self._then, self.field.text().strip()
        self.put_away()
        if then is not None:
            then(text)

    def put_away(self) -> None:
        self._then = None
        if self.isVisible():
            self.hide()
            if (parent := self.parentWidget()) is not None:
                parent.setFocus()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt
        if isinstance(event, QKeyEvent) and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self.put_away()
                return True
            if event.key() in ENTER:
                self._give()
                return True
        return super().eventFilter(watched, event)


__all__ = ["Ask", "MeasureEntry", "NameEntry"]
