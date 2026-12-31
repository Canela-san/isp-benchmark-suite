"""Short notices at the foot of the window (docs/plano/13): what was saved or thrown away, with
"Desfazer" when it can be. They leave by themselves and take no click."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QPropertyAnimation, Qt, QTimer
from PySide6.QtWidgets import QFrame, QGraphicsOpacityEffect, QWidget

from ispbench.gui.motion import FADE_MS, moves
from ispbench.gui.widgets import announce, button, label, row
from ispbench.i18n import tr

SHOWN_MS = 5000
WITH_ACTION_MS = 9000


@dataclass(frozen=True, slots=True)
class Said:
    text: str
    action: str = ""
    run: Callable[[], object] | None = None


class Toast(QFrame):
    """One at a time: the newest takes the place of the one before."""

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.setProperty("role", "toast")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.text = label("", wrap=False)
        self.act = button("", "toast")
        self.act.clicked.connect(self._run)
        line = row(self.text, self.act, spacing=14)
        line.setContentsMargins(18, 10, 12, 10)
        self.setLayout(line)
        self._run_it: Callable[[], object] | None = None
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self._leave)
        self._effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._effect)
        self._fade = QPropertyAnimation(self._effect, b"opacity", self)
        self._fade.setDuration(FADE_MS)
        self._fade.finished.connect(self._faded)
        window.installEventFilter(self)
        self.hide()

    def say(self, said: Said) -> None:
        self.text.setText(said.text)
        self.setAccessibleName(said.text)
        announce(self, said.text)
        self._run_it = said.run
        self.act.setVisible(said.run is not None)
        self.act.setText(said.action or tr("Desfazer"))
        self.act.setAccessibleName(self.act.text())
        self.place()
        self.show()
        self.raise_()
        self._to(1.0)
        self._timer.start(WITH_ACTION_MS if said.run else SHOWN_MS)

    def _to(self, opacity: float) -> None:
        self._fade.stop()
        if not moves():
            self._effect.setOpacity(opacity)
            self._faded()
            return
        self._fade.setStartValue(self._effect.opacity() if self.isVisible() else 0.0)
        self._fade.setEndValue(opacity)
        self._fade.start()

    def _faded(self) -> None:
        if self._effect.opacity() < 0.05:
            self.hide()

    def _leave(self) -> None:
        if self.underMouse() or self.act.hasFocus():
            self._timer.start(SHOWN_MS)  # somebody is about to click
        else:
            self._to(0.0)

    def _run(self) -> None:
        run, self._run_it = self._run_it, None
        self._timer.stop()
        self.hide()
        if run is not None:
            run()

    def place(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        self.text.setWordWrap(False)
        self.adjustSize()
        most = parent.width() - 48
        if self.width() > most:
            self.text.setWordWrap(True)
            self.setFixedWidth(most)
            self.adjustSize()
        left = max(24, (parent.width() - self.width()) // 2)
        self.move(left, parent.height() - self.height() - 24)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt
        if event.type() is QEvent.Type.Resize and self.isVisible():
            self.place()
        return super().eventFilter(watched, event)


__all__ = ["Said", "Toast"]
