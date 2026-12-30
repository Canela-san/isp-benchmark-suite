"""A hand over the drawing board: it moves, clicks and pulls at places of the home, in meters."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from ispbench.gui.plan.canvas import PlanCanvas

At = tuple[float, float]
NONE = Qt.KeyboardModifier.NoModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
CTRL = Qt.KeyboardModifier.ControlModifier
ALT = Qt.KeyboardModifier.AltModifier


class Hand:
    def __init__(self, canvas: PlanCanvas) -> None:
        self.canvas = canvas

    def _send(self, kind: QEvent.Type, at: At, keys: Qt.KeyboardModifier, *,
              down: bool = True) -> None:  # fmt: skip
        place = self.canvas.to_screen(at)
        left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
        moving = kind == QEvent.Type.MouseMove
        event = QMouseEvent(
            kind, place, QPointF(self.canvas.mapToGlobal(place.toPoint())),
            none if moving else left,
            left if down and kind != QEvent.Type.MouseButtonRelease else none, keys,
        )  # fmt: skip
        QApplication.sendEvent(self.canvas, event)

    def over(self, at: At, keys: Qt.KeyboardModifier = NONE) -> None:
        self._send(QEvent.Type.MouseMove, at, keys, down=False)

    def click(self, at: At, keys: Qt.KeyboardModifier = NONE) -> None:
        self.over(at, keys)
        self._send(QEvent.Type.MouseButtonPress, at, keys)
        self._send(QEvent.Type.MouseButtonRelease, at, keys)

    def twice(self, at: At) -> None:
        self.click(at)
        self._send(QEvent.Type.MouseButtonDblClick, at, NONE)
        self._send(QEvent.Type.MouseButtonRelease, at, NONE)

    def drag(self, path: Sequence[At], keys: Qt.KeyboardModifier = NONE) -> None:
        self.over(path[0], keys)
        self._send(QEvent.Type.MouseButtonPress, path[0], keys)
        for at in path[1:]:
            self._send(QEvent.Type.MouseMove, at, keys)
        self._send(QEvent.Type.MouseButtonRelease, path[-1], keys)

    def write(self, text: str, *, enter: bool = True) -> None:
        """As on the keyboard: to whatever is listening."""
        for letter in text:
            QTest.keyClick(self._listening(), letter)
        if enter:
            QTest.keyClick(self._listening(), Qt.Key.Key_Return)

    def key(self, key: Qt.Key, keys: Qt.KeyboardModifier = NONE) -> None:
        QTest.keyClick(self._listening(), key, keys)

    def hold(self, key: Qt.Key, text: str, *, down: bool) -> None:
        kind = QEvent.Type.KeyPress if down else QEvent.Type.KeyRelease
        QApplication.sendEvent(self.canvas, QKeyEvent(kind, key, NONE, text))

    def _listening(self) -> QWidget:
        """Without a window in front Qt gives the focus to nobody: the open field has it."""
        canvas = self.canvas
        if canvas.naming.isVisible():
            return canvas.naming.field
        if canvas.entry.isVisible():
            fields = canvas.entry.fields
            focused = canvas.window().focusWidget()
            typed = next((f for f in fields if f is focused), None)
            if typed is not None:
                return typed
        return canvas
