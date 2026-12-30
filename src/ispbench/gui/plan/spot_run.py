"""A quick measurement at one place of the home, and what it is doing now, in words."""

from __future__ import annotations

import time
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from ispbench import textfmt
from ispbench.gui.measure import MeasureProcess, failure_text
from ispbench.i18n import tr

USUAL_S = 20.0


class SpotRun(QObject):
    said = Signal()
    """There is something else to show: ``text`` or ``part``."""
    ended = Signal(bool, str)
    """Whether there is a result, and what to say when there is not."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.process = MeasureProcess()
        self.process.progress.connect(self._event)
        self.process.ended.connect(self._ended)
        self.text = ""
        self.part = 0.0
        self.closed = False
        self._started = 0.0
        self._planned = USUAL_S
        self._clock = QTimer(self, interval=200)
        self._clock.timeout.connect(self._tick)

    @property
    def running(self) -> bool:
        return self.process.running

    def start(self, arguments: list[str]) -> None:
        """Raises ``OSError`` when it cannot begin."""
        self.process.start(arguments)
        self.text, self.part = tr("Preparando…"), 0.0
        self._started = time.monotonic()
        self._clock.start()

    def cancel(self) -> None:
        self.process.cancel()

    def close(self) -> None:
        """The window goes away. What was measured until now is kept."""
        self.closed = True
        self._clock.stop()
        self.process.cancel()

    def _tick(self) -> None:
        self.part = min(0.98, (time.monotonic() - self._started) / max(1.0, self._planned))
        self.said.emit()

    def _event(self, event: dict[str, Any]) -> None:
        kind = event.get("event")
        if kind == "run_started":
            self._planned = float(event.get("planned_s") or self._planned)
        elif kind == "phase_started":
            self.text = {
                "idle": tr("Vendo a resposta do roteador e da internet…"),
                "download": tr("Medindo o download…"),
                "upload": tr("Medindo o upload…"),
            }.get(str(event.get("phase")), self.text)
        elif kind == "throughput" and event.get("mbps") is not None:
            down = event.get("direction") == "download"
            text = tr("Download agora: {speed}") if down else tr("Upload agora: {speed}")
            self.text = text.format(speed=textfmt.mbps(event["mbps"]))
        else:
            return
        if not self.closed:
            self.said.emit()

    def _ended(self, code: int, errors: str) -> None:
        if self.closed:
            return
        self._clock.stop()
        status = self.process.status
        if status in ("ok", "partial"):
            self.ended.emit(True, "")
        elif status == "failed":
            self.ended.emit(False, tr("A internet não respondeu aqui."))
        else:
            self.ended.emit(False, failure_text(code, errors) if status is None else "")


__all__ = ["USUAL_S", "SpotRun"]
