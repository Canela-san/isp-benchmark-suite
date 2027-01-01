"""Says that somebody else is measuring now, how far it is, and takes the person there."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QProgressBar, QWidget

from ispbench.gui import icons
from ispbench.gui.context import AppContext
from ispbench.gui.widgets import Card, announce, button, column, label, row
from ispbench.i18n import tr


class GoingCard(Card):
    """It comes and goes by itself: the screen that has it does not have to be drawn again."""

    def __init__(
        self, ctx: AppContext, watch: Callable[[], object], *, campaign: str | None = None
    ) -> None:
        """``watch``: goes to the screen that follows it. ``campaign``: only the runs of this one,
        on the card that already has its name."""
        super().__init__(role="noticeBar", margins=(18, 12, 14, 12))
        self.ctx = ctx
        self.campaign = campaign
        self.who = label("", "strong")
        self.doing = label("", "small")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setAccessibleName(tr("Progresso da medição"))
        picture = QWidget()
        sign = label("", wrap=False)
        sign.setPixmap(icons.pixmap("activity", ctx.tokens.text, 20))
        picture.setLayout(column(sign))
        picture.layout().setContentsMargins(0, 0, 0, 0)  # type: ignore[union-attr]
        go = button(tr("Acompanhar"), on_click=watch)
        go.setAccessibleName(tr("Acompanhar a medição em andamento"))
        line = row(picture, go, spacing=14)
        words = column(self.who, self.doing, spacing=2)
        words.addSpacing(7)
        words.addWidget(self.bar)
        line.insertLayout(1, words, 1)
        self.add(line)
        self._was = False
        going = ctx.going
        for signal in (going.began, going.moved, going.ended):
            signal.connect(self.show_it)
        self.show_it()

    def show_it(self, *_: object) -> None:
        going = self.ctx.going
        on = going.on and (self.campaign is None or going.of(self.campaign))
        if on:
            self.who.setText(tr("Medindo agora") if self.campaign else going.who())
            self.doing.setText(going.doing())
            self.bar.setValue(round(going.pace.part * 1000))
            if not self._was and self.isVisible():
                announce(self, self.who.text())
        self._was = on
        self.setVisible(on)


__all__ = ["GoingCard"]
