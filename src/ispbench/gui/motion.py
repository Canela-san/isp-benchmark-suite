"""One screen giving place to the next, in a moment (docs/plano/13, 13.5). Only two pictures are
blended: the screens themselves are drawn once, so it is smooth on a slow computer too."""

from __future__ import annotations

import os

from PySide6.QtCore import QEasingCurve, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QPainter, QPaintEvent, QPixmap
from PySide6.QtWidgets import QStackedWidget, QWidget


def moves() -> bool:
    """Whether to animate: the person, or whoever runs the tests, may not want it."""
    return os.environ.get("ISPBENCH_MOTION", "1") != "0" and _wanted[0]


_wanted = [True]


def set_motion(on: bool) -> None:
    _wanted[0] = on


FADE_MS = 140


class _Veil(QWidget):
    """The picture of the old screen over the new one, fading. A click goes through it."""

    def __init__(self, stack: QStackedWidget) -> None:
        super().__init__(stack)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.before = stack.grab()
        self.after: QPixmap | None = None
        self.fade = QVariantAnimation(self)
        self.fade.setDuration(FADE_MS)
        self.fade.setStartValue(0.0)
        self.fade.setEndValue(1.0)
        self.fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.fade.valueChanged.connect(lambda _: self.update())
        self.fade.finished.connect(self.deleteLater)
        self.setGeometry(stack.rect())

    def start(self) -> None:
        stack = self.parentWidget()
        assert isinstance(stack, QStackedWidget)  # noqa: S101 - for the type checker
        now = stack.currentWidget()
        if now is None or not stack.isVisible() or stack.size() != self.size():
            self.deleteLater()
            return
        self.after = now.grab()
        self.fade.start()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        painter = QPainter(self)
        if self.after is None:
            painter.drawPixmap(0, 0, self.before)
            return
        painter.drawPixmap(0, 0, self.after)
        painter.setOpacity(1.0 - float(self.fade.currentValue()))
        painter.drawPixmap(0, 0, self.before)


def show(stack: QStackedWidget, widget: QWidget) -> None:
    """``setCurrentWidget``, with the old one fading away."""
    if stack.currentWidget() is widget:
        return
    for old in stack.findChildren(_Veil):
        old.deleteLater()  # another click, before the first one was over
    veil = _Veil(stack) if moves() and stack.isVisible() else None
    stack.setCurrentWidget(widget)
    if veil is not None:
        veil.show()
        veil.raise_()
        QTimer.singleShot(0, veil, veil.start)  # once the new screen has its size


__all__ = ["FADE_MS", "moves", "set_motion", "show"]
