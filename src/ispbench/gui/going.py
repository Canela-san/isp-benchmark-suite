"""The run of somebody else going on now: of a campaign, of the command line, or one that this app
left going when it closed. The app did not start it, and follows it by what it tells
(``ispbench.runner.live``)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from ispbench.gui.measure import THIS_APP
from ispbench.i18n import N_, tr
from ispbench.runner.live import Listener, Pace

IDLE_MS = 1000
"""A look is the reading of one small file."""
LIVE_MS = 250
DOING = {
    "prepare": N_("preparando"),
    "idle": N_("medindo a latência"),
    "stability": N_("medindo a latência"),
    "waiting": N_("esperando a internet ficar livre"),
    "speed": N_("medindo a velocidade"),
    "download": N_("medindo o download"),
    "upload": N_("medindo o upload"),
    "dns": N_("medindo o DNS"),
    "route": N_("traçando o caminho"),
    "micro": N_("procurando cortes curtos"),
    "services": N_("vendo os serviços"),
    "surroundings": N_("contando as redes em volta"),
}


@dataclass(frozen=True, slots=True)
class About:
    """What the run said of itself when it began."""

    campaign_id: str | None
    campaign: str | None
    scenario_id: str
    scenario: str
    room: str | None
    profile: str
    legs: int


@dataclass(frozen=True, slots=True)
class Over:
    about: About
    run_id: str | None
    """Of a test through several connections, the first: its result shows the others beside it."""
    status: str | None
    """``None`` when the process died without saying goodbye."""


class Going(QObject):
    began = Signal()
    told = Signal(list)
    """What the run said since the last time."""
    moved = Signal()
    """Once a second, and when the run goes to another part: the time left is another."""
    ended = Signal(object)

    def __init__(self, lock: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._listener = Listener(lock, not_by=THIS_APP)
        self.about: About | None = None
        self.pace = Pace()
        self._runs: list[tuple[str, str]] = []
        self._name = ""
        self._ticks = 0
        self._timer = QTimer(self, interval=IDLE_MS)
        self._timer.timeout.connect(self.look)
        self._timer.start()

    def close(self) -> None:
        self._timer.stop()

    @property
    def on(self) -> bool:
        return self.about is not None

    def of(self, campaign_id: str) -> bool:
        return self.about is not None and self.about.campaign_id == campaign_id

    def look(self) -> bool:
        """Whether somebody else is measuring right now."""
        was, phase = self.on, self.pace.phase
        heard = self._listener.poll()
        for event in heard.events:
            self._hear(event)
        if self.on and not was:
            self._timer.setInterval(LIVE_MS)
            self.began.emit()
        if heard.events and self.on:
            self.told.emit(heard.events)
        if heard.over:
            self._end()
        elif self.on:
            self._ticks = (self._ticks + 1) % (1000 // LIVE_MS)
            if not self._ticks or phase != self.pace.phase:
                self.moved.emit()
        return self.on

    def _hear(self, event: dict[str, Any]) -> None:
        match event.get("event"):
            case "about":
                legs = int(event.get("legs") or 1)
                self.about = About(
                    campaign_id=event.get("campaign_id"),
                    campaign=event.get("campaign"),
                    scenario_id=str(event.get("scenario_id") or ""),
                    scenario=str(event.get("scenario") or ""),
                    room=event.get("room"),
                    profile=str(event.get("profile") or "standard"),
                    legs=legs,
                )
                self.pace = Pace(legs=legs)
                self._runs, self._name = [], ""
            case "connection_started":
                self._name = tr(str(event.get("name") or ""))
            case "finished":
                self._runs.append((str(event.get("run_id")), str(event.get("status"))))
        self.pace.hear(event)

    def _end(self) -> None:
        about, self.about = self.about, None
        self._timer.setInterval(IDLE_MS)
        if about is None:
            return  # somebody that does not tell, like the return of a backup
        first = self._runs[0] if self._runs else (None, None)
        self.ended.emit(Over(about, first[0], first[1]))

    def story(self) -> list[dict[str, Any]]:
        """Everything it told until now, for a screen that begins to show it in the middle."""
        return self._listener.again() if self.on else []

    def stop(self) -> bool:
        """Ask it to end. What it measured is kept."""
        return self._listener.ask_to_stop()

    # --- in words -------------------------------------------------------------------------------

    def who(self) -> str:
        """``A campanha “Semana” está medindo``."""
        if self.about is None:
            return ""
        if self.about.campaign:
            return tr("A campanha “{title}” está medindo").format(title=self.about.campaign)
        return tr("Uma medição está em andamento")

    def left(self) -> str:
        """``faltam cerca de 3 min``."""
        seconds = self.pace.left_s
        if seconds < 20:
            return tr("quase no fim")
        if seconds < 90:
            return tr("falta cerca de 1 minuto")
        return tr("faltam cerca de {n} min").format(n=round(seconds / 60))

    def doing(self) -> str:
        """``Wi-Fi (2 de 2), medindo a latência, faltam cerca de 3 min``."""
        parts = []
        if self._name and self.pace.legs > 1:
            parts.append(
                tr("{name} ({n} de {total})").format(
                    name=self._name, n=self.pace.leg, total=self.pace.legs
                )
            )
        parts.append(tr(DOING.get(self.pace.phase, DOING["prepare"])))
        parts.append(self.left())
        text = ", ".join(parts)
        return text[:1].upper() + text[1:]


__all__ = ["DOING", "About", "Going", "Over"]
