"""The icon near the clock (docs/plano/13-conforto-e-beleza.md, 13.2). Only for who asked: with it,
closing the window leaves the app there, ready."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from ispbench import textfmt
from ispbench.campaigns import courtesy
from ispbench.gui import icons
from ispbench.gui.context import AppContext
from ispbench.i18n import tr
from ispbench.measured import measured


def available() -> bool:
    return QSystemTrayIcon.isSystemTrayAvailable()


class Tray(QObject):
    open_window = Signal()
    test = Signal()
    watch = Signal()
    follow = Signal(str)
    leave = Signal()

    def __init__(self, ctx: Callable[[], AppContext]) -> None:
        """``ctx``: the one of now, that changes with the example data."""
        super().__init__(QApplication.instance())
        self._ctx = ctx
        self._marked = False
        self.icon = QSystemTrayIcon(icons.app_icon(), self)
        self.menu = QMenu()
        self.menu.aboutToShow.connect(self.fill)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._clicked)
        self.fill()

    @property
    def shown(self) -> bool:
        return self.icon.isVisible()

    def update(self) -> None:
        """Follows what the person chose in the settings."""
        wanted = self._ctx().config.tray and available()
        if wanted != self.shown:
            self.icon.setVisible(wanted)
        self.fill()

    def fill(self) -> None:
        ctx = self._ctx()
        self.say()
        self.menu.clear()
        said = QAction(self.last() or tr("Nenhuma medição ainda"), self.menu)
        said.setEnabled(False)
        self.menu.addAction(said)
        if ctx.going.on or ctx.measuring():
            self.menu.addAction(tr("Acompanhar a medição em andamento"), self.watch.emit)
        self.menu.addSeparator()
        self.menu.addAction(tr("Abrir o ISP Bench"), self.open_window.emit)
        able = ctx.active_scenario() is not None and not ctx.measuring()
        actions = (
            (tr("Testar agora"), self.test.emit),
            (tr("Vou jogar"), lambda: self.follow.emit("game")),
            (tr("Vou entrar numa reunião"), lambda: self.follow.emit("meeting")),
        )
        for text, act in actions:
            self.menu.addAction(text, act).setEnabled(able)
        self.menu.addSeparator()
        now = datetime.now(UTC)
        if courtesy.paused(ctx.config, now):
            self.menu.addAction(tr("Voltar com as campanhas"), lambda: self._pause(""))
        else:
            self.menu.addAction(tr("Pausar as campanhas por 1 hora"), self._pause_an_hour)
        self.menu.addSeparator()
        self.menu.addAction(tr("Sair"), self.leave.emit)

    def say(self, *_: object) -> None:
        """The icon itself says that something is being measured, whoever asked for it."""
        going = self._ctx().going
        now = f"{going.who()}\n{going.doing()}" if going.on else self.last()
        self.icon.setToolTip(f"ISP Bench\n{now}".strip())
        if going.on != self._marked:
            self._marked = going.on
            self.icon.setIcon(icons.measuring_icon() if going.on else icons.app_icon())

    def listen(self, ctx: AppContext) -> None:
        """``ctx`` is another one with the example data."""
        for signal in (ctx.going.began, ctx.going.moved, ctx.going.ended):
            signal.connect(self.say)
        self.say()

    def _pause_an_hour(self) -> None:
        self._pause(courtesy.for_hours(datetime.now(UTC), 1))

    def _pause(self, until: str) -> None:
        ctx = self._ctx()
        ctx.save_config(ctx.config.with_(paused_until=until))
        ctx.data_changed.emit()

    def last(self) -> str:
        """``Wi-Fi: 137 Mbps e 14,9 ms, há 2 horas``."""
        ctx = self._ctx()
        scenario = ctx.active_scenario()
        found = measured(ctx.db, scenario_id=scenario.id, limit=1) if scenario else []
        if not found:
            return ""
        m = found[0].metrics
        numbers = [textfmt.mbps(m.download_mbps)] if m.download_mbps is not None else []
        if m.latency_ms is not None:
            numbers.append(textfmt.ms(m.latency_ms))
        when = textfmt.ago(m.local_time)
        return tr("{numbers}, {when}").format(numbers=" · ".join(numbers) or "—", when=when)

    def _clicked(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):  # fmt: skip
            self.open_window.emit()

    def close(self) -> None:
        self.icon.hide()


__all__ = ["Tray", "available"]
